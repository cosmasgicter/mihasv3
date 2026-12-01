"""fixall F4.1 and F4.2: the broad matrix runs as four CI shards, and every install uses the lockfile.

F4.1 (ci-green-2026-11-20 diagnosis, section 4). The two required projects run serially
(``workers: 1``) and take about 70 minutes together, so the single ``harness-smoke`` job hit
its 40-minute limit on every run. ``v2-harness-smoke.yml`` now runs ``harness smoke`` four
times, one job per shard, each on its own runner and so on its own fresh stack:

* ``HARNESS_SHARD=i/4`` is read by ``run_required``, which passes ``--shard=i/4`` with both
  required projects to Playwright;
* ``gatecheck-negative`` runs on shard 1 only, and the drain check runs on every shard;
* ``fail-fast: false``, ``timeout-minutes: 45``, one evidence artefact per shard, and the
  ``ubuntu-24.04`` pin with its follow-up note;
* plain ``harness smoke`` (no ``HARNESS_SHARD``) is unchanged: every required test, then the
  gatecheck project, then the drain check.

F4.2 (finding W2-R1-5). Every CI job that installs JavaScript dependencies runs
``bun install --frozen-lockfile``, and ``build_spa`` fails loudly when that install fails,
where it used to fall back to a plain ``bun install`` (which rewrites ``bun.lock``) and then
to ``|| true``, with all output discarded.

The script tests run a copy of ``harness/bin/harness`` in an empty repository layout under
``tmp_path`` (the script finds its repository from its own location, so nothing is written
into this checkout), with stub ``bun``, ``bunx``, ``docker``, ``curl`` and ``git`` first on
``PATH``. Each stub appends its working directory and arguments to ``calls.log``.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
HARNESS = REPO / "harness" / "bin" / "harness"
WORKFLOWS = REPO / ".github" / "workflows"
SMOKE_WORKFLOW = WORKFLOWS / "v2-harness-smoke.yml"
BASH = shutil.which("bash")

REQUIRED = "--project=chromium-required --project=mobile-required"
GATECHECK = "--project=gatecheck-negative"
QUEUE_DEPTH = "http://localhost:59099/__/queue-depth"

needs_bash = pytest.mark.skipif(BASH is None, reason="bash is required")

_STUB_HEAD = """#!@BASH@
printf '%s\\t%s\\n' "${PWD#@ROOT@}" "@TOOL@ $*" >> "@LOG@"
"""

_STUB_BODIES = {
    # The lockfile install exits STUB_FROZEN_EXIT (0 by default) with bun's own message;
    # `bun run build` leaves the file build_spa checks for.
    "bun": """case "$1 $2" in
  "install --frozen-lockfile")
    if [ "${STUB_FROZEN_EXIT:-0}" != 0 ]; then
      echo "error: lockfile had changes, but lockfile is frozen" >&2
      exit "${STUB_FROZEN_EXIT}"
    fi ;;
  "run build") mkdir -p dist && echo '<!doctype html>' > dist/index.html ;;
esac
exit 0
""",
    # The gatecheck project must fail (its gates fire); the required projects pass unless told.
    "bunx": """case " $* " in
  *" --project=gatecheck-negative "*) exit "${STUB_GATECHECK_EXIT:-1}" ;;
  *" playwright test "*) exit "${STUB_REQUIRED_EXIT:-0}" ;;
esac
exit 0
""",
    "curl": """drained='{"broker_queue_depth": 0, "unsettled_payment_collections": 0}'
case "$*" in
  *"/__/queue-depth"*) printf '%s' "${STUB_QUEUE_DEPTH:-$drained}" ;;
esac
exit 0
""",
    "docker": "exit 0\n",
    "git": "echo 0123456789abcdef0123456789abcdef01234567\n",
}


def _sandbox(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Return (repository root, stub directory, calls.log) for one isolated harness copy."""
    root = tmp_path / "repo"
    (root / "harness" / "bin").mkdir(parents=True)
    shutil.copy2(HARNESS, root / "harness" / "bin" / "harness")
    (root / "harness" / "docker-compose.harness.yml").write_text("services: {}\n")
    (root / "apps" / "admissions").mkdir(parents=True)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    log = tmp_path / "calls.log"
    for tool, body in _STUB_BODIES.items():
        stub = stubs / tool
        head = (
            _STUB_HEAD.replace("@BASH@", BASH or "/bin/bash")
            .replace("@ROOT@", str(root))
            .replace("@TOOL@", tool)
            .replace("@LOG@", str(log))
        )
        stub.write_text(head + body)
        stub.chmod(0o755)
    return root, stubs, log


