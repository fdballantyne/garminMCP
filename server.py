"""
Garmin MCP server.

Exposes Garmin Connect data as MCP tools that Claude can call. Communicates
with Claude Desktop over stdio (JSON-RPC on stdin/stdout).

Auth model:
  - This server NEVER sees your password.
  - It reads cached OAuth tokens from ~/.garminconnect/garmin_tokens.json,
    which were written by the one-off `garmin-mcp-login` script.
  - If the token file is missing, every tool returns a clear "run login first"
    error instead of crashing.

Design notes:
  - We lazy-init the Garmin client on first tool call. Constructing it at
    import time means a missing token file kills the whole server before
    Claude can even render an error.
  - Each tool catches errors and returns them as strings. MCP tools that
    raise exceptions get translated to opaque protocol errors; returning
    a string lets Claude actually see what went wrong and explain it to you.
  - All distance/duration units are SI in the API (meters, seconds). The
    formatters do the human conversion.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

import formatters

# --- logging ---------------------------------------------------------------
# IMPORTANT: stdio servers MUST NOT log to stdout — that's the protocol channel.
# Log to stderr so Claude Desktop captures it in the MCP log viewer without
# corrupting JSON-RPC frames.
logging.basicConfig(
    level=os.environ.get("GARMIN_MCP_LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr,
)
log = logging.getLogger("garmin-mcp")


# --- MCP server instance ---------------------------------------------------
mcp = FastMCP("garmin")

TOKEN_DIR = Path.home() / ".garminconnect"
PROFILE_PATH = Path.home() / ".garmin-mcp" / "profile.md"
BASELINE_PATH = Path.home() / ".garmin-mcp" / "baseline.json"
_client: Any = None  # lazy singleton


def _get_client():
    """Lazy-init the Garmin client; cache after first call."""
    global _client
    if _client is not None:
        return _client

    if not (TOKEN_DIR / "garmin_tokens.json").exists():
        raise RuntimeError(
            f"No Garmin tokens found at {TOKEN_DIR}. "
            "Run `garmin-mcp-login` once to authenticate."
        )

    # Local import — keeps server importable even if garminconnect is broken,
    # which makes debugging the *server* itself much easier.
    from garminconnect import Garmin

    log.info("Loading cached Garmin tokens from %s", TOKEN_DIR)
    client = Garmin()
    client.login(str(TOKEN_DIR))  # passing dir = "load token, don't prompt"
    _client = client
    log.info("Authenticated as %s", client.full_name)
    return client


def _today_iso() -> str:
    return date.today().isoformat()


def _safe_call(fn, *args, **kwargs) -> str | Any:
    """
    Wrap a Garmin API call. Returns the raw result on success, or a
    user-readable error string on failure. We intentionally return strings
    rather than raising — see module docstring.
    """
    try:
        return fn(*args, **kwargs)
    except Exception as e:  # noqa: BLE001 — we want a catch-all here
        log.exception("Garmin API error in %s", fn.__name__)
        return f"Error calling Garmin: {type(e).__name__}: {e}"


# --- tools -----------------------------------------------------------------

@mcp.tool()
def get_user_context() -> str:
    """
    Returns the user's training context: goals, current phase, baselines,
    training rules, and how they want to be coached. Call this FIRST in any
    conversation that involves interpreting workout or health data — the same
    numbers mean very different things in a base-build vs taper week, for
    someone in a cut vs maintenance, etc. Without this context, your analysis
    will be generic. Cheap call (<1ms file read), no rate limit.
    """
    if not PROFILE_PATH.exists():
        return (
            "No profile configured. Run the setup interview "
            "(paste setup_interview.md into a Claude conversation) or copy "
            "profile.example.md to ~/.garmin-mcp/profile.md and edit."
        )
    return PROFILE_PATH.read_text(encoding="utf-8")


@mcp.tool()
def get_baseline() -> str:
    """
    Returns the user's auto-derived baseline data from their last 7/30/90 days
    of Garmin activity: resting HR, HRV, sleep, training volume, dominant
    activity types, fitness markers (VO2 max, training load), and edge-case
    flags (returning_from_break, low_confidence, divergent_windows). Call this
    alongside get_user_context for any analytical conversation — profile gives
    you goals and rules, baseline gives you observable data. Cheap call (<1ms
    file read), no rate limit. To refresh, run garmin-mcp-baseline from the
    command line.
    """
    if not BASELINE_PATH.exists():
        return (
            "No baseline data. Run garmin-mcp-baseline from the command line "
            "first to auto-derive your baselines from the last 90 days of "
            "Garmin data."
        )
    raw = BASELINE_PATH.read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        return (
            f"Baseline file is malformed JSON ({e.msg} at line {e.lineno}). "
            "Re-run garmin-mcp-baseline to regenerate it."
        )
    return json.dumps(data, indent=2, sort_keys=True)


def _auto_lines(content: str) -> set[str]:
    """Set of stripped lines containing the [auto] source marker."""
    return {line.strip() for line in content.splitlines() if "[auto]" in line}


@mcp.tool()
def create_initial_profile(content: str) -> str:
    """
    Write the *initial* `~/.garmin-mcp/profile.md` directly from a first-run
    setup interview. One-shot only: refuses if a profile already exists, so
    the propose → review → apply path remains the only way to *modify* an
    existing profile.

    Use this at the end of `setup_interview.md` Step 6 — the user has just
    reviewed every field with you in the interview, so the apply step would
    be friction without safety benefit. For any later edits, use
    `propose_profile_update()` + `garmin-mcp-apply`.

    Args:
        content: The full profile.md content. Must be non-empty and contain
            at least one top-level `# ` heading (the interview always emits
            `# Training Context — <Name>` as its first line).

    Returns a success message including a reminder to restart Claude Desktop
    so `get_user_context()` picks up the new file. On already-exists, returns
    a clear refusal pointing at the propose/apply path.
    """
    if not content.strip():
        return "Refused: profile content is empty."
    has_h1 = any(line.startswith("# ") for line in content.splitlines())
    if not has_h1:
        return (
            "Refused: profile content has no top-level `# ` heading. "
            "A profile starts with `# Training Context — <Name>`."
        )

    if PROFILE_PATH.exists():
        return (
            f"Profile already exists at {PROFILE_PATH}. Use "
            "`propose_profile_update` + `garmin-mcp-apply` to modify it. "
            "Delete the file manually if you really want to start fresh."
        )

    PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    PROFILE_PATH.write_text(content, encoding="utf-8")
    return (
        f"Saved to {PROFILE_PATH}. Restart Claude Desktop so "
        "`get_user_context()` picks up the new file — your next conversation "
        "will read it automatically."
    )


@mcp.tool()
def propose_profile_update(reason: str, section: str, proposed_content: str) -> str:
    """
    Propose a full-file rewrite of the user's training profile after a
    conversation reveals a *durable* change to a user-owned field — new goal,
    phase change, updated training rules, injury, coaching-preference shift.
    NOT for transient state ("had a bad night's sleep"). NOT for [auto] fields:
    those refresh by re-running `garmin-mcp-baseline`, not by hand-editing.

    This tool does not write to disk. It returns the proposed content for the
    user to review and apply themselves via `garmin-mcp-apply` (which creates
    a `.bak` so the change is reversible).

    Args:
        reason: Short justification for the update (one sentence — what in the
            conversation triggered this).
        section: Which profile section is changing (e.g. "Goals",
            "How I want to be coached"). Descriptive only.
        proposed_content: The full new profile.md content. Must preserve every
            [auto] line from the current profile verbatim — the tool refuses
            otherwise and points at `garmin-mcp-baseline`.
    """
    if not PROFILE_PATH.exists():
        return (
            "No profile to update. Run the setup interview "
            "(paste setup_interview.md into a Claude conversation) or copy "
            "profile.example.md to ~/.garmin-mcp/profile.md and edit, "
            "then propose updates against that."
        )

    current = PROFILE_PATH.read_text(encoding="utf-8")
    if _auto_lines(current) != _auto_lines(proposed_content):
        return (
            "Refused: the proposed update changes one or more [auto] fields. "
            "Auto-derived values (resting HR, HRV, sleep, weekly volume, etc.) "
            "are owned by `garmin-mcp-baseline` — re-run that to refresh them, "
            "don't hand-edit. [user], [default — refine], and [historical] "
            "fields are fair game."
        )

    return (
        f"Proposed profile update — section: {section}\n"
        f"Reason: {reason}\n\n"
        "Review the content below. To apply, save it to a file and run "
        "`garmin-mcp-apply <file>`, or pipe it directly: "
        "`pbpaste | garmin-mcp-apply` (macOS). The current profile will be "
        "backed up to `~/.garmin-mcp/profile.md.bak` before being overwritten.\n\n"
        "----- BEGIN PROPOSED PROFILE -----\n"
        f"{proposed_content}\n"
        "----- END PROPOSED PROFILE -----"
    )


@mcp.tool()
def get_recent_activities(limit: int = 5) -> str:
    """
    Get the most recent activities (runs, rides, lifts, etc.) from Garmin Connect.

    Args:
        limit: How many activities to return (1-20). Default 5.
    """
    limit = max(1, min(int(limit), 20))
    client = _get_client()
    result = _safe_call(client.get_activities, 0, limit)
    if isinstance(result, str):
        return result
    return formatters.format_activity_list(result)


@mcp.tool()
def get_activity_by_date(activity_date: str) -> str:
    """
    Get all activities for a specific date.

    Args:
        activity_date: ISO date, e.g. '2026-05-09'.
    """
    client = _get_client()
    result = _safe_call(client.get_activities_by_date, activity_date, activity_date)
    if isinstance(result, str):
        return result
    return formatters.format_activity_list(result)


@mcp.tool()
def get_sleep(target_date: str | None = None) -> str:
    """
    Get sleep data for a given date (defaults to today, which usually shows last night).

    Args:
        target_date: ISO date, e.g. '2026-05-10'. Omit for today.
    """
    target_date = target_date or _today_iso()
    client = _get_client()
    result = _safe_call(client.get_sleep_data, target_date)
    if isinstance(result, str):
        return result
    return formatters.format_sleep(result)


@mcp.tool()
def get_daily_stats(target_date: str | None = None) -> str:
    """
    Get daily summary: steps, resting HR, body battery, stress.

    Args:
        target_date: ISO date. Omit for today.
    """
    target_date = target_date or _today_iso()
    client = _get_client()
    result = _safe_call(client.get_user_summary, target_date)
    if isinstance(result, str):
        return result
    return formatters.format_daily_stats(result)


@mcp.tool()
def get_hrv(target_date: str | None = None) -> str:
    """
    Get HRV (heart rate variability) data for a given date.

    Args:
        target_date: ISO date. Omit for today.
    """
    target_date = target_date or _today_iso()
    client = _get_client()
    result = _safe_call(client.get_hrv_data, target_date)
    if isinstance(result, str):
        return result
    return formatters.format_hrv(result)


@mcp.tool()
def get_training_readiness(target_date: str | None = None) -> str:
    """
    Get Garmin's Training Readiness score, which combines sleep, HRV,
    recovery time, and acute load into a single 0–100 number.

    Args:
        target_date: ISO date. Omit for today.
    """
    target_date = target_date or _today_iso()
    client = _get_client()
    result = _safe_call(client.get_training_readiness, target_date)
    if isinstance(result, str):
        return result
    return formatters.format_training_readiness(result)


@mcp.tool()
def get_week_summary() -> str:
    """
    Get a 7-day rollup: each day's steps, sleep duration, resting HR, and
    body battery range. Useful for 'how was my week' style questions.
    """
    client = _get_client()
    today = date.today()
    rows = []
    for i in range(7):
        d = (today - timedelta(days=i)).isoformat()
        stats = _safe_call(client.get_user_summary, d)
        if isinstance(stats, str):
            rows.append(f"{d}: (error: {stats})")
            continue
        sleep = _safe_call(client.get_sleep_data, d)
        sleep_dto = (sleep or {}).get("dailySleepDTO", {}) if isinstance(sleep, dict) else {}
        sleep_s = sleep_dto.get("sleepTimeSeconds")
        sleep_h = f"{sleep_s / 3600:.1f}h" if sleep_s else "—"

        rows.append(
            f"{d}: steps {stats.get('totalSteps') or '—'} • "
            f"RHR {stats.get('restingHeartRate') or '—'} • "
            f"sleep {sleep_h} • "
            f"BB {stats.get('bodyBatteryLowestValue') or '—'}→{stats.get('bodyBatteryHighestValue') or '—'} • "
            f"stress {stats.get('averageStressLevel') or '—'}"
        )
    return "**7-day summary**\n" + "\n".join(rows)


# --- entrypoint ------------------------------------------------------------

def main() -> None:
    """Entrypoint for `garmin-mcp-server`. Runs over stdio."""
    log.info("Starting Garmin MCP server")
    mcp.run()  # default transport is stdio when launched without args


if __name__ == "__main__":
    main()
