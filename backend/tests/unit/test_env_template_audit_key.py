"""The env template tells the operator to make AUDIT_LOG_ENCRYPTION_KEY a Fernet key.

Found by the fixall F1.9 deploy rehearsal: the template said ``CHANGE_ME_32+_chars``, and
a random 32-character string (what that hint produces, and what the earlier rehearsal's
own ``.env`` held) is not a Fernet key. Production then starts, because ``prod.py`` only
requires the name to be set, but ``apps.common.audit_network`` logs ``Invalid
AUDIT_LOG_ENCRYPTION_KEY configuration`` on every audited request and stores no encrypted
network context. The template must name a Fernet key and give a command that makes one;
this test runs that command and checks its output with ``Fernet``.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from cryptography.fernet import Fernet

TEMPLATE = Path(__file__).resolve().parents[3] / "deploy" / ".env.prod.example"


def _guidance() -> list[str]:
    lines = TEMPLATE.read_text().splitlines()
    index = next(i for i, line in enumerate(lines) if line.startswith("AUDIT_LOG_ENCRYPTION_KEY="))
    comments = []
    for line in reversed(lines[:index]):
        if not line.startswith("#"):
            break
        comments.insert(0, line)
    return comments + [lines[index]]


def test_the_template_asks_for_a_fernet_key():
    text = "\n".join(_guidance())
    assert "Fernet" in text, f"deploy/.env.prod.example must say AUDIT_LOG_ENCRYPTION_KEY is a Fernet key:\n{text}"
    assert "CHANGE_ME_32+_chars" not in text, "the old hint asks for a 32+ character string, which is not a Fernet key"


def test_the_templates_generator_makes_a_valid_fernet_key():
    commands = [m.group(1) for line in _guidance() for m in [re.search(r"python3 -c '([^']+)'", line)] if m]
    assert commands, "the template gives no command that generates the key"
    key = subprocess.run([sys.executable, "-c", commands[0]], capture_output=True, text=True, check=True).stdout.strip()
    Fernet(key.encode())  # raises for anything that is not a Fernet key
    assert len(key) == 44


def test_the_placeholder_itself_is_not_mistaken_for_a_key():
    value = _guidance()[-1].split("=", 1)[1]
    assert value.startswith("CHANGE_ME"), value
