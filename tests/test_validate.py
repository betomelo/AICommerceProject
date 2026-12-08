import pytest

from src.validate import validate_rows
from tests.conftest import make_row


def reasons(*rows):
    return [r["reason"] for r in validate_rows(list(rows), "s1")["rejected_rows"]]


def test_good_row_is_clean():
    out = validate_rows([make_row()], "s1")
    assert len(out["clean_rows"]) == 1 and out["rejected_rows"] == []


@pytest.mark.parametrize("price", ["-5", "0", "abc"])
def test_bad_price_rejected(price):
    assert reasons(make_row(price=price))


@pytest.mark.parametrize("currency", ["", "XYZ", "dollars"])
def test_bad_currency_rejected(currency):
    assert reasons(make_row(currency=currency))


@pytest.mark.parametrize("stock", ["-1", "2.5", "lots", ""])
def test_bad_stock_rejected(stock):
    assert reasons(make_row(stock=stock))


def test_missing_required_field_rejected():
    assert "missing required" in reasons(make_row(sku=""))[0]


def test_duplicate_sku_size_rejected_but_first_kept():
    out = validate_rows([make_row(), make_row(stock="9")], "s1")
    assert len(out["clean_rows"]) == 1 and "duplicate" in out["rejected_rows"][0]["reason"]


def test_same_sku_different_size_is_not_duplicate():
    assert not reasons(make_row(size="9"), make_row(size="10"))


def test_validation_run_is_logged(upload):
    from src import db
    upload([make_row(), make_row(price="-1", sku="X")])
    log = db.connect().execute("SELECT * FROM validation_log").fetchone()
    assert (log["store_id"], log["total"], log["clean"], log["rejected"]) == ("s1", 2, 1, 1)
