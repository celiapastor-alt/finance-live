import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import requests

logger = logging.getLogger(__name__)

HOLDED_BASE_URL = "https://api.holded.com/api"

# Holded invoice status values returned by the API
HOLDED_STATUS_PENDING = "pending"
HOLDED_STATUS_PAID = "paid"
HOLDED_STATUS_DRAFT = "draft"
HOLDED_STATUS_LATE = "late"  # overdue


@dataclass
class Invoice:
    id: str
    doc_number: str
    status: str
    contact_name: str
    contact_email: str
    total: float
    currency: str
    due_date: Optional[datetime]
    issue_date: Optional[datetime]

    @property
    def is_pending(self) -> bool:
        return self.status == HOLDED_STATUS_PENDING

    @property
    def is_overdue(self) -> bool:
        return self.status == HOLDED_STATUS_LATE

    @property
    def days_until_due(self) -> Optional[int]:
        if self.due_date is None:
            return None
        now = datetime.now(timezone.utc)
        due = self.due_date
        if due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        return (due - now).days


def _parse_timestamp(ts) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc)
    except (ValueError, TypeError):
        return None


def _parse_invoice(raw: dict) -> Invoice:
    return Invoice(
        id=str(raw.get("id", "")),
        doc_number=str(raw.get("docNumber", raw.get("number", ""))),
        status=str(raw.get("status", "")),
        contact_name=str(raw.get("contactName", raw.get("contact", {}).get("name", ""))),
        contact_email=str(raw.get("contactEmail", raw.get("contact", {}).get("email", ""))),
        total=float(raw.get("total", 0)),
        currency=str(raw.get("currency", "EUR")),
        due_date=_parse_timestamp(raw.get("dueDate")),
        issue_date=_parse_timestamp(raw.get("date")),
    )


class HoldedClient:
    def __init__(self, api_key: str):
        self._session = requests.Session()
        self._session.headers.update({"key": api_key})

    def get_invoices(self, status: Optional[str] = None) -> list[Invoice]:
        """Return all invoices, optionally filtered by status string."""
        url = f"{HOLDED_BASE_URL}/invoicing/v1/documents/invoice"
        params = {}
        if status:
            params["status"] = status

        try:
            resp = self._session.get(url, params=params, timeout=30)
            resp.raise_for_status()
        except requests.HTTPError as exc:
            logger.error("Holded API error fetching invoices: %s – %s", exc, exc.response.text)
            raise

        data = resp.json()
        # Holded may return a list directly or wrap it
        if isinstance(data, list):
            raw_list = data
        else:
            raw_list = data.get("data", data.get("items", []))

        return [_parse_invoice(r) for r in raw_list]

    def get_pending_and_overdue_invoices(self) -> list[Invoice]:
        """Convenience: return all pending + overdue invoices in one call."""
        all_invoices = self.get_invoices()
        return [inv for inv in all_invoices if inv.is_pending or inv.is_overdue]

    def send_invoice(self, invoice_id: str, to_email: str, subject: str, body: str) -> bool:
        """
        Ask Holded to send the invoice PDF to the given email with a custom subject/body.
        Returns True on success.
        """
        url = f"{HOLDED_BASE_URL}/invoicing/v1/documents/invoice/{invoice_id}/send"
        payload = {
            "emails": [to_email],
            "subject": subject,
            "text": body,
        }

        try:
            resp = self._session.post(url, json=payload, timeout=30)
            resp.raise_for_status()
            logger.info("Holded sent invoice %s to %s", invoice_id, to_email)
            return True
        except requests.HTTPError as exc:
            logger.error(
                "Holded API error sending invoice %s: %s – %s",
                invoice_id, exc, exc.response.text,
            )
            return False