def _run(tmp_path: Path, command: str, **env: str) -> tuple[subprocess.CompletedProcess[str], list[str], Path]:
    """Run ``harness <command>`` in a fresh sandbox; return the result, the calls and the root.

    The environment is built from nothing, so a HARNESS_* or V2_EVIDENCE_* value of the
    machine running the test cannot leak in.
    """
    root, stubs, log = _sandbox(tmp_path)
    base = {
        "PATH": f"{stubs}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "HOME": str(tmp_path),
        "LANG": "C.UTF-8",
        "V2_EVIDENCE_RUN_ID": "f4-test",
    }
    result = subprocess.run(
        [BASH or "/bin/bash", str(root / "harness" / "bin" / "harness"), command],
        cwd=tmp_path,
        env={**base, **env},
        capture_output=True,
        text=True,
        timeout=120,
    )
    calls = [line.split("\t", 1)[1] for line in log.read_text().splitlines()] if log.exists() else []
    return result, calls, root


def _playwright_runs(calls: list[str]) -> list[str]:
    return [call for call in calls if call.startswith("bunx playwright test ")]


def _required_runs(calls: list[str]) -> list[str]:
    return [call for call in _playwright_runs(calls) if REQUIRED in call]


def _gatecheck_runs(calls: list[str]) -> list[str]:
    return [call for call in _playwright_runs(calls) if GATECHECK in call]


def _index(calls: list[str], predicate) -> int:
    return next(i for i, call in enumerate(calls) if predicate(call))


def _drain_index(calls: list[str]) -> int:
    """The drain check's own queue-depth read (write_evidence reads the queue once more after it)."""
    required = _index(calls, lambda c: REQUIRED in c)
    return _index(calls[required:], lambda c: c.startswith("curl ") and QUEUE_DEPTH in c) + required


def _smoke_run_md(root: Path) -> str:
    return (
        root / "apps" / "admissions" / "test-results" / "harness-evidence" / "f4-test" / "0.4" / "smoke-run.md"
    ).read_text()


# --------------------------------------------------------------------------------------- #
# plain `harness smoke` is unchanged
# --------------------------------------------------------------------------------------- #

#: Every tool call plain `harness smoke` makes, in order, with the stubs' answers above.
#: The script before F4 makes exactly these calls too (fixall f4-evidence.md, the stub run
#: against `6fcbed7f2`), which is what "plain harness smoke unchanged" means here.
PLAIN_SMOKE_CALLS = [
    "bun install --frozen-lockfile",
    "bun run build",
    "bun run ./scripts/check-local-build-hosts.ts @ROOT@/apps/admissions/dist/index.html",
    "docker compose -f @ROOT@/harness/docker-compose.harness.yml down -v --remove-orphans",
    "docker compose -f @ROOT@/harness/docker-compose.harness.yml up -d --build",
    "curl -fsS -H Host: localhost http://localhost:8000/health/live/",
    "curl -fsS http://localhost:8090/ -H Host: localhost",
    "bunx playwright install chromium",
    "bunx playwright test -c @ROOT@/apps/admissions/playwright.harness.config.ts "
    "--project=chromium-required --project=mobile-required",
    "bunx playwright test -c @ROOT@/apps/admissions/playwright.harness.config.ts "
    "--project=gatecheck-negative",
    f"curl -fsS {QUEUE_DEPTH}",
    "git rev-parse HEAD",
    "docker compose -f @ROOT@/harness/docker-compose.harness.yml ps",
    f"curl -fsS {QUEUE_DEPTH}",
]


@needs_bash
def test_plain_smoke_makes_the_same_calls_as_before(tmp_path):
    result, calls, root = _run(tmp_path, "smoke")
    assert result.returncode == 0, result.stderr
    assert calls == [call.replace("@ROOT@", str(root)) for call in PLAIN_SMOKE_CALLS]
    assert "SMOKE PASSED" in result.stdout
    assert "shard" not in result.stdout.lower(), "an unsharded run must not talk about shards"
    assert "shard" not in _smoke_run_md(root).lower()


