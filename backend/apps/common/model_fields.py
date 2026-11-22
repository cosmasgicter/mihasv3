"""Model fields that name the column type the real schema has.

Spec B (platform-simplification-and-polish) task 6.4, Requirement 7.3: the test
``tests/integration/test_sql_schema_matches_models.py`` fails when a model and
the SQL-built schema disagree on a column's type. Three columns of the real
schema (the Neon capture of task 6.1) have a type no built-in field produces,
while the application validates their values the usual way. Each field below
keeps the parent's validation, form and serializer behaviour and changes only
the type Django reports for the column. Every model here is ``managed = False``,
so Django never creates or alters these columns.
"""

from __future__ import annotations

from django.db import models


class FixedLengthCharField(models.CharField):
    """A ``character(n)`` column, for a value that always has exactly ``max_length`` characters."""

    def db_type(self, connection):
        return f"char({self.max_length})"


class UnboundedVarcharField(models.CharField):
    """An unbounded ``character varying`` column whose values the application keeps to ``max_length``."""

    def db_type(self, connection):
        return "varchar"


class TextEmailField(models.EmailField):
    """A ``text`` column holding an email address the application validates as an EmailField."""

    def db_type(self, connection):
        return "text"


__all__ = ["FixedLengthCharField", "TextEmailField", "UnboundedVarcharField"]
