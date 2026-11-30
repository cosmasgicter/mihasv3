"""Celery beat keeps its schedule in memory, so every start begins fresh.

Finding W5-R3-1 (finish-2026-11-21, review round 3): beat used Celery's
``PersistentScheduler`` with its schedule file in the container's writable layer.
``docker compose stop beat`` followed by ``start`` (or an ``up`` that changes
nothing) started the same container, the scheduler read the stored
``last_run_at`` values, and every task whose run time had passed was sent at once:
the payment poll 15 minutes after the first start, every backlog task after a day.

Decided 2026-11-30 under the owner's full approval (fixall brief, F1.2): beat uses
Celery's in-memory ``celery.beat:Scheduler``. In Celery 5.6.3 its ``sync`` is a
no-op, so it writes no file, and every start builds each entry with
``last_run_at = now``: an interval task first runs one interval after the start, a
daily task at its next time. These tests fail if a persistent schedule returns,
whether through the settings, the beat command in a compose file, or a database
scheduler app.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml
from celery import Celery
from celery.beat import PersistentScheduler, Scheduler, Service
from celery.utils.imports import symbol_by_name
from django.conf import settings

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
COMPOSE_FILES = (
    REPO / "deploy" / "docker-compose.prod.yml",
    REPO / "harness" / "docker-compose.harness.yml",
)
# Command-line options that choose a scheduler class or a schedule file.
SCHEDULER_OPTIONS = ("-S", "--scheduler", "-s", "--schedule", "--schedule-filename")


class _Clock:
    """A settable "now" for Celery's schedules (``app.now``)."""

    def __init__(self, start: datetime) -> None:
        self.value = start

    def __call__(self) -> datetime:
        return self.value


def _beat_app(clock: _Clock) -> Celery:
    """A Celery app configured from Django settings, the way ``config.celery`` is."""
    app = Celery("beat-contract")
    app.config_from_object("django.conf:settings", namespace="CELERY")
    # No broker or result store is reached: nothing below sends a task.
    app.conf.broker_url = "memory://"
    app.conf.result_backend = "cache+memory://"
    app.now = clock  # type: ignore[method-assign]
    return app


def _start_beat(app: Celery, workdir: Path):
    """What ``celery -A config beat`` builds at startup, with the configured scheduler."""
    service = Service(
        app,
        scheduler_cls=app.conf.beat_scheduler,
        schedule_filename=str(workdir / "celerybeat-schedule"),
    )
    return service.get_scheduler()


def test_the_configured_scheduler_is_celerys_in_memory_scheduler():
    app = _beat_app(_Clock(datetime.now(timezone.utc)))
    scheduler_cls = symbol_by_name(app.conf.beat_scheduler)
    assert scheduler_cls is Scheduler, (
        f"beat must use celery.beat:Scheduler (in memory); configured: {app.conf.beat_scheduler!r}"
    )
    assert not issubclass(scheduler_cls, PersistentScheduler)


def test_no_schedule_file_is_configured():
    assert not hasattr(settings, "CELERY_BEAT_SCHEDULE_FILENAME"), (
        "a schedule file only matters to a persistent scheduler; it must not come back"
    )


def test_no_database_scheduler_app_is_installed():
    assert "django_celery_beat" not in settings.INSTALLED_APPS
    assert "redbeat" not in str(getattr(settings, "CELERY_BEAT_SCHEDULER", ""))


@pytest.mark.parametrize("compose_file", COMPOSE_FILES, ids=lambda path: path.parent.name)
def test_the_beat_command_does_not_choose_another_scheduler(compose_file):
    services = yaml.safe_load(compose_file.read_text())["services"]
    beat = services["beat"]
    command = beat["command"]
    words = command.split() if isinstance(command, str) else list(command)
    assert words[:4] == ["celery", "-A", "config", "beat"], words
    chosen = [word for word in words if word.split("=", 1)[0] in SCHEDULER_OPTIONS]
    assert chosen == [], f"{compose_file.name}: beat command chooses a scheduler or file: {chosen}"
    environment = beat.get("environment") or {}
    names = environment if isinstance(environment, dict) else [e.split("=", 1)[0] for e in environment]
    assert not any(name.startswith("CELERY_BEAT") for name in names), names


@pytest.mark.parametrize("restart_after", [timedelta(minutes=15), timedelta(hours=26)], ids=["15min", "26h"])
def test_a_restart_has_nothing_due_and_writes_no_file(tmp_path, restart_after):
    """The reviewer's spot check (w5-review-spot-r3), run on the configured scheduler.

    First start at t0; beat is then stopped and started again ``restart_after``
    later (``docker compose stop beat`` then ``start``). On its first tick nothing
    may be due: every interval entry waits a full interval and every daily entry
    waits for its next time of day.
    """
    t0 = datetime(2026, 11, 29, 23, 40, tzinfo=timezone.utc)
    clock = _Clock(t0)
    app = _beat_app(clock)

    first = _start_beat(app, tmp_path)
    assert set(first.schedule) >= set(settings.CELERY_BEAT_SCHEDULE)
    first.close()

    clock.value = t0 + restart_after
    restarted = _start_beat(app, tmp_path)
    due_now = {name: entry.is_due()[0] for name, entry in restarted.schedule.items()}
    assert not any(due_now.values()), f"due on the first tick after a restart: {sorted(k for k, v in due_now.items() if v)}"
    assert list(tmp_path.iterdir()) == [], "the scheduler wrote a schedule file"

    # Interval entries wait exactly one interval from the restart.
    for name in ("process-pending-emails", "poll-pending-payments", "interview-auto-complete"):
        entry = restarted.schedule[name]
        expected = settings.CELERY_BEAT_SCHEDULE[name]["schedule"]
        assert entry.is_due()[1] == pytest.approx(expected, abs=1), name

    # A daily entry waits for its next time of day after the restart, never less.
    condition_expiry = restarted.schedule["condition-expiry"]
    next_run = condition_expiry.is_due()[1]
    assert 0 < next_run <= 24 * 3600
    restarted.close()
    assert list(tmp_path.iterdir()) == []
