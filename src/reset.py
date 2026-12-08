"""Reset demo state: python -m src.reset [--load]

Deletes the SQLite database (offers, carts, orders, merchants, validation log) and regenerates the sample CSVs with
fresh timestamps. With --load it also publishes all four stores so you can skip the upload step.
"""
import os
import sys
from pathlib import Path

from . import db, sample_data


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    path = Path(os.environ.get("AICOMMERCE_DB", str(db.DEFAULT_DB)))
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(str(path) + suffix).unlink(missing_ok=True)
    print(f"deleted database {path}")
    sample_data.main()
    if "--load" in args:
        from .server import upload_catalog
        for store_id in sample_data.STORES:
            r = upload_catalog(store_id, str(sample_data.DATA / f"{store_id}.csv"))
            print(f"{store_id}: published {r['items']}, rejected {r['rejected']}, stale {r['published_but_stale']}")


if __name__ == "__main__":
    main()
