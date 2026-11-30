"""``deploy/backup-db.sh`` never deletes a dump it did not create (fixall F1.4).

The old server's nightly backups are top-level ``mihas-YYYYMMDD-HHMMSS.pgcustom``
objects. Until this fix the script pruned every top-level ``mihas-YYYYMMDD-*`` key
older than ``BACKUP_RETAIN_DAYS``, so the first backup on a new server would have
deleted every dump the old server left (the 2026-11-29 rehearsal measured it).
Now the script writes its dumps under its own ``dumps/`` prefix and prunes only
keys there that carry its own name pattern; nothing at the top level, under
``kept/`` or under any other prefix is ever listed for deletion.

The script runs for real under bash, with ``docker`` and ``aws`` replaced by stubs
on ``PATH`` that record their arguments and serve a fake bucket listing.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKUP_SCRIPT = REPO_ROOT / "deploy" / "backup-db.sh"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash is required to run backup-db.sh")

DOCKER_STUB = """#!/usr/bin/env bash
echo "docker $*" >> "$STUB_LOG"
printf 'PGDMP-synthetic'
"""

# A minimal ``aws s3`` stand-in: ``ls`` prints the objects and sub-prefixes directly
# under the listed prefix (as aws-cli does), ``cp`` and ``rm`` are recorded only.
AWS_STUB = """#!/usr/bin/env bash
echo "aws $*" >> "$STUB_LOG"
if [ "$1 $2" = "s3 ls" ]; then
  url="${@: -1}"
  prefix="${url#s3://synthetic-bucket/}"
  python3 - "$prefix" "$BUCKET_KEYS" <<'PY'
import sys
prefix, keys_file = sys.argv[1], sys.argv[2]
seen = set()
for key in open(keys_file).read().split():
    if not key.startswith(prefix):
        continue
    rest = key[len(prefix):]
    if "/" in rest:
        sub = rest.split("/", 1)[0] + "/"
        if sub not in seen:
            seen.add(sub)
            print(f"                           PRE {sub}")
    else:
        print(f"2026-10-09 02:00:00     271364 {rest}")
PY
fi
exit 0
"""


def _stamp(days_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y%m%d-020000")


@pytest.fixture
def box(tmp_path):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, body in (("docker", DOCKER_STUB), ("aws", AWS_STUB)):
        path = stubs / name
        path.write_text(body)
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    mihas = tmp_path / "mihas"
    mihas.mkdir()
    shutil.copy(BACKUP_SCRIPT, mihas / "backup-db.sh")
    (mihas / ".env").write_text(
        "POSTGRES_USER=synthetic\nPOSTGRES_DB=synthetic\nBACKUP_BUCKET=synthetic-bucket\nBACKUP_RETAIN_DAYS=14\n"
    )
    return {"tmp": tmp_path, "stubs": stubs, "mihas": mihas, "log": tmp_path / "calls.log"}


def _run(box, keys: list[str]) -> list[str]:
    keys_file = box["tmp"] / "bucket-keys.txt"
    keys_file.write_text("\n".join(keys) + "\n")
    env = {
        **os.environ,
        "PATH": f"{box['stubs']}{os.pathsep}{os.environ.get('PATH', '')}",
        "STUB_LOG": str(box["log"]),
        "BUCKET_KEYS": str(keys_file),
        "TMPDIR": str(box["tmp"]),
    }
    result = subprocess.run(
        [BASH, str(box["mihas"] / "backup-db.sh")], cwd=box["mihas"], env=env,
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return box["log"].read_text().splitlines()


def _deleted(calls: list[str]) -> list[str]:
    return [line.split()[-1] for line in calls if line.startswith("aws s3 rm")]


def test_the_old_servers_dumps_and_the_kept_copies_are_never_deleted(box):
    old_server = [f"mihas-{_stamp(days)}.pgcustom" for days in (60, 53, 52)]
    kept = [f"kept/{name}" for name in old_server]
    calls = _run(box, old_server + kept + ["other/mihas-20200101-020000.pgcustom"])
    assert _deleted(calls) == [], f"deleted a dump it did not create: {_deleted(calls)}"


def test_it_writes_under_its_own_prefix_and_prunes_only_its_own_old_dumps(box):
    own_old = [f"dumps/mihas-{_stamp(days)}.pgcustom" for days in (40, 15)]
    own_recent = [f"dumps/mihas-{_stamp(days)}.pgcustom" for days in (13, 1)]
    not_its_name = ["dumps/mihas-20200101-020000.pgcustom.partial", "dumps/notes.txt", "dumps/mihas-old.pgcustom"]
    old_server = [f"mihas-{_stamp(60)}.pgcustom"]
    calls = _run(box, own_old + own_recent + not_its_name + old_server)

    uploads = [line.split()[-1] for line in calls if line.startswith("aws s3 cp")]
    assert len(uploads) == 1 and uploads[0].startswith("s3://synthetic-bucket/dumps/mihas-"), uploads
    assert uploads[0].endswith(".pgcustom")
    assert sorted(_deleted(calls)) == sorted(f"s3://synthetic-bucket/{key}" for key in own_old)
