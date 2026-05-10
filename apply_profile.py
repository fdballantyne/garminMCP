"""
`garmin-mcp-apply` — apply a proposed profile rewrite.

Companion to `propose_profile_update()` in server.py. The MCP tool returns
proposed content but never writes; this CLI is the explicit apply step so
the user stays in the loop.

Workflow:
  - Conversation with Claude reveals a durable change.
  - Claude calls `propose_profile_update()`, gets the full new profile back.
  - User reviews, then runs `garmin-mcp-apply` (stdin) or
    `garmin-mcp-apply path/to/file.md` (file arg).
  - Existing `~/.garmin-mcp/profile.md` is backed up to `.bak` (overwriting
    any prior backup), then replaced with the new content.

Validation is intentionally minimal: non-empty + at least one `# ` H1.
That catches the common failure modes (empty pipe, copied wrong block) without
trying to enforce schema correctness — the [auto]-field constraint lives in
`propose_profile_update()`, not here.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROFILE_DIR = Path.home() / ".garmin-mcp"
PROFILE_PATH = PROFILE_DIR / "profile.md"
BACKUP_PATH = PROFILE_DIR / "profile.md.bak"


def _read_input(argv: list[str]) -> str:
    """Read content from stdin (default) or a positional file path argument."""
    if len(argv) > 1:
        path = Path(argv[1])
        if not path.exists():
            print(f"Error: file not found: {path}", file=sys.stderr)
            sys.exit(1)
        return path.read_text(encoding="utf-8")
    return sys.stdin.read()


def _validate(content: str) -> str | None:
    """Return an error message if content is invalid, else None."""
    if not content.strip():
        return "Refused: input is empty."
    has_h1 = any(line.startswith("# ") for line in content.splitlines())
    if not has_h1:
        return (
            "Refused: input has no top-level `# ` heading. "
            "Did you copy the wrong block? A profile starts with "
            "`# Training Context — <Name>`."
        )
    return None


def main() -> None:
    content = _read_input(sys.argv)

    error = _validate(content)
    if error:
        print(error, file=sys.stderr)
        sys.exit(1)

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    if PROFILE_PATH.exists():
        shutil.copy2(PROFILE_PATH, BACKUP_PATH)
        backup_note = f"Previous profile backed up to {BACKUP_PATH}."
    else:
        backup_note = "No prior profile — skipped backup."

    PROFILE_PATH.write_text(content, encoding="utf-8")
    print(f"Profile written to {PROFILE_PATH}.")
    print(backup_note)


if __name__ == "__main__":
    main()
