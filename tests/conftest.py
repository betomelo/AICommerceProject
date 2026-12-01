import csv
from datetime import datetime, timedelta, timezone

import pytest

from src.validate import COLUMNS


def ts(minutes_ago: int = 5) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")


def make_row(**over) -> dict:
    row = dict(store_id="s1", store_name="Shop One", zip="02115", sku="SH1", name="Running Shoes",
               size="9", price="100", currency="USD", stock="5", updated_at=ts())
    row.update(over)
    return row


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv("AICOMMERCE_DB", str(tmp_path / "test.sqlite3"))
    monkeypatch.setenv("FRESHNESS_MINUTES", "60")


@pytest.fixture
def upload(tmp_path):
    """upload(rows, store_id='s1') -> result of upload_catalog for a CSV made from rows."""
    from src import server

    def _upload(rows, store_id="s1"):
        path = tmp_path / f"{store_id}.csv"
        with path.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            w.writeheader()
            w.writerows(rows)
        return server.upload_catalog(store_id, str(path))

    return _upload
