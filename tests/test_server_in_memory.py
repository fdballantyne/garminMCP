"""
Exercise tools through MCP's in-memory transport, with the Garmin client
mocked at the module boundary (`server._client`).

This is the real round-trip: the FastMCP server is connected to a ClientSession
via in-memory anyio streams, so we go through the JSON-RPC encode/decode path
and the FastMCP tool dispatcher — without spawning a subprocess or talking
to Garmin.
"""

from __future__ import annotations

import pytest
from mcp.shared.memory import create_connected_server_and_client_session


pytestmark = pytest.mark.anyio


async def _list_tool_names(server):
    async with create_connected_server_and_client_session(server.mcp) as session:
        result = await session.list_tools()
        return [t.name for t in result.tools]


async def _call(server, name, arguments=None):
    async with create_connected_server_and_client_session(server.mcp) as session:
        result = await session.call_tool(name, arguments or {})
        # FastMCP packs string returns into TextContent blocks.
        assert result.content, f"empty content for {name}"
        return result.content[0].text


async def test_all_tools_registered(server_with_fake_client):
    names = await _list_tool_names(server_with_fake_client)
    expected = {
        "get_user_context",
        "get_baseline",
        "create_initial_profile",
        "propose_profile_update",
        "get_recent_activities",
        "get_activity_by_date",
        "get_sleep",
        "get_daily_stats",
        "get_hrv",
        "get_training_readiness",
        "get_week_summary",
    }
    assert set(names) == expected


async def test_get_recent_activities(server_with_fake_client, fake_garmin):
    text = await _call(server_with_fake_client, "get_recent_activities", {"limit": 3})
    assert "Morning run" in text
    fake_garmin.get_activities.assert_called_once_with(0, 3)


async def test_get_recent_activities_clamps_limit(server_with_fake_client, fake_garmin):
    """Audit note: `limit` is silently clamped to [1, 20]."""
    await _call(server_with_fake_client, "get_recent_activities", {"limit": 999})
    fake_garmin.get_activities.assert_called_with(0, 20)


async def test_get_activity_by_date(server_with_fake_client, fake_garmin):
    text = await _call(
        server_with_fake_client, "get_activity_by_date", {"activity_date": "2026-05-09"}
    )
    assert "Morning run" in text
    # Tool calls library with same date for both start + end.
    fake_garmin.get_activities_by_date.assert_called_once_with("2026-05-09", "2026-05-09")


async def test_get_sleep_default_today(server_with_fake_client, fake_garmin):
    text = await _call(server_with_fake_client, "get_sleep")
    assert "Sleep on 2026-05-10" in text
    # Should be called with *some* ISO date (today).
    args, _ = fake_garmin.get_sleep_data.call_args
    assert len(args[0]) == 10 and args[0][4] == "-"


async def test_get_daily_stats(server_with_fake_client):
    text = await _call(
        server_with_fake_client, "get_daily_stats", {"target_date": "2026-05-10"}
    )
    assert "9421" in text
    assert "52 bpm" in text


async def test_get_hrv(server_with_fake_client):
    text = await _call(server_with_fake_client, "get_hrv", {"target_date": "2026-05-10"})
    assert "BALANCED" in text


async def test_get_training_readiness(server_with_fake_client):
    text = await _call(
        server_with_fake_client, "get_training_readiness", {"target_date": "2026-05-10"}
    )
    assert "72/100" in text


async def test_get_week_summary_makes_14_calls(server_with_fake_client, fake_garmin):
    """7 days × (user_summary + sleep) = 14 sequential calls. Audit note."""
    text = await _call(server_with_fake_client, "get_week_summary")
    assert "7-day summary" in text
    assert fake_garmin.get_user_summary.call_count == 7
    assert fake_garmin.get_sleep_data.call_count == 7


async def test_get_user_context_missing_profile(monkeypatch, tmp_path, server_with_fake_client):
    """No profile file → returns the helpful onboarding message, not an error."""
    import server as srv

    monkeypatch.setattr(srv, "PROFILE_PATH", tmp_path / "profile.md")
    text = await _call(server_with_fake_client, "get_user_context")
    assert "No profile configured" in text
    assert "setup_interview.md" in text
    assert "profile.example.md" in text


async def test_get_user_context_returns_file_contents(monkeypatch, tmp_path, server_with_fake_client):
    """Profile present → returns its raw text verbatim."""
    import server as srv

    profile = tmp_path / "profile.md"
    profile.write_text("# Training Context — Test\n\nPhase: [user] base\n", encoding="utf-8")
    monkeypatch.setattr(srv, "PROFILE_PATH", profile)

    text = await _call(server_with_fake_client, "get_user_context")
    assert "Training Context — Test" in text
    assert "Phase: [user] base" in text


# --- get_baseline ------------------------------------------------------------