@needs_bash
def test_an_empty_shard_value_is_the_plain_smoke(tmp_path):
    """`HARNESS_SHARD=` (set but empty, as a CI expression can produce) runs everything."""
    result, calls, _ = _run(tmp_path, "smoke", HARNESS_SHARD="")
    assert result.returncode == 0, result.stderr
    assert len(_required_runs(calls)) == 1 and "--shard" not in _required_runs(calls)[0]
    assert len(_gatecheck_runs(calls)) == 1


# --------------------------------------------------------------------------------------- #
# HARNESS_SHARD=i/n
# --------------------------------------------------------------------------------------- #


@needs_bash
def test_shard_one_runs_its_share_of_both_projects_and_the_gatecheck(tmp_path):
    result, calls, root = _run(tmp_path, "smoke", HARNESS_SHARD="1/4")
    assert result.returncode == 0, result.stderr
    required = _required_runs(calls)
    assert len(required) == 1
    assert required[0].endswith(f"{REQUIRED} --shard=1/4"), required[0]
    assert len(_gatecheck_runs(calls)) == 1, "gatecheck-negative runs on shard 1"
    assert "--shard" not in _gatecheck_runs(calls)[0], "the gatecheck project is never split"
    gatecheck = _index(calls, lambda c: GATECHECK in c)
    assert _index(calls, lambda c: REQUIRED in c) < gatecheck < _drain_index(calls)
    assert "- shard: 1/4" in _smoke_run_md(root)


@needs_bash
@pytest.mark.parametrize("shard", ["2/4", "3/4", "4/4"])
def test_the_other_shards_skip_only_the_gatecheck(tmp_path, shard):
    result, calls, root = _run(tmp_path, "smoke", HARNESS_SHARD=shard)
    assert result.returncode == 0, result.stderr
    required = _required_runs(calls)
    assert len(required) == 1 and required[0].endswith(f"{REQUIRED} --shard={shard}"), required
    assert _gatecheck_runs(calls) == [], "gatecheck-negative runs on shard 1 only"
    assert f"runs on shard 1 only; this is shard {shard}" in result.stdout
    assert _drain_index(calls) > _index(calls, lambda c: REQUIRED in c), "the drain check runs on every shard"
    assert f"- shard: {shard}" in _smoke_run_md(root)


@needs_bash
@pytest.mark.parametrize("shard", ["1/4", "3/4"])
def test_an_undrained_queue_fails_every_shard(tmp_path, shard):
    result, calls, _ = _run(
        tmp_path,
        "smoke",
        HARNESS_SHARD=shard,
        STUB_QUEUE_DEPTH='{"broker_queue_depth": 2, "unsettled_payment_collections": 0}',
    )
    assert result.returncode != 0
    assert "broker queue not drained: 2 pending" in result.stderr
    assert not any(call.endswith(" ps") for call in calls), "no evidence is written for a failed drain"


@needs_bash
@pytest.mark.parametrize("shard", ["", "1/4"])
def test_a_gatecheck_that_passes_still_fails_the_smoke(tmp_path, shard):
    """The strict gates are proved on shard 1 exactly as on a plain run."""
    result, _, _ = _run(tmp_path, "smoke", HARNESS_SHARD=shard, STUB_GATECHECK_EXIT="0")
    assert result.returncode == 1
    assert "gatecheck project PASSED but was expected to FAIL" in result.stderr


@needs_bash
def test_a_failing_shard_fails_the_smoke_before_its_gates(tmp_path):
    result, calls, _ = _run(tmp_path, "smoke", HARNESS_SHARD="2/4", STUB_REQUIRED_EXIT="1")
    assert result.returncode == 1
    assert calls[-1].endswith(f"{REQUIRED} --shard=2/4"), "nothing runs after a failed shard"


@needs_bash
def test_e2e_reads_the_shard_the_same_way(tmp_path):
    result, calls, _ = _run(tmp_path, "e2e", HARNESS_SHARD="3/4")
    assert result.returncode == 0, result.stderr
    assert [c.split(" -c ", 1)[1].split(" ", 1)[1] for c in _playwright_runs(calls)] == [f"{REQUIRED} --shard=3/4"]
    assert any(QUEUE_DEPTH in call for call in calls)


