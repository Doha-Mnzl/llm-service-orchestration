"""Chargement de TEST_DATABASE_URL depuis .env (Phase 2.7).

Seule cette clé est lue ; l'environnement existant est prioritaire ; le garde-fou
« nom de base contenant test » reste appliqué quelle que soit la source.
"""

import pytest

from tests.conftest import assert_test_database, load_test_database_url

URL = "postgresql://lso:lso@localhost:5433/lso_test"


def _env(tmp_path, content):
    path = tmp_path / ".env"
    path.write_text(content, encoding="utf-8")
    return path


def test_loads_value_from_env_file(tmp_path):
    environ = {}
    load_test_database_url(_env(tmp_path, f"TEST_DATABASE_URL={URL}\n"), environ)
    assert environ == {"TEST_DATABASE_URL": URL}


def test_existing_variable_is_not_overwritten(tmp_path):
    environ = {"TEST_DATABASE_URL": "postgresql://x@h/autre_test"}
    load_test_database_url(_env(tmp_path, f"TEST_DATABASE_URL={URL}\n"), environ)
    assert environ == {"TEST_DATABASE_URL": "postgresql://x@h/autre_test"}


def test_existing_empty_variable_is_not_overwritten(tmp_path):
    """`TEST_DATABASE_URL= pytest` reste le moyen de forcer l'ignorance des tests db."""
    environ = {"TEST_DATABASE_URL": ""}
    load_test_database_url(_env(tmp_path, f"TEST_DATABASE_URL={URL}\n"), environ)
    assert environ == {"TEST_DATABASE_URL": ""}


def test_missing_env_file_is_ignored(tmp_path):
    environ = {}
    load_test_database_url(tmp_path / ".env", environ)
    assert environ == {}


def test_other_keys_are_never_loaded(tmp_path):
    environ = {}
    content = f"CATALOG_SERVICE_TOKENS=orchestrator:secret\nGROQ_API_KEY=abc\nTEST_DATABASE_URL={URL}\n"
    load_test_database_url(_env(tmp_path, content), environ)
    assert environ == {"TEST_DATABASE_URL": URL}


@pytest.mark.parametrize("line", [
    f"export TEST_DATABASE_URL={URL}",
    f'TEST_DATABASE_URL="{URL}"',
    f"TEST_DATABASE_URL='{URL}'",
    f"  TEST_DATABASE_URL = {URL}  ",
])
def test_accepts_export_quotes_and_spaces(tmp_path, line):
    environ = {}
    load_test_database_url(_env(tmp_path, f"# commentaire\n\n{line}\n"), environ)
    assert environ == {"TEST_DATABASE_URL": URL}


def test_commented_line_is_ignored(tmp_path):
    environ = {}
    load_test_database_url(_env(tmp_path, f"# TEST_DATABASE_URL={URL}\n"), environ)
    assert environ == {}


def test_database_guard_still_applies_to_value_from_env_file(tmp_path):
    environ = {}
    load_test_database_url(_env(tmp_path, "TEST_DATABASE_URL=postgresql://lso:lso@localhost:5433/lso\n"), environ)
    with pytest.raises(pytest.UsageError):
        assert_test_database(environ["TEST_DATABASE_URL"])
