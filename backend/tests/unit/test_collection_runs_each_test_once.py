"""Each collected test runs once (fixall F3.6, finding W3-R1-6).

finish-2026-11-21 W3: a pytest selection named ``tests/property/test_capability_gated_writes.py``
twice, pytest collected the file twice, and the second run of the ``@given`` method
``TestCapabilityEndpointShape.test_payload_shape_holds_for_every_actor`` failed
Hypothesis's ``differing_executors`` health check, because its ``self`` was a new
instance. The health check is right and stays on. ``tests/conftest.py``'s
``pytest_collection_modifyitems`` keeps the first item of each node id instead.

The unit cases call the hook on stand-in items. The last case runs pytest on a file
named twice and on a file named once, in a new interpreter with its own test database
name, so it never touches this session's database.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit, urlunsplit

import pytest

from tests.conftest import pytest_collection_modifyitems

BACKEND_DIR = Path(__file__).resolve().parents[2]


class _Config:
    def __init__(self, keep_duplicates: bool = False) -> None:
        self.deselected: list = []
        self._keep = keep_duplicates
        self.hook = SimpleNamespace(pytest_deselected=lambda items: self.deselected.extend(items))

    def getoption(self, name, default=None):
        return self._keep if name == "keepduplicates" else default


def _items(*nodeids: str) -> list:
    return [SimpleNamespace(nodeid=nodeid, n=n) for n, nodeid in enumerate(nodeids)]


def test_a_repeated_node_id_runs_once_and_is_reported_as_deselected():
    items = _items("a.py::t1", "a.py::C::t2", "a.py::t1", "b.py::t3", "a.py::C::t2")
    config = _Config()
    pytest_collection_modifyitems(session=None, config=config, items=items)
    assert [(i.nodeid, i.n) for i in items] == [("a.py::t1", 0), ("a.py::C::t2", 1), ("b.py::t3", 3)]
    assert [(i.nodeid, i.n) for i in config.deselected] == [("a.py::t1", 2), ("a.py::C::t2", 4)]


def test_a_collection_without_repeats_is_left_as_it_is():
    items = _items("a.py::t1", "a.py::t2", "b.py::t1")
    before = list(items)
    config = _Config()
    pytest_collection_modifyitems(session=None, config=config, items=items)
    assert items == before
    assert config.deselected == []


def test_keep_duplicates_keeps_every_item():
    items = _items("a.py::t1", "a.py::t1")
    config = _Config(keep_duplicates=True)
    pytest_collection_modifyitems(session=None, config=config, items=items)
    assert len(items) == 2
    assert config.deselected == []


def _own_database_url() -> str:
    """This session's database server, with a database name no other session uses."""
    url = os.environ.get("DATABASE_URL", "")
    parts = urlsplit(url)
    if parts.scheme not in ("postgres", "postgresql"):
        pytest.skip("needs a Postgres DATABASE_URL")
    return urlunsplit(parts._replace(path=f"/f3_dedupe_{os.getpid()}"))


def _run_pytest(*args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": _own_database_url()}
    for name in ("PYTEST_XDIST_WORKER", "PYTEST_XDIST_WORKER_COUNT", "PYTEST_ADDOPTS"):
        env.pop(name, None)
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", *args],
        cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=600,
    )


def test_a_file_named_twice_runs_its_hypothesis_method_once():
    target = "tests/property/test_capability_endpoint_shape.py"
    twice = _run_pytest(target, target)
    once = _run_pytest(target)
    summary = lambda run: re.findall(r"\d+ (?:passed|failed|deselected|error)", run.stdout)
    assert once.returncode == 0, once.stdout[-2000:]
    assert twice.returncode == 0, twice.stdout[-3000:]
    assert "differing executors" not in twice.stdout + twice.stderr
    assert summary(once) == ["3 passed"]
    assert summary(twice) == ["3 passed", "3 deselected"]
