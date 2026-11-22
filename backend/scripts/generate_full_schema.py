#!/usr/bin/env python3
"""Print the PostgreSQL DDL that the Django models describe, to standard output.

Uses Django's PostgreSQL schema editor in collect_sql=True mode, so no database
connection is needed. The output is for drift comparison only (for example
against ``python manage.py schema_manifest`` of a real database):

    python3 scripts/generate_full_schema.py > /tmp/model-ddl.sql

It never writes ``00_full_schema.sql``. Since Spec B task 6.1 that file is the
verified baseline captured from the Neon authoring database (see
``backend/scripts/BASELINE.md``), and the models are not a source for it.
"""

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

# ---------------------------------------------------------------------------
# Setup path and environment variables for Django initialization
# ---------------------------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent

if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

# Set environment variables to bypass checks and load postgresql engine
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
os.environ["TESTING"] = "1"
os.environ["SECRET_KEY"] = "schema-gen-secret-key-placeholder"
os.environ["JWT_SIGNING_KEY"] = "schema-gen-jwt-signing-key-placeholder"
os.environ["DATABASE_URL"] = "postgresql://postgres:postgres@localhost:5432/mihas_prod"
os.environ["REDIS_URL"] = "redis://localhost:6379/0"
os.environ["CELERY_BROKER_URL"] = "redis://localhost:6379/0"

import django
django.setup()

from django.apps import apps
from django.db import connection

# ---------------------------------------------------------------------------
# Mock connection to prevent live TCP socket connection attempts
# ---------------------------------------------------------------------------
connection.connect = MagicMock()
connection.ensure_connection = MagicMock()
connection.check_constraints = MagicMock()

# Mock cursor
mock_cursor = MagicMock()
mock_cursor.execute = MagicMock()
mock_cursor.fetchall = MagicMock(return_value=[])
mock_cursor.fetchone = MagicMock(return_value=None)
connection.cursor = MagicMock(return_value=mock_cursor)
connection._cursor = MagicMock(return_value=mock_cursor)

# ---------------------------------------------------------------------------
# Generate DDL
# ---------------------------------------------------------------------------
print("Generating DDL from the Django models (drift comparison only)...", file=sys.stderr)

collected_statements = []

# Header
header = """-- =============================================================================
-- DDL generated from the Django model definitions (django.db.backends.postgresql),
-- for drift comparison only. Not the baseline: see backend/scripts/BASELINE.md.
-- =============================================================================

"""
collected_statements.append(header)

# Create schema statements using Django's SchemaEditor in SQL collection mode
with connection.schema_editor(collect_sql=True) as schema_editor:
    # Sort models by db_table name for consistent, reproducible diffs
    models = sorted(apps.get_models(), key=lambda m: m._meta.db_table)
    
    for model in models:
        # Django's default behavior is to skip managed = False models.
        # But we want to generate DDL for all of them! So temporarily force managed = True.
        original_managed = model._meta.managed
        model._meta.managed = True
        try:
            schema_editor.create_model(model)
        finally:
            model._meta.managed = original_managed

# Retrieve the collected statements
raw_ddl_statements = schema_editor.collected_sql

# We'll clean each DDL statement and append semicolons
for sql in raw_ddl_statements:
    sql_str = str(sql).strip()
    if sql_str:
        if not sql_str.endswith(";"):
            sql_str += ";"
        collected_statements.append(sql_str + "\n\n")

# ---------------------------------------------------------------------------
# Append custom production-hardening PostgreSQL indexes
# ---------------------------------------------------------------------------
custom_indexes = """-- =============================================================================
-- Custom Production-Hardening Partial & Unique Indexes
-- =============================================================================

CREATE UNIQUE INDEX IF NOT EXISTS uq_payments_transaction_reference_present
ON payments (transaction_reference)
WHERE transaction_reference IS NOT NULL AND transaction_reference <> '';

CREATE UNIQUE INDEX IF NOT EXISTS uq_payments_one_active_per_application
ON payments (application_id)
WHERE application_id IS NOT NULL AND status IN ('pending', 'deferred');

CREATE UNIQUE INDEX IF NOT EXISTS uq_payments_receipt_number
ON payments (receipt_number)
WHERE receipt_number IS NOT NULL AND receipt_number <> '';

CREATE INDEX IF NOT EXISTS idx_payments_application_status
ON payments (application_id, status);

CREATE INDEX IF NOT EXISTS idx_payments_user_status
ON payments (user_id, status);

CREATE INDEX IF NOT EXISTS idx_payments_status_created_at
ON payments (status, created_at);

CREATE UNIQUE INDEX IF NOT EXISTS uq_webhook_processed_reference_event
ON webhook_event_logs (reference, event_type)
WHERE processed IS TRUE;
"""

collected_statements.append(custom_indexes)

# Print to standard output; never write 00_full_schema.sql (Spec B task 6.1).
sys.stdout.write("".join(collected_statements))

print("Model DDL written to standard output.", file=sys.stderr)
