"""Stale-offer logic. An offer is expired if updated_at is older than FRESHNESS_MINUTES."""
import os
from datetime import datetime, timedelta, timezone


def freshness_minutes() -> int:
    return int(os.environ.get("FRESHNESS_MINUTES", "60"))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_ts(value: str) -> datetime:
    """Parse an ISO timestamp; naive values are treated as UTC. Raises ValueError if invalid."""
    dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def normalize_ts(value: str) -> str:
    """Canonical UTC string so SQL string comparison matches time ordering."""
    return parse_ts(value).astimezone(timezone.utc).isoformat(timespec="seconds")


def cutoff(now: datetime | None = None) -> str:
    """Offers with updated_at >= this string are fresh."""
    return ((now or utcnow()) - timedelta(minutes=freshness_minutes())).isoformat(timespec="seconds")


def is_fresh(updated_at: str, now: datetime | None = None) -> bool:
    return normalize_ts(updated_at) >= cutoff(now)