@needs_bash
@pytest.mark.parametrize("shard", ["0/4", "5/4", "4", "1/0", "a/4", "1/4 ", " 1/4", "1//4", "-1/4", "01/4", "1/4/4", "1000/1000"])
def test_a_malformed_shard_stops_before_anything_starts(tmp_path, shard):
    result, calls, _ = _run(tmp_path, "smoke", HARNESS_SHARD=shard)
    assert result.returncode == 2, (result.stdout, result.stderr)
    assert "HARNESS_SHARD" in result.stderr
    assert calls == [], "a bad shard value must not build, start or test anything"


# --------------------------------------------------------------------------------------- #
# F4.2: build_spa installs from the lockfile only, and fails loudly
# --------------------------------------------------------------------------------------- #


@needs_bash
def test_build_fails_loudly_when_the_lockfile_install_fails(tmp_path):
    result, calls, _ = _run(tmp_path, "build", STUB_FROZEN_EXIT="1")
    assert result.returncode == 1
    assert calls == ["bun install --frozen-lockfile"], (
        "after a failed lockfile install the build must stop: no plain `bun install` "
        f"(which rewrites bun.lock) and no build. Calls: {calls}"
    )
    assert "lockfile had changes, but lockfile is frozen" in result.stderr, "bun's own message is shown"
    assert "bun install --frozen-lockfile failed" in result.stderr


