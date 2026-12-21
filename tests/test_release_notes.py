"""tools/release_notes.py: GitHub release text of a tag, made from CHANGELOG.md."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release_notes", ROOT / "tools/release_notes.py")
rn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rn)

HEAD = "# Changelog\n\n## Project overview (read this first)\n\nLuNetka is…\n\n"

PREVIOUS = HEAD + """## 2026-01-01 10:00: Version 1.0.0 (this commit, tag `v1.0.0`)

**What 1.0.0 contains since 0.9.0**
- old things
"""

CURRENT = HEAD + """## 2026-02-01 12:00: Version 1.1.0 (this commit, tag `v1.1.0`)

**What changed**
- Version 1.1.0.

**What 1.1.0 contains since 1.0.0**
- The Devices page (`abc1234`).
- A password reset code.

**Why**
- Asked for.

## 2026-01-20 09:30: The Devices page (`abc1234`)

- a list of every device

## 2026-01-01 10:00: Version 1.0.0 (`def5678`, tag `v1.0.0`)

**What 1.0.0 contains since 0.9.0**
- old things
"""


def test_notes_take_the_version_summary_and_the_new_titles():
    text = rn.notes(CURRENT, PREVIOUS, "v1.1.0", "LuNetka/LuNetka", "v1.0.0")
    assert text.startswith("## What 1.1.0 contains since 1.0.0\n\n- The Devices page (`abc1234`).\n- A password reset code.\n")
    assert "Asked for" not in text and "old things" not in text
    assert "`ghcr.io/lunetka/lunetka:1.1.0`" in text
    assert "https://github.com/LuNetka/LuNetka/blob/v1.1.0/CHANGELOG.md" in text
    titles = text.split("## All changes since v1.0.0\n\n")[1].strip().splitlines()
    # the 1.0.0 entry got its hash since, but its time is the same: not new
    assert titles == ["- 2026-02-01: Version 1.1.0", "- 2026-01-20: The Devices page"]


def test_without_a_version_entry_or_a_previous_tag():
    current = HEAD + "## 2026-01-20 09:30: Something (this commit)\n\n- x\n"
    text = rn.notes(current, "", "v0.1.0", "o/r", None)
    assert "## What" not in text
    assert "## All changes\n\n- 2026-01-20: Something\n" in text


def test_the_real_changelog_parses():
    found = rn.entries((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    assert len(found) > 100
    assert all(rn.ENTRY.match(f"## {stamp}: x") for stamp, _, _ in found)
    assert not any(title.endswith(")") and "this commit" in title for _, title, _ in found)
