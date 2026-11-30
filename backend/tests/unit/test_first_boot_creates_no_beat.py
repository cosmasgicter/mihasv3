"""The first boot after an outage creates no beat container (fixall F1.3, F1-R1-4).

Decided 2026-11-30 under the owner's full approval: the first boot starts web and
the worker only, and no beat container exists until ``manage.py outage_recovery
--apply`` has run. The deploy workflow runs ``docker compose -f
docker-compose.prod.yml --env-file .env up -d --wait`` over every service, so beat
sits behind the ``beat`` compose profile: compose creates it only once
``COMPOSE_PROFILES=beat`` is in the server's ``.env`` (new-server runbook, section
6, step 8), and from then on every deploy recreates it with the new image.

These tests fail if beat loses its profile, if another production service gains
one (it would then never start), if the env template turns beat on, or if the
deploy workflow forces the profile on.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[3]
PROD_COMPOSE = REPO / "deploy" / "docker-compose.prod.yml"
ENV_TEMPLATE = REPO / "deploy" / ".env.prod.example"
DEPLOY_WORKFLOW = REPO / ".github" / "workflows" / "deploy.yml"


def _services() -> dict:
    return yaml.safe_load(PROD_COMPOSE.read_text())["services"]


def test_beat_is_behind_the_beat_profile():
    assert _services()["beat"].get("profiles") == ["beat"], (
        "deploy/docker-compose.prod.yml: beat must carry profiles: [\"beat\"] so the first boot creates no beat container"
    )


def test_every_other_production_service_starts_without_a_profile():
    with_profiles = {name: s["profiles"] for name, s in _services().items() if name != "beat" and s.get("profiles")}
    assert with_profiles == {}, f"these services would never start on a deploy: {with_profiles}"


def test_the_env_template_does_not_turn_beat_on():
    active = [
        line.strip()
        for line in ENV_TEMPLATE.read_text().splitlines()
        if re.match(r"^\s*COMPOSE_PROFILES\s*=", line)
    ]
    assert all("beat" not in line.split("=", 1)[1] for line in active), (
        f"deploy/.env.prod.example must not activate the beat profile for a new server's first boot: {active}"
    )


def test_the_deploy_workflow_does_not_force_the_beat_profile():
    workflow = DEPLOY_WORKFLOW.read_text()
    assert "--profile" not in workflow
    assert "COMPOSE_PROFILES" not in workflow
