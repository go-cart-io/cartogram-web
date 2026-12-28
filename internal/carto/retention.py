"""Cartogram timestamps are UTC. The daily cleanup also covers older previews."""

from datetime import UTC, datetime, timedelta

from database import db
from models import CartogramEntry

RETENTION = timedelta(days=366)
PREVIEW = timedelta(days=1)


def preview_access(created):
    # Keep the existing backdated timestamp representation, including old rows.
    return created - RETENTION + PREVIEW


def refresh_access(key):
    try:
        updated = CartogramEntry.query.filter_by(string_key=key).update(
            {CartogramEntry.date_accessed: datetime.now(UTC)}
        )
        db.session.commit()
        return bool(updated)
    except Exception:
        db.session.rollback()
        raise
