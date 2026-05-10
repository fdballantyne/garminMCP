"""
Tests for `garmin-mcp-apply` (apply_profile.py).

The CLI is exercised by calling `apply_profile.main()` directly with patched
`sys.argv` and `sys.stdin`, plus monkeypatched PROFILE_PATH/BACKUP_PATH so we
never touch the real `~/.garmin-mcp/`.
"""

from __future__ import annotations

import io
import sys

import pytest


VALID_PROFILE = "# Training Context — Test\n\nbody\n"
OTHER_PROFILE = "# Training Context — Other\n\nother body\n"


def _patch_paths(monkeypatch, tmp_path):
    """Point PROFILE_DIR / PROFILE_PATH / BACKUP_PATH inside tmp_path."""
    import apply_profile as ap

    profile_dir = tmp_path / ".garmin-mcp"
    monkeypatch.setattr(ap, "PROFILE_DIR", profile_dir)
    monkeypatch.setattr(ap, "PROFILE_PATH", profile_dir / "profile.md")
    monkeypatch.setattr(ap, "BACKUP_PATH", profile_dir / "profile.md.bak")
    return profile_dir


def _run_with_stdin(monkeypatch, content):
    """Invoke main() with stdin set to `content`, no positional argv."""
    import apply_profile as ap

    monkeypatch.setattr(sys, "argv", ["garmin-mcp-apply"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(content))
    ap.main()


def _run_with_file(monkeypatch, path):
    """Invoke main() with `path` as the positional argv."""
    import apply_profile as ap

    monkeypatch.setattr(sys, "argv", ["garmin-mcp-apply", str(path)])
    ap.main()


def test_stdin_writes_profile_and_backup(monkeypatch, tmp_path, capsys):
    profile_dir = _patch_paths(monkeypatch, tmp_path)
    profile_dir.mkdir()
    (profile_dir / "profile.md").write_text(OTHER_PROFILE, encoding="utf-8")

    _run_with_stdin(monkeypatch, VALID_PROFILE)

    assert (profile_dir / "profile.md").read_text(encoding="utf-8") == VALID_PROFILE
    assert (profile_dir / "profile.md.bak").read_text(encoding="utf-8") == OTHER_PROFILE
    out = capsys.readouterr().out
    assert "Profile written" in out
    assert "backed up" in out


def test_file_arg_writes_profile_and_backup(monkeypatch, tmp_path, capsys):
    profile_dir = _patch_paths(monkeypatch, tmp_path)
    profile_dir.mkdir()
    (profile_dir / "profile.md").write_text(OTHER_PROFILE, encoding="utf-8")
    src = tmp_path / "new-profile.md"
    src.write_text(VALID_PROFILE, encoding="utf-8")

    _run_with_file(monkeypatch, src)

    assert (profile_dir / "profile.md").read_text(encoding="utf-8") == VALID_PROFILE
    assert (profile_dir / "profile.md.bak").read_text(encoding="utf-8") == OTHER_PROFILE


def test_overwrites_existing_backup(monkeypatch, tmp_path):
    """A pre-existing .bak gets replaced — the most recent profile is always the backup."""
    profile_dir = _patch_paths(monkeypatch, tmp_path)
    profile_dir.mkdir()
    (profile_dir / "profile.md").write_text(OTHER_PROFILE, encoding="utf-8")
    (profile_dir / "profile.md.bak").write_text("STALE BACKUP\n", encoding="utf-8")

    _run_with_stdin(monkeypatch, VALID_PROFILE)

    # The new .bak is what was just-current, not the older stale content.
    assert (profile_dir / "profile.md.bak").read_text(encoding="utf-8") == OTHER_PROFILE


def test_first_run_no_backup_lenient(monkeypatch, tmp_path, capsys):
    """No prior profile → write new file, skip backup, success."""
    profile_dir = _patch_paths(monkeypatch, tmp_path)

    _run_with_stdin(monkeypatch, VALID_PROFILE)

    assert (profile_dir / "profile.md").read_text(encoding="utf-8") == VALID_PROFILE
    assert not (profile_dir / "profile.md.bak").exists()
    out = capsys.readouterr().out
    assert "No prior profile" in out


def test_creates_garmin_mcp_dir(monkeypatch, tmp_path):
    """First run when ~/.garmin-mcp doesn't exist → directory is created."""
    profile_dir = _patch_paths(monkeypatch, tmp_path)
    assert not profile_dir.exists()

    _run_with_stdin(monkeypatch, VALID_PROFILE)

    assert profile_dir.is_dir()
    assert (profile_dir / "profile.md").exists()


def test_rejects_empty_input(monkeypatch, tmp_path, capsys):
    profile_dir = _patch_paths(monkeypatch, tmp_path)
    profile_dir.mkdir()
    (profile_dir / "profile.md").write_text(OTHER_PROFILE, encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        _run_with_stdin(monkeypatch, "")
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "empty" in err.lower()
    # No-write invariant: existing profile and absence of .bak preserved.
    assert (profile_dir / "profile.md").read_text(encoding="utf-8") == OTHER_PROFILE
    assert not (profile_dir / "profile.md.bak").exists()


def test_rejects_input_without_h1(monkeypatch, tmp_path, capsys):
    profile_dir = _patch_paths(monkeypatch, tmp_path)
    profile_dir.mkdir()
    (profile_dir / "profile.md").write_text(OTHER_PROFILE, encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        _run_with_stdin(monkeypatch, "## not an h1\n\nbody\n")
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "heading" in err.lower()
    assert (profile_dir / "profile.md").read_text(encoding="utf-8") == OTHER_PROFILE


def test_rejects_missing_file_arg(monkeypatch, tmp_path, capsys):
    _patch_paths(monkeypatch, tmp_path)

    with pytest.raises(SystemExit) as exc:
        _run_with_file(monkeypatch, tmp_path / "does-not-exist.md")
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "not found" in err.lower()
