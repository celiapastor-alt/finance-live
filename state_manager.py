"""
Persistent state for the reminder workflow.

Schema
------
invoice_reminders
    id               INTEGER PK
    invoice_id       TEXT     – Holded invoice ID
    invoice_number   TEXT     – human-readable number (e.g. F-2024-001)
    facility_name    TEXT
    facility_email   TEXT
    reminder_type    TEXT     – 'pre_due' | 'overdue'
    reminder_index   INTEGER  – 1 = first reminder, 2 = second, …
    sent_at          TEXT     – ISO-8601 UTC timestamp
    reply_detected   INTEGER  – 0/1
    manual_review    INTEGER  – 0/1
    notes            TEXT

The table is keyed on (invoice_id, reminder_type) for pre_due reminders
(we only ever send one), and we insert a new row for every overdue reminder.
"""

import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_dt(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


class StateManager:
    def __init__(self, db_path: str):
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self._db_path = db_path
        self._init_db()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self):
        with self._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS invoice_reminders (
                    id               INTEGER PRIMARY KEY AUTOINCREMENT,
                    invoice_id       TEXT    NOT NULL,
                    invoice_number   TEXT    NOT NULL,
                    facility_name    TEXT    NOT NULL DEFAULT '',
                    facility_email   TEXT    NOT NULL DEFAULT '',
                    reminder_type    TEXT    NOT NULL,
                    reminder_index   INTEGER NOT NULL DEFAULT 1,
                    sent_at          TEXT    NOT NULL,
                    reply_detected   INTEGER NOT NULL DEFAULT 0,
                    manual_review    INTEGER NOT NULL DEFAULT 0,
                    notes            TEXT    DEFAULT ''
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_invoice_type
                ON invoice_reminders(invoice_id, reminder_type)
            """)

    # ── Pre-due helpers ───────────────────────────────────────────────────────

    def pre_due_reminder_sent(self, invoice_id: str) -> bool:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT 1 FROM invoice_reminders WHERE invoice_id=? AND reminder_type='pre_due'",
                (invoice_id,),
            ).fetchone()
            return row is not None

    def record_pre_due_reminder(
        self, invoice_id: str, invoice_number: str, facility_name: str, facility_email: str
    ):
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO invoice_reminders
                   (invoice_id, invoice_number, facility_name, facility_email,
                    reminder_type, reminder_index, sent_at)
                   VALUES (?, ?, ?, ?, 'pre_due', 1, ?)""",
                (invoice_id, invoice_number, facility_name, facility_email, _now_iso()),
            )
        logger.info("Recorded pre-due reminder for invoice %s", invoice_number)

    # ── Overdue helpers ───────────────────────────────────────────────────────

    def get_last_overdue_reminder(self, invoice_id: str) -> Optional[sqlite3.Row]:
        """Return the most recent overdue reminder row, or None."""
        with self._conn() as conn:
            return conn.execute(
                """SELECT * FROM invoice_reminders
                   WHERE invoice_id=? AND reminder_type='overdue'
                   ORDER BY reminder_index DESC LIMIT 1""",
                (invoice_id,),
            ).fetchone()

    def record_overdue_reminder(
        self,
        invoice_id: str,
        invoice_number: str,
        facility_name: str,
        facility_email: str,
        reminder_index: int,
    ):
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO invoice_reminders
                   (invoice_id, invoice_number, facility_name, facility_email,
                    reminder_type, reminder_index, sent_at)
                   VALUES (?, ?, ?, ?, 'overdue', ?, ?)""",
                (
                    invoice_id,
                    invoice_number,
                    facility_name,
                    facility_email,
                    reminder_index,
                    _now_iso(),
                ),
            )
        logger.info(
            "Recorded overdue reminder #%d for invoice %s", reminder_index, invoice_number
        )

    def mark_reply_detected(self, invoice_id: str):
        """Update the latest overdue reminder row to flag a reply."""
        with self._conn() as conn:
            conn.execute(
                """UPDATE invoice_reminders SET reply_detected=1
                   WHERE invoice_id=? AND reminder_type='overdue'
                   AND id=(
                       SELECT id FROM invoice_reminders
                       WHERE invoice_id=? AND reminder_type='overdue'
                       ORDER BY reminder_index DESC LIMIT 1
                   )""",
                (invoice_id, invoice_id),
            )

    def mark_manual_review(self, invoice_id: str, note: str = ""):
        """Flag the latest overdue reminder as needing manual review."""
        with self._conn() as conn:
            conn.execute(
                """UPDATE invoice_reminders SET manual_review=1, notes=?
                   WHERE invoice_id=? AND reminder_type='overdue'
                   AND id=(
                       SELECT id FROM invoice_reminders
                       WHERE invoice_id=? AND reminder_type='overdue'
                       ORDER BY reminder_index DESC LIMIT 1
                   )""",
                (note, invoice_id, invoice_id),
            )

    def is_pending_manual_review(self, invoice_id: str) -> bool:
        """True if the invoice is already awaiting manual review."""
        with self._conn() as conn:
            row = conn.execute(
                """SELECT 1 FROM invoice_reminders
                   WHERE invoice_id=? AND reminder_type='overdue' AND manual_review=1""",
                (invoice_id,),
            ).fetchone()
            return row is not None

    # ── Reporting ─────────────────────────────────────────────────────────────

    def get_all_reminders(self) -> list:
        with self._conn() as conn:
            return conn.execute(
                "SELECT * FROM invoice_reminders ORDER BY sent_at DESC"
            ).fetchall()
