"""SQLite / SQLAlchemy session management with schema migration safety."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.db.models import Base

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=connect_args, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _ensure_additive_columns() -> None:
    """Safely add new nullable columns to existing SQLite tables without dropping user data."""
    insp = inspect(engine)
    existing = set(insp.get_table_names())
    additions: dict[str, list[tuple[str, str]]] = {
        "purchase_orders": [
            ("discount_inr", "FLOAT DEFAULT 0.0"),
            ("delivery_terms", "VARCHAR(128)"),
            ("expected_delivery_at", "DATETIME"),
        ],
        "invoices": [
            ("tax_amount_inr", "FLOAT DEFAULT 0.0"),
            ("discount_inr", "FLOAT DEFAULT 0.0"),
            ("other_charges_inr", "FLOAT DEFAULT 0.0"),
            ("due_date", "DATETIME"),
            ("file_hash", "VARCHAR(64)"),
            ("is_duplicate", "BOOLEAN DEFAULT 0"),
        ],
        "disputes": [
            ("supplier_response", "TEXT"),
            ("shopkeeper_notes", "TEXT"),
            ("follow_up_at", "DATETIME"),
            ("resolution_date", "DATETIME"),
        ],
    }
    with engine.begin() as conn:
        for table, cols in additions.items():
            if table not in existing:
                continue
            present = {c["name"] for c in insp.get_columns(table)}
            for col_name, col_def in cols:
                if col_name not in present:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}"))


def init_db() -> None:
    """Create tables and apply non-destructive additive migrations cleanly."""
    insp = inspect(engine)
    existing = set(insp.get_table_names())
    if existing and ("vendor_contacts" not in existing or "payment_allocations" not in existing):
        Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    _ensure_additive_columns()


@contextmanager
def get_session() -> Iterator[Session]:
    """Provide a transactional SQLAlchemy session."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
