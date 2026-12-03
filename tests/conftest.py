import pytest

import database.db as database


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "netcheck-test.db")
    database.init_db()
    return database
