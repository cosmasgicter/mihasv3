"""``apps.accounts.permissions.catalog_permission_classes`` (fixall F3.3, finding W1-R1-4).

finish-2026-11-21 problem 2 removed the import cycle between ``apps.accounts`` and
``apps.catalog``: an accounts view names the catalog capability classes through this
helper, which resolves them lazily, the first time DRF or a tool uses the list.
``scripts/check_circular_imports.py`` reads only module-level imports, so it would not
notice an edit that resolves the list eagerly; these tests do. They pin:

* an unknown class name is refused at once, with ``ValueError``, so a typo fails at
  import and not at the first request;
* a known name resolves to the real class, in the order given;
* importing every module of ``apps.accounts`` and reading a view's
  ``permission_classes`` attribute leaves ``apps.catalog.permissions`` unloaded; using
  the list loads it. Checked in a new interpreter, because this test session has long
  since imported the catalog.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from rest_framework.permissions import IsAuthenticated

from apps.accounts.permissions import CATALOG_PERMISSION_CLASS_NAMES, catalog_permission_classes

BACKEND_DIR = Path(__file__).resolve().parents[2]


def test_an_unknown_class_name_raises_value_error_at_once():
    with pytest.raises(ValueError, match=r"^not a catalog capability permission class: IsWizard, NotAClass$"):
        catalog_permission_classes(IsAuthenticated, "NotAClass", "HasTenantCapability", "IsWizard")


def test_known_names_resolve_to_the_catalog_classes_in_order():
    from apps.catalog.permissions import HasPlatformCapability, HasTenantCapability

    assert CATALOG_PERMISSION_CLASS_NAMES == {"HasTenantCapability", "HasPlatformCapability"}
    classes = catalog_permission_classes(IsAuthenticated, "HasTenantCapability", "HasPlatformCapability")
    assert list(classes) == [IsAuthenticated, HasTenantCapability, HasPlatformCapability]
    assert len(classes) == 3
    assert classes[1] is HasTenantCapability


_PROBE = r"""
import importlib, json, pkgutil, sys
import django
django.setup()
loaded = lambda: "apps.catalog.permissions" in sys.modules
out = {"after_setup": loaded()}
import apps.accounts
names = sorted(m.name for m in pkgutil.iter_modules(apps.accounts.__path__))
for name in names:
    importlib.import_module("apps.accounts." + name)
out["modules_imported"] = len(names)
out["after_importing_accounts"] = loaded()
from apps.accounts.admin_user_views import AdminCapabilitiesView
attribute = AdminCapabilitiesView.permission_classes
out["after_reading_the_attribute"] = loaded()
resolved = list(attribute)
out["after_using_the_list"] = loaded()
out["resolved"] = [cls.__module__ + "." + cls.__name__ for cls in resolved]
print("PROBE " + json.dumps(out))
"""


def test_importing_accounts_does_not_load_the_catalog_permissions():
    result = subprocess.run(
        [sys.executable, "-c", _PROBE], cwd=BACKEND_DIR, capture_output=True, text=True, timeout=120
    )
    lines = [line for line in result.stdout.splitlines() if line.startswith("PROBE ")]
    assert result.returncode == 0 and lines, result.stderr[-2000:]
    probe = json.loads(lines[-1][len("PROBE "):])
    assert probe["modules_imported"] > 20
    assert probe["after_setup"] is False
    assert probe["after_importing_accounts"] is False, "an apps.accounts module loads apps.catalog.permissions"
    assert probe["after_reading_the_attribute"] is False, "reading permission_classes resolved the list"
    assert probe["after_using_the_list"] is True
    assert probe["resolved"] == [
        "rest_framework.permissions.IsAuthenticated",
        "apps.catalog.permissions.HasTenantCapability",
    ]
