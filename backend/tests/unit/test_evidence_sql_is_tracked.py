"""Every evidence SQL file a tracked file names is tracked (fixall F3.2, finding W1-R1-5).

The repository's ``*.sql`` ignore rule kept the read-only inventory, invariant and
probe queries under ``docs/v2-evidence/`` out of git, while ``backend/scripts/``
headers, runbooks and evidence READMEs cited them by path, so only one checkout had
the files those citations named. ``.gitignore`` now lets ``docs/v2-evidence/**/*.sql``
be tracked. This guard fails when a tracked file names such a path that git does not
track.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
# Each path segment starts with a letter, digit, "_" or "-", so a placeholder written in
# prose, such as "docs/v2-evidence/...sql", is not read as a path.
_SEGMENT = r"[A-Za-z0-9_-][A-Za-z0-9_.-]*"
CITED = re.compile(rf"docs/v2-evidence/(?:{_SEGMENT}/)*{_SEGMENT}\.sql\b")


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=REPO_ROOT, capture_output=True, check=True
    ).stdout.decode("utf-8", "surrogateescape")


def test_the_citation_pattern_reads_paths_and_not_placeholders():
    text = (
        "see docs/v2-evidence/13.4/invariants.sql and `docs/v2-evidence/13.6/remediation/L7-L8-L12/raw/"
        "l7-templates-probe.sql`; every docs/v2-evidence/...sql path, and docs/v2-evidence/**/*.sql"
    )
    assert CITED.findall(text) == [
        "docs/v2-evidence/13.4/invariants.sql",
        "docs/v2-evidence/13.6/remediation/L7-L8-L12/raw/l7-templates-probe.sql",
    ]


def test_every_cited_evidence_sql_file_is_tracked():
    tracked = set(_git("ls-files", "-z").split("\0"))
    cited: dict[str, set[str]] = {}
    for path in sorted(p for p in tracked if p):
        file = REPO_ROOT / path
        if file.is_symlink() or not file.is_file():
            continue
        text = file.read_bytes().decode("utf-8", "ignore")
        for match in CITED.finditer(text):
            cited.setdefault(match.group(0), set()).add(path)
    assert cited, "expected at least one cited evidence SQL path"
    untracked = {name: sorted(sources)[:3] for name, sources in cited.items() if name not in tracked}
    assert untracked == {}, f"cited but not tracked (path: first citing files): {untracked}"


def test_evidence_sql_is_not_ignored():
    """The ignore rule lets evidence SQL be tracked; other stray SQL files stay ignored."""
    # Built from parts, so the scan above does not read this probe as a citation.
    evidence_probe = "docs/v2-evidence/0.0/" + "probe.sql"
    ignored = _git("check-ignore", "--no-index", evidence_probe, "probe.sql")
    # check-ignore prints only the paths that are ignored.
    assert ignored.split() == ["probe.sql"]
