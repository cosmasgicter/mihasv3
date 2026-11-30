"""The new-server runbook looks for the warning a 404 without Lenco's body leaves (fixall F1-R2-4).

The expiry sweep expires a stale pending payment on a 404 only when the 404 carries Lenco's
documented JSON body (F1-R1-6). Any other 404 counts as "provider unreachable": the payment
stays pending and is asked about again an hour later. So if Lenco's live 404 ever differs from
its documented example, no stale payment expires, and a student whose payment stays pending is
offered no new payment. The only sign is the WARNING ``_call_lenco_collection_status`` logs,
which reaches no error tracker (the Sentry SDK's default logging integration turns only ERROR
records into events). ``docs/runbooks/new-server-deploy.md`` section 7 therefore has the
operator grep the worker's log for it after beat's first payment poll. These tests keep the
phrase the runbook greps for and the message the code logs in step.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

from apps.documents.payment_helpers import _call_lenco_collection_status

RUNBOOK = Path(__file__).resolve().parents[3] / "docs" / "runbooks" / "new-server-deploy.md"
PHRASE = "without Lenco's own error body"


def _section_7() -> str:
    text = RUNBOOK.read_text()
    start = text.index("\n## 7. ")
    return text[start : text.index("\n## 8. ", start)]


def test_a_404_without_lencos_body_logs_the_phrase_the_runbook_looks_for(caplog):
    proxy_page = MagicMock(status_code=404, headers={"Content-Type": "text/html"})
    proxy_page.json.side_effect = ValueError("not JSON")
    proxy_page.raise_for_status.side_effect = requests.HTTPError("404")
    with caplog.at_level(logging.WARNING, logger="apps.documents.payment_helpers"), patch(
        "requests.get", return_value=proxy_page
    ):
        _call_lenco_collection_status("BNL-REF", "sk", "https://api.lenco.example", 10)
    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert any(PHRASE in message for message in warnings), warnings


def test_section_7_greps_the_workers_log_for_it_after_the_first_payment_poll():
    section = _section_7()
    command = re.search(r"logs[^\n|]*\bcelery\b[^\n|]*\|\s*grep -F \"" + re.escape(PHRASE) + '"', section)
    assert command, f"section 7 of {RUNBOOK.name} must grep celery's log for {PHRASE!r}"
    assert "payment poll" in section, "section 7 must say the check follows beat's first payment poll"