async def test_get_baseline_missing_file(monkeypatch, tmp_path, server_with_fake_client):
    """No baseline.json → returns the helpful onboarding message."""
    import server as srv

    monkeypatch.setattr(srv, "BASELINE_PATH", tmp_path / "baseline.json")
    text = await _call(server_with_fake_client, "get_baseline")
    assert "No baseline data" in text
    assert "garmin-mcp-baseline" in text


async def test_get_baseline_returns_pretty_json(monkeypatch, tmp_path, server_with_fake_client):
    """Baseline present → returns valid JSON, indent=2 sort_keys=True, round-trips."""
    import json as _json
    import server as srv

    payload = {
        "z_last": 1,
        "a_first": {"nested": [1, 2, 3]},
        "flags": {"returning_from_break": True},
    }
    baseline = tmp_path / "baseline.json"
    # Write with deliberately-non-canonical formatting so we can prove the tool re-serialises.
    baseline.write_text(_json.dumps(payload, indent=4, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(srv, "BASELINE_PATH", baseline)

    text = await _call(server_with_fake_client, "get_baseline")
    parsed = _json.loads(text)
    assert parsed == payload
    # Canonical formatting: keys sorted, 2-space indent.
    assert text.startswith("{\n  \"a_first\":")
    assert "  \"flags\":" in text
    assert "  \"z_last\":" in text


# --- create_initial_profile --------------------------------------------------

_MIN_PROFILE = "# Training Context — Test\n\nPhase: [user] base\n"


async def test_create_initial_writes_when_absent(monkeypatch, tmp_path, server_with_fake_client):
    import server as srv
    profile = tmp_path / "profile.md"
    monkeypatch.setattr(srv, "PROFILE_PATH", profile)

    text = await _call(
        server_with_fake_client, "create_initial_profile", {"content": _MIN_PROFILE}
    )
    assert "Saved to" in text
    assert "Restart Claude Desktop" in text
    assert profile.read_text(encoding="utf-8") == _MIN_PROFILE


async def test_create_initial_refuses_when_file_exists(
    monkeypatch, tmp_path, server_with_fake_client
):
    import server as srv
    profile = tmp_path / "profile.md"
    existing = "# Existing\n\nDon't overwrite me.\n"
    profile.write_text(existing, encoding="utf-8")
    monkeypatch.setattr(srv, "PROFILE_PATH", profile)

    text = await _call(
        server_with_fake_client, "create_initial_profile", {"content": _MIN_PROFILE}
    )
    assert "already exists" in text
    assert "propose_profile_update" in text
    assert "garmin-mcp-apply" in text
    # No-overwrite invariant.
    assert profile.read_text(encoding="utf-8") == existing


async def test_create_initial_creates_parent_dir(monkeypatch, tmp_path, server_with_fake_client):
    import server as srv
    nested = tmp_path / "does" / "not" / "exist" / "profile.md"
    monkeypatch.setattr(srv, "PROFILE_PATH", nested)

    text = await _call(
        server_with_fake_client, "create_initial_profile", {"content": _MIN_PROFILE}
    )
    assert "Saved to" in text
    assert nested.exists()
    assert nested.read_text(encoding="utf-8") == _MIN_PROFILE


async def test_create_initial_rejects_empty(monkeypatch, tmp_path, server_with_fake_client):
    import server as srv
    profile = tmp_path / "profile.md"
    monkeypatch.setattr(srv, "PROFILE_PATH", profile)

    text = await _call(server_with_fake_client, "create_initial_profile", {"content": "   \n"})
    assert "Refused" in text
    assert "empty" in text
    assert not profile.exists()


async def test_create_initial_rejects_no_h1(monkeypatch, tmp_path, server_with_fake_client):
    import server as srv
    profile = tmp_path / "profile.md"
    monkeypatch.setattr(srv, "PROFILE_PATH", profile)

    # Has content but no top-level `# ` heading (only `##`).
    text = await _call(
        server_with_fake_client,
        "create_initial_profile",
        {"content": "## Subheading only\n\nbody text\n"},
    )
    assert "Refused" in text
    assert "# " in text  # mentions the required heading marker
    assert not profile.exists()


# --- propose_profile_update --------------------------------------------------

# A small profile fixture: two [auto] lines, one [user] line. Re-used across
# the propose_profile_update tests below.
_PROFILE_BEFORE = (
    "# Training Context — Test\n"
    "\n"
    "## Personal baselines\n"
    "- **Resting HR:** [auto] avg 55 bpm, range 48-63\n"
    "- **HRV:** [auto] baseline 44 ms\n"
    "\n"
    "## Goals\n"
    "- Primary: [user] sub-1:25 half by October\n"
)


def _seed_profile(monkeypatch, tmp_path, content):
    """Helper: write content to a temp profile path and patch server.PROFILE_PATH."""
    import server as srv
    profile = tmp_path / "profile.md"
    profile.write_text(content, encoding="utf-8")
    monkeypatch.setattr(srv, "PROFILE_PATH", profile)
    return profile


async def test_propose_refuses_when_auto_field_value_modified(
    monkeypatch, tmp_path, server_with_fake_client
):
    profile = _seed_profile(monkeypatch, tmp_path, _PROFILE_BEFORE)
    proposed = _PROFILE_BEFORE.replace(
        "[auto] avg 55 bpm, range 48-63", "[auto] avg 60 bpm, range 50-70"
    )

    text = await _call(
        server_with_fake_client,
        "propose_profile_update",
        {"reason": "user said RHR is up", "section": "Personal baselines", "proposed_content": proposed},
    )
    assert "Refused" in text
    assert "garmin-mcp-baseline" in text
    # No-write invariant: profile on disk is unchanged.
    assert profile.read_text(encoding="utf-8") == _PROFILE_BEFORE


async def test_propose_refuses_when_auto_field_removed(
    monkeypatch, tmp_path, server_with_fake_client
):
    profile = _seed_profile(monkeypatch, tmp_path, _PROFILE_BEFORE)
    proposed = "\n".join(
        line for line in _PROFILE_BEFORE.splitlines() if "**HRV:**" not in line
    ) + "\n"

    text = await _call(
        server_with_fake_client,
        "propose_profile_update",
        {"reason": "trying to drop HRV", "section": "Personal baselines", "proposed_content": proposed},
    )
    assert "Refused" in text
    assert profile.read_text(encoding="utf-8") == _PROFILE_BEFORE


async def test_propose_refuses_when_new_auto_line_added(
    monkeypatch, tmp_path, server_with_fake_client
):
    profile = _seed_profile(monkeypatch, tmp_path, _PROFILE_BEFORE)
    proposed = _PROFILE_BEFORE + "- **VO2 max:** [auto] 57\n"

    text = await _call(
        server_with_fake_client,
        "propose_profile_update",
        {"reason": "trying to inject auto", "section": "Personal baselines", "proposed_content": proposed},
    )
    assert "Refused" in text
    assert profile.read_text(encoding="utf-8") == _PROFILE_BEFORE


async def test_propose_accepts_user_field_change(
    monkeypatch, tmp_path, server_with_fake_client
):
    profile = _seed_profile(monkeypatch, tmp_path, _PROFILE_BEFORE)
    proposed = _PROFILE_BEFORE.replace(
        "[user] sub-1:25 half by October", "[user] sub-1:22 half by October"
    )

    text = await _call(
        server_with_fake_client,
        "propose_profile_update",
        {"reason": "user bumped goal to 1:22", "section": "Goals", "proposed_content": proposed},
    )
    assert "Refused" not in text
    assert "Proposed profile update" in text
    assert "section: Goals" in text
    assert "user bumped goal to 1:22" in text
    assert "garmin-mcp-apply" in text
    assert "[user] sub-1:22 half by October" in text
    # No-write invariant.
    assert profile.read_text(encoding="utf-8") == _PROFILE_BEFORE


async def test_propose_returns_helpful_message_when_no_profile(
    monkeypatch, tmp_path, server_with_fake_client
):
    import server as srv
    monkeypatch.setattr(srv, "PROFILE_PATH", tmp_path / "missing.md")

    text = await _call(
        server_with_fake_client,
        "propose_profile_update",
        {"reason": "anything", "section": "Goals", "proposed_content": "# x\n"},
    )
    assert "No profile to update" in text
    assert "setup_interview.md" in text


async def test_tool_returns_error_string_on_api_failure(server_with_fake_client, fake_garmin):
    """Errors from the Garmin client come back as strings, not protocol errors."""
    fake_garmin.get_sleep_data.side_effect = RuntimeError("token expired")
    text = await _call(server_with_fake_client, "get_sleep", {"target_date": "2026-05-10"})
    assert "Error calling Garmin" in text
    assert "token expired" in text


async def test_no_token_file_surfaces_clear_error(monkeypatch, tmp_path):
    """If there's no cached token and no pre-set client, _get_client raises a useful message."""
    import server as srv

    monkeypatch.setattr(srv, "TOKEN_DIR", tmp_path / "nonexistent")
    monkeypatch.setattr(srv, "_client", None)

    # Calling a tool through the in-memory transport: the RuntimeError surfaces
    # as a tool-error result (because raise_exceptions=False by default).
    async with create_connected_server_and_client_session(srv.mcp) as session:
        result = await session.call_tool("get_sleep", {"target_date": "2026-05-10"})
        assert result.isError
        assert "garmin-mcp-login" in result.content[0].text.lower()
