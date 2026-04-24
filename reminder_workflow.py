"""
Core reminder workflow.

Decision logic
--------------

For every invoice fetched from Holded:

1.  Status = pending AND days_until_due <= PRE_DUE_REMINDER_DAYS AND > 0
      → send "nearly due" email (once per invoice)

2.  Status = overdue (late), no reminder ever sent
      → send first overdue reminder via Holded (includes PDF) + record in DB

3.  Status = overdue, last reminder sent >= FOLLOW_UP_DAYS days ago,
    invoice not already in manual review
      → check Gmail inbox for any reply from the facility since last reminder
          • reply found  → notify admin, mark manual_review, stop auto-reminders
          • no reply     → send another overdue reminder, increment counter

Invoices already in manual_review are skipped (no further automated action).
"""

import logging
from datetime import datetime, timezone

from config import config
from gmail_client import GmailClient
from holded_client import HoldedClient, Invoice
from state_manager import StateManager
import templates

logger = logging.getLogger(__name__)


class ReminderWorkflow:
    def __init__(
        self,
        holded: HoldedClient,
        gmail: GmailClient,
        state: StateManager,
    ):
        self._holded = holded
        self._gmail = gmail
        self._state = state

    # ── Public entry point ────────────────────────────────────────────────────

    def run(self):
        logger.info("=== Starting reminder workflow run ===")
        invoices = self._holded.get_pending_and_overdue_invoices()
        logger.info("Fetched %d pending/overdue invoices from Holded", len(invoices))

        counts = {"pre_due": 0, "overdue_first": 0, "overdue_followup": 0, "manual_review": 0, "skipped": 0}

        for invoice in invoices:
            result = self._process_invoice(invoice)
            counts[result] = counts.get(result, 0) + 1

        logger.info(
            "Run complete — pre_due=%d, overdue_first=%d, followup=%d, "
            "manual_review_flagged=%d, skipped=%d",
            counts["pre_due"],
            counts["overdue_first"],
            counts["overdue_followup"],
            counts["manual_review"],
            counts["skipped"],
        )

    # ── Per-invoice logic ─────────────────────────────────────────────────────

    def _process_invoice(self, invoice: Invoice) -> str:
        """Process one invoice. Returns a string label describing what was done."""

        if not invoice.contact_email:
            logger.warning(
                "Invoice %s (%s) has no contact email — skipping",
                invoice.doc_number, invoice.id,
            )
            return "skipped"

        # ── Already in manual review → skip all automation ──────────────────
        if self._state.is_pending_manual_review(invoice.id):
            logger.debug("Invoice %s is in manual review — skipping", invoice.doc_number)
            return "skipped"

        # ── Pending: check for pre-due window ────────────────────────────────
        if invoice.is_pending:
            days = invoice.days_until_due
            if days is not None and 0 < days <= config.pre_due_reminder_days:
                return self._handle_pre_due(invoice)
            return "skipped"

        # ── Overdue ──────────────────────────────────────────────────────────
        if invoice.is_overdue:
            return self._handle_overdue(invoice)

        return "skipped"

    # ── Pre-due ───────────────────────────────────────────────────────────────

    def _handle_pre_due(self, invoice: Invoice) -> str:
        if self._state.pre_due_reminder_sent(invoice.id):
            logger.debug(
                "Pre-due reminder already sent for invoice %s", invoice.doc_number
            )
            return "skipped"

        subject = templates.pre_due_subject(invoice.doc_number)
        body = templates.pre_due_body(
            contact_name=invoice.contact_name,
            invoice_number=invoice.doc_number,
            due_date=invoice.due_date,
            total=invoice.total,
            currency=invoice.currency,
        )

        # Pre-due is a heads-up only — send via Gmail (no PDF needed yet)
        ok = self._gmail.send_email(invoice.contact_email, subject, body)
        if ok:
            self._state.record_pre_due_reminder(
                invoice.id, invoice.doc_number,
                invoice.contact_name, invoice.contact_email,
            )
            logger.info(
                "Pre-due reminder sent for invoice %s → %s",
                invoice.doc_number, invoice.contact_email,
            )
            return "pre_due"
        return "skipped"

    # ── Overdue ───────────────────────────────────────────────────────────────

    def _handle_overdue(self, invoice: Invoice) -> str:
        last = self._state.get_last_overdue_reminder(invoice.id)

        if last is None:
            return self._send_overdue_reminder(invoice, reminder_index=1)

        # Check if FOLLOW_UP_DAYS have passed since the last reminder
        sent_at = self._parse_sent_at(last["sent_at"])
        if sent_at is None:
            return "skipped"

        now = datetime.now(timezone.utc)
        days_since = (now - sent_at).days

        if days_since < config.follow_up_days:
            logger.debug(
                "Invoice %s: %d/%d days since last reminder — not yet time",
                invoice.doc_number, days_since, config.follow_up_days,
            )
            return "skipped"

        # Time for follow-up: check for a reply first
        has_reply = self._gmail.has_reply_from(invoice.contact_email, since=sent_at)
        if has_reply:
            self._state.mark_reply_detected(invoice.id)
            self._state.mark_manual_review(
                invoice.id,
                note=f"Reply detected from {invoice.contact_email} after reminder #{last['reminder_index']}",
            )
            self._notify_manual_review(invoice)
            logger.info(
                "Reply detected for invoice %s — flagged for manual review",
                invoice.doc_number,
            )
            return "manual_review"

        next_index = int(last["reminder_index"]) + 1
        return self._send_overdue_reminder(invoice, reminder_index=next_index)

    def _send_overdue_reminder(self, invoice: Invoice, reminder_index: int) -> str:
        if reminder_index == 1:
            subject = templates.overdue_subject(invoice.doc_number)
            body = templates.overdue_body(
                contact_name=invoice.contact_name,
                invoice_number=invoice.doc_number,
                due_date=invoice.due_date,
                total=invoice.total,
                currency=invoice.currency,
            )
        else:
            subject = templates.overdue_followup_subject(invoice.doc_number, reminder_index)
            body = templates.overdue_followup_body(
                contact_name=invoice.contact_name,
                invoice_number=invoice.doc_number,
                due_date=invoice.due_date,
                total=invoice.total,
                currency=invoice.currency,
                reminder_index=reminder_index,
            )

        # Use Holded to send — it attaches the PDF automatically
        ok = self._holded.send_invoice(invoice.id, invoice.contact_email, subject, body)
        if ok:
            self._state.record_overdue_reminder(
                invoice.id,
                invoice.doc_number,
                invoice.contact_name,
                invoice.contact_email,
                reminder_index,
            )
            logger.info(
                "Overdue reminder #%d sent for invoice %s → %s",
                reminder_index, invoice.doc_number, invoice.contact_email,
            )
            return "overdue_first" if reminder_index == 1 else "overdue_followup"
        return "skipped"

    def _notify_manual_review(self, invoice: Invoice):
        subject = templates.manual_review_subject(invoice.doc_number, invoice.contact_name)
        body = templates.manual_review_body(
            invoice_number=invoice.doc_number,
            facility_name=invoice.contact_name,
            facility_email=invoice.contact_email,
            total=invoice.total,
            currency=invoice.currency,
            due_date=invoice.due_date,
        )
        self._gmail.send_email(config.admin_email, subject, body)

    @staticmethod
    def _parse_sent_at(sent_at_str: str):
        try:
            dt = datetime.fromisoformat(sent_at_str)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except (ValueError, TypeError):
            return None