@needs_bash
def test_build_installs_at_the_repository_root_from_the_lockfile(tmp_path):
    root, stubs, log = _sandbox(tmp_path)
    result = subprocess.run(
        [BASH or "/bin/bash", str(root / "harness" / "bin" / "harness"), "build"],
        cwd=tmp_path,
        env={"PATH": f"{stubs}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}", "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    rows = [line.split("\t", 1) for line in log.read_text().splitlines()]
    installs = [(cwd, call) for cwd, call in rows if call.startswith("bun install")]
    assert installs == [("", "bun install --frozen-lockfile")], installs


# --------------------------------------------------------------------------------------- #
# the workflows
# --------------------------------------------------------------------------------------- #


def _workflow(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def _smoke_job() -> dict:
    return _workflow(SMOKE_WORKFLOW)["jobs"]["harness-smoke"]


def test_the_smoke_workflow_runs_four_independent_shards():
    job = _smoke_job()
    assert job["strategy"]["fail-fast"] is False, "one failing shard must not cancel the others"
    shards = job["strategy"]["matrix"]["shard"]
    assert shards == [1, 2, 3, 4]
    assert job["timeout-minutes"] == 45
    steps = {step.get("name"): step for step in job["steps"]}
    smoke = next(step for step in job["steps"] if step.get("run") == "bash harness/bin/harness smoke")
    assert smoke["env"]["HARNESS_SHARD"] == "${{ matrix.shard }}/%d" % len(shards)
    assert "${{ matrix.shard }}" in smoke["env"]["V2_EVIDENCE_RUN_ID"], "each shard writes its own run directory"
    assert "${{ github.run_id }}" in smoke["env"]["V2_EVIDENCE_RUN_ID"]
    upload = next(step for step in job["steps"] if step.get("uses") == "actions/upload-artifact@v4")
    assert upload["if"] == "always()"
    assert "${{ matrix.shard }}" in upload["with"]["name"], "artefact names must differ per shard"
    assert upload["with"]["path"] == "apps/admissions/test-results/harness-evidence/"
    assert steps["Tear the harness down"]["if"] == "always()"
    assert steps["Dump harness logs on failure"]["if"] == "failure()"
    assert "continue-on-error" not in SMOKE_WORKFLOW.read_text()


def test_the_smoke_job_installs_from_the_lockfile_before_the_smoke():
    names = [step.get("name") for step in _smoke_job()["steps"]]
    runs = [step.get("run") for step in _smoke_job()["steps"]]
    install = runs.index("bun install --frozen-lockfile")
    assert install < runs.index("bash harness/bin/harness smoke"), names


def test_the_smoke_job_keeps_the_ubuntu_24_04_pin_and_its_note():
    assert _smoke_job()["runs-on"] == "ubuntu-24.04"
    text = SMOKE_WORKFLOW.read_text()
    job_text = text[text.index("  harness-smoke:"):]
    note = job_text[: job_text.index("runs-on:")]
    assert "Pinned to ubuntu-24.04" in note
    assert "Follow-up: upgrade Playwright to a version that supports Ubuntu 26.04, then unpin." in note


def _run_steps():
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for job_name, job in (_workflow(path).get("jobs") or {}).items():
            for step in job.get("steps") or []:
                if "run" in step:
                    yield path.name, job_name, step["run"]


_BUN_INSTALL = re.compile(r"\bbun (install|i)\b")


def _installs_outside_the_lockfile(line: str) -> bool:
    """True when a shell line installs JS dependencies other than from ``bun.lock``.

    Each command of the line (split at ``&&``, ``||``, ``;`` and ``|``) that runs ``bun
    install`` must carry ``--frozen-lockfile``, and a frozen install must not be followed by
    ``||`` on the same line: ``bun install --frozen-lockfile || bun install || true``, the
    fallback W2-R1-5 removed from ``build_spa``, installs without the lockfile when the
    frozen install fails, and ``|| true`` alone would hide that failure (fixall F4-R1-9;
    the first version of this check looked only for ``--frozen-lockfile`` somewhere on the
    line, so that fallback passed).
    """
    commands = re.split(r"\|\||&&|;|\|", line)
    if any(_BUN_INSTALL.search(command) and "--frozen-lockfile" not in command for command in commands):
        return True
    return bool(re.search(r"\bbun (install|i)\b[^|;&]*--frozen-lockfile[^|;&]*\|\|", line))


@pytest.mark.parametrize(
    ("line", "loose"),
    [
        ("bun install --frozen-lockfile", False),
        ("cd apps/admissions && bun install --frozen-lockfile", False),
        ("bun install --frozen-lockfile && bun run build", False),
        ("bun install", True),
        ("bun i", True),
        ("cd apps/jobs-ops && bun install", True),
        ("bun install --frozen-lockfile || bun install || true", True),
        ("bun install --frozen-lockfile || bun install", True),
        ("bun install --frozen-lockfile || true", True),
        ("bun install --frozen-lockfile; bun install", True),
        ("bun install --frozen-lockfile && bun install left-pad", True),
    ],
)
def test_the_lockfile_check_reads_every_install_on_a_line(line, loose):
    assert _installs_outside_the_lockfile(line) is loose, line


def _run_lines(run: str):
    """The shell lines of a ``run:`` block, with backslash continuations joined."""
    return re.sub(r"[ \t]*\\\n\s*", " ", run).splitlines()


def test_a_continued_line_is_read_as_one_command():
    assert _run_lines("bun install --frozen-lockfile \\\n  || bun install\n") == [
        "bun install --frozen-lockfile || bun install"
    ]
    assert _installs_outside_the_lockfile(_run_lines("bun install --frozen-lockfile \\\n  || true\n")[0])


def test_every_ci_install_of_js_dependencies_uses_the_lockfile():
    loose = [
        f"{name}:{job}: {line.strip()}"
        for name, job, run in _run_steps()
        for line in _run_lines(run)
        if _installs_outside_the_lockfile(line)
    ]
    assert not loose, "a CI job installs JS dependencies without --frozen-lockfile:\n  " + "\n  ".join(loose)
    others = [
        f"{name}:{job}: {line.strip()}"
        for name, job, run in _run_steps()
        for line in _run_lines(run)
        if re.search(r"\b(npm (ci|install|i)|yarn|pnpm)\b", line)
        and not re.search(r"\bnpm install -g [@\w./-]+@\d+\.\d+\.\d+\b", line)
    ]
    assert not others, (
        "only a global tool pinned to an exact version may be installed outside the lockfile:\n  "
        + "\n  ".join(others)
    )


@pytest.mark.parametrize("job", ["admissions", "jobs-ops", "frontend-drift-guards"])
def test_the_frontend_ci_jobs_install_from_the_lockfile(job):
    steps = _workflow(WORKFLOWS / "ci.yml")["jobs"][job]["steps"]
    installs = [step for step in steps if "bun install" in step.get("run", "")]
    assert [step["run"] for step in installs] == ["bun install --frozen-lockfile"], job
