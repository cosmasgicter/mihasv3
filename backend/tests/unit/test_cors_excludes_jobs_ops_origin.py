"""Fixall F1.7: the jobs-ops origin stays out of CORS_ALLOWED_ORIGINS while jobs-ops is frozen.

Decided 2026-11-30 under the owner's full approval, as least privilege under decision D1
(the jobs-ops freeze). ``CORS_ALLOWED_ORIGINS`` applies to every API path, with
credentials allowed and ``X-CSRF-Token`` among the exposed headers, so a listed origin
gets the admissions app's reach: it can read any response for the signed-in user and pass
the CSRF check. The jobs-ops SPA no longer needs the origin: a build without
``VITE_JOBS_OPS_ENABLED=true`` shows its "not enabled" page and calls no API
(``apps/jobs-ops/tests/unit/appBuildNotEnabled.test.tsx``).

Both places the production value comes from are checked: the environment template the
new-server runbook copies (``deploy/.env.prod.example``) and ``prod.py``'s default. The
host names are read from the template, so the test follows a host-name change there.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
TEMPLATE = BACKEND_DIR.parent / "deploy" / ".env.prod.example"

# Placeholder values only; they are never real credentials. CORS_ALLOWED_ORIGINS is
# deliberately absent so the probe sees prod.py's default.
_PLACEHOLDER = {
    "SECRET_KEY": "placeholder-secret-key-" + "a" * 32,
    "JWT_SIGNING_KEY": "placeholder-jwt-signing-key-" + "a" * 32,
    "DATABASE_URL": "postgresql://placeholder-user:placeholder-pw@127.0.0.1:1/placeholder",
    "REDIS_URL": "redis://127.0.0.1:1/0",
    "ALLOWED_HOSTS": "placeholder.test",
    "S3_ENDPOINT_URL": "http://s3.placeholder.test",
    "S3_BUCKET": "placeholder-bucket",
    "S3_ACCESS_KEY": "placeholder-access",
    "S3_SECRET_KEY": "placeholder-secret",
    "LENCO_API_SECRET_KEY": "placeholder-lenco-secret",
    "LENCO_PUBLIC_KEY": "placeholder-lenco-public",
    "AUDIT_LOG_ENCRYPTION_KEY": "placeholder-audit-key-" + "a" * 32,
}

# Imports the settings module without django.setup(), so the startup check that refuses
# a missing CORS_ALLOWED_ORIGINS (CommonConfig.ready) does not run and the default shows.
_PROBE = (
    "import importlib, json\n"
    "module = importlib.import_module('config.settings.prod')\n"
    "print(json.dumps(module.CORS_ALLOWED_ORIGINS))\n"
)


def _template_values() -> dict[str, str]:
    values = {}
    for line in TEMPLATE.read_text().splitlines():
        match = re.match(r"^([A-Z][A-Z0-9_]*)=([^#\s]*)", line)
        if match:
            values[match.group(1)] = match.group(2)
    return values


def _origins(csv: str) -> list[str]:
    return [value.strip() for value in csv.split(",") if value.strip()]


def test_template_lists_the_app_and_api_origins_and_not_the_jobs_origin():
    values = _template_values()
    origins = _origins(values["CORS_ALLOWED_ORIGINS"])

    assert f"https://{values['APP_HOST']}" in origins
    assert f"https://{values['API_HOST']}" in origins
    assert f"https://{values['JOBS_HOST']}" not in origins, origins


def test_prod_default_leaves_the_jobs_origin_out():
    values = _template_values()
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "TESTING",
            "PYTEST_CURRENT_TEST",
            "DJANGO_SETTINGS_MODULE",
            "CORS_ALLOWED_ORIGINS",
            "GLITCHTIP_DSN",
        }
    }
    env.update(_PLACEHOLDER)
    result = subprocess.run(
        [sys.executable, "-c", _PROBE],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-500:]
    origins = json.loads(result.stdout.strip().splitlines()[-1])

    assert f"https://{values['APP_HOST']}" in origins
    assert f"https://{values['JOBS_HOST']}" not in origins, origins
