#!/usr/bin/env python3
"""Release notes for a version tag, made from CHANGELOG.md.

    python3 tools/release_notes.py v0.9.8 [--previous v0.9.7] [--repo owner/name]

The notes are the GitHub release text of the tag (`.github/workflows/release.yml`
and `macos.yml` call this). They hold:

- the summary of the tag's "Version X" entry (its "What X contains since Y"
  section), when the release commit has one, as every release since 0.9.7 does;
- the titles of every CHANGELOG entry added since the previous `v*.*.*` tag,
  newest first;
- how to get it (Docker image, macOS) and a link to the full CHANGELOG at the tag.

An entry is "new" when its date and time (`## YYYY-MM-DD HH:MM: …`) is not in the
previous tag's CHANGELOG. The time, not the whole heading, because an entry's
commit hash is filled in by the next commit. Uses only git and the standard library.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

ENTRY = re.compile(r"^## (\d{4}-\d{2}-\d{2} \d{2}:\d{2}): (.*)$")
# "(this commit)", "(`abc1234`)", "(this commit, tag `v0.9.8`)" at the end of a title
HASH_SUFFIX = re.compile(r"\s*\((?:this commit[^)]*|`[0-9a-f]{7,40}`[^)]*)\)\s*$")
CONTAINS = re.compile(r"^\*\*What .+ contains since .+\*\*\s*$")
LIMIT = 120_000  # GitHub allows 125 000 characters in a release body


def entries(text: str) -> list[tuple[str, str, list[str]]]:
    """(stamp, title, body lines) of every dated entry, in file order."""
    out: list[tuple[str, str, list[str]]] = []
    for line in text.splitlines():
        m = ENTRY.match(line)
        if m:
            out.append((m.group(1), HASH_SUFFIX.sub("", m.group(2)).strip(), []))
        elif out:
            if line.startswith("## "):  # an undated heading ends the entry
                out[-1][2].append("\0")
            out[-1][2].append(line)
    return [(s, t, b[: b.index("\0")] if "\0" in b else b) for s, t, b in out]


def summary(body: list[str]) -> list[str]:
    """The "What X contains since Y" section of a version entry (without its heading)."""
    for i, line in enumerate(body):
        if CONTAINS.match(line):
            rest = []
            for line in body[i + 1:]:
                if line.startswith("**") and line.rstrip().endswith("**"):
                    break
                rest.append(line)
            return _trim(rest)
    return []


def _trim(lines: list[str]) -> list[str]:
    while lines and not lines[0].strip():
        lines = lines[1:]
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    return lines


def notes(current: str, previous: str, tag: str, repo: str, previous_tag: str | None) -> str:
    version = tag.removeprefix("v")
    seen = {stamp for stamp, _, _ in entries(previous)}
    new = [e for e in entries(current) if e[0] not in seen]
    release = next((e for e in new if re.match(rf"Version {re.escape(version)}\b", e[1])), None)

    out: list[str] = []
    lines = summary(release[2]) if release else []
    if lines:
        out += [f"## What {version} contains" + (f" since {previous_tag.removeprefix('v')}" if previous_tag else ""), ""]
        out += lines + [""]
    owner = repo.split("/")[0].lower()
    out += [
        "## Get it",
        "",
        f"- Docker: `ghcr.io/{owner}/lunetka:{version}` (linux/amd64, linux/arm64)",
        "- macOS: the `.dmg` from [lunetka.com](https://lunetka.com) (a preview, not signed by Apple yet)",
        f"- Full details: [CHANGELOG.md](https://github.com/{repo}/blob/{tag}/CHANGELOG.md)",
        "",
    ]
    if new:
        since = f" since {previous_tag}" if previous_tag else ""
        out += [f"## All changes{since}", ""]
        out += [f"- {stamp[:10]}: {title}" for stamp, title, _ in new]
        out.append("")
    text = "\n".join(out)
    if len(text) > LIMIT:  # never in practice; keep the release creatable anyway
        text = text[:LIMIT].rsplit("\n", 1)[0] + "\n\n(cut; see CHANGELOG.md)\n"
    return text


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def previous_tag_of(tag: str) -> str | None:
    try:
        return git("describe", "--tags", "--abbrev=0", "--match", "v*.*.*", f"{tag}^").strip() or None
    except subprocess.CalledProcessError:
        return None  # the first release


def repo_name() -> str:
    if os.environ.get("GITHUB_REPOSITORY"):
        return os.environ["GITHUB_REPOSITORY"]
    url = git("remote", "get-url", "origin").strip()
    m = re.search(r"github\.com[:/](.+?/.+?)(?:\.git)?$", url)
    return m.group(1) if m else "LuNetka/LuNetka"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("tag")
    p.add_argument("--previous", help="the previous tag (default: the newest v*.*.* tag before TAG)")
    p.add_argument("--repo", help="owner/name for the links (default: $GITHUB_REPOSITORY or origin)")
    a = p.parse_args()
    prev = a.previous or previous_tag_of(a.tag)
    current = git("show", f"{a.tag}:CHANGELOG.md")
    previous = git("show", f"{prev}:CHANGELOG.md") if prev else ""
    sys.stdout.write(notes(current, previous, a.tag, a.repo or repo_name(), prev))
    return 0


if __name__ == "__main__":
    sys.exit(main())
