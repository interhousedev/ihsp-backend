"""legal_0005: the default drafts cover every series and state the precedence."""

import importlib.util
from pathlib import Path
from types import ModuleType

from app.modules.legal.domain.models import (
    ADMISSION_SCOPE,
    KINDS,
    LOCALES,
    kind_fits_scope,
)
from app.shared.contracts.legal import GLOBAL_APP

PATH = (
    Path(__file__).resolve().parents[3]
    / "migrations/versions/legal/legal_0005_default_drafts.py"
)
PLACEHOLDERS = ("<OPERATOR_LEGAL_NAME>", "<OPERATOR_INN>", "<CONTACT_EMAIL>")


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("legal_0005", PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_kind_has_a_draft_in_its_scope() -> None:
    """Global kinds go to global, admission kinds to the admission scope."""
    keys = set(_migration().DRAFTS)
    expected = {
        (k, ADMISSION_SCOPE if k.startswith("admission_") else GLOBAL_APP)
        for k in KINDS
    }
    assert keys == expected
    assert all(kind_fits_scope(kind, scope) for kind, scope in keys)


def test_drafts_are_complete_and_state_russian_precedence() -> None:
    """Every locale has a title, a body, the operator block and the clause."""
    module = _migration()
    for key in module.DRAFTS:
        title, body = module.document(key)
        for locale in LOCALES:
            assert title[locale].strip(), (key, locale)
            assert module.PRECEDENCE[locale] in body[locale], (key, locale)
            for placeholder in PLACEHOLDERS:
                assert placeholder in body[locale], (key, locale, placeholder)
        assert "русском" in body["ru"] and "rus tilidagi" in body["uz"]
        assert "Russian version prevails" in body["en"]


def test_drafts_never_name_the_brand() -> None:
    """Bodies are stored raw, so the brand never appears literally."""
    module = _migration()
    for key in module.DRAFTS:
        title, body = module.document(key)
        for value in (*title.values(), *body.values()):
            assert "IHT" not in value and "IHSP" not in value, key
