"""
Email subject and HTML body builders for each reminder type.

All templates are defined here so you can customise wording in one place
without touching the workflow logic.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from config import config


@dataclass
class BankDetails:
    name: str
    account_holder: str
    iban: str
    swift: str

    def as_html(self) -> str:
        return (
            f"<table style='border-collapse:collapse;margin-top:12px'>"
            f"<tr><td style='padding:4px 12px 4px 0;color:#555'>Bank</td>"
            f"<td><strong>{self.name}</strong></td></tr>"
            f"<tr><td style='padding:4px 12px 4px 0;color:#555'>Account holder</td>"
            f"<td><strong>{self.account_holder}</strong></td></tr>"
            f"<tr><td style='padding:4px 12px 4px 0;color:#555'>IBAN</td>"
            f"<td><strong>{self.iban}</strong></td></tr>"
            f"<tr><td style='padding:4px 12px 4px 0;color:#555'>SWIFT/BIC</td>"
            f"<td><strong>{self.swift}</strong></td></tr>"
            f"</table>"
        )


def _bank() -> BankDetails:
    return BankDetails(
        name=config.bank_name,
        account_holder=config.bank_account_holder,
        iban=config.bank_iban,
        swift=config.bank_swift,
    )


def _fmt_date(dt: Optional[datetime]) -> str:
    return dt.strftime("%d/%m/%Y") if dt else "—"


def _fmt_amount(total: float, currency: str) -> str:
    symbol = "€" if currency.upper() == "EUR" else currency
    return f"{total:,.2f} {symbol}"


def _html_wrapper(contact_name: str, body_html: str) -> str:
    return f"""
<div style="font-family:Arial,sans-serif;max-width:640px;margin:0 auto;color:#222">
  <p>Dear {contact_name},</p>
  {body_html}
  <p style="margin-top:24px">
    If you have already arranged payment, please disregard this message.
    For any queries, do not hesitate to contact us.
  </p>
  <p>Kind regards,<br><strong>{config.bank_account_holder}</strong></p>
  <hr style="border:none;border-top:1px solid #eee;margin-top:32px">
  <p style="font-size:11px;color:#999">
    This is an automated reminder. Please do not reply to this email
    if you have payment questions — contact us directly.
  </p>
</div>
"""


# ── Pre-due reminder (5 days before due date) ─────────────────────────────────

def pre_due_subject(invoice_number: str) -> str:
    return f"Payment reminder – Invoice {invoice_number} due in {config.pre_due_reminder_days} days"


def pre_due_body(
    contact_name: str,
    invoice_number: str,
    due_date: Optional[datetime],
    total: float,
    currency: str,
) -> str:
    bank = _bank()
    body = f"""
  <p>
    This is a friendly reminder that the following invoice is due in
    <strong>{config.pre_due_reminder_days} days</strong>:
  </p>
  <table style="border-collapse:collapse;margin:16px 0">
    <tr>
      <td style="padding:4px 16px 4px 0;color:#555">Invoice</td>
      <td><strong>{invoice_number}</strong></td>
    </tr>
    <tr>
      <td style="padding:4px 16px 4px 0;color:#555">Amount due</td>
      <td><strong>{_fmt_amount(total, currency)}</strong></td>
    </tr>
    <tr>
      <td style="padding:4px 16px 4px 0;color:#555">Due date</td>
      <td><strong>{_fmt_date(due_date)}</strong></td>
    </tr>
  </table>
  <p>Please ensure payment is made before the due date using the bank details below:</p>
  {bank.as_html()}
  <p style="margin-top:12px">
    Please use <strong>Invoice {invoice_number}</strong> as the payment reference.
  </p>
"""
    return _html_wrapper(contact_name, body)


# ── Overdue reminder (first notice) ──────────────────────────────────────────

def overdue_subject(invoice_number: str) -> str:
    return f"OVERDUE – Invoice {invoice_number} requires immediate payment"


def overdue_body(
    contact_name: str,
    invoice_number: str,
    due_date: Optional[datetime],
    total: float,
    currency: str,
) -> str:
    bank = _bank()
    body = f"""
  <p>
    We would like to bring to your attention that the following invoice is
    <strong style="color:#c0392b">now overdue</strong> and requires immediate payment:
  </p>
  <table style="border-collapse:collapse;margin:16px 0">
    <tr>
      <td style="padding:4px 16px 4px 0;color:#555">Invoice</td>
      <td><strong>{invoice_number}</strong></td>
    </tr>
    <tr>
      <td style="padding:4px 16px 4px 0;color:#555">Amount due</td>
      <td><strong>{_fmt_amount(total, currency)}</strong></td>
    </tr>
    <tr>
      <td style="padding:4px 16px 4px 0;color:#555">Due date</td>
      <td><strong style="color:#c0392b">{_fmt_date(due_date)}</strong></td>
    </tr>
  </table>
  <p>
    Please arrange payment as soon as possible using the bank details below.
    The invoice is attached to this email for your reference.
  </p>
  {bank.as_html()}
  <p style="margin-top:12px">
    Please use <strong>Invoice {invoice_number}</strong> as the payment reference.
  </p>
"""
    return _html_wrapper(contact_name, body)


# ── Overdue follow-up (2nd, 3rd, … reminder) ─────────────────────────────────

def overdue_followup_subject(invoice_number: str, reminder_index: int) -> str:
    return f"OVERDUE – Invoice {invoice_number} still outstanding (reminder #{reminder_index})"


def overdue_followup_body(
    contact_name: str,
    invoice_number: str,
    due_date: Optional[datetime],
    total: float,
    currency: str,
    reminder_index: int,
) -> str:
    bank = _bank()
    body = f"""
  <p>
    Despite our previous reminder(s), we have not yet received payment for the
    following invoice (reminder <strong>#{reminder_index}</strong>):
  </p>
  <table style="border-collapse:collapse;margin:16px 0">
    <tr>
      <td style="padding:4px 16px 4px 0;color:#555">Invoice</td>
      <td><strong>{invoice_number}</strong></td>
    </tr>
    <tr>
      <td style="padding:4px 16px 4px 0;color:#555">Amount due</td>
      <td><strong>{_fmt_amount(total, currency)}</strong></td>
    </tr>
    <tr>
      <td style="padding:4px 16px 4px 0;color:#555">Originally due</td>
      <td><strong style="color:#c0392b">{_fmt_date(due_date)}</strong></td>
    </tr>
  </table>
  <p>
    Please settle this payment immediately using the bank details below.
    The invoice is attached to this email for your reference.
  </p>
  {bank.as_html()}
  <p style="margin-top:12px">
    Please use <strong>Invoice {invoice_number}</strong> as the payment reference.
  </p>
"""
    return _html_wrapper(contact_name, body)


# ── Admin: manual review notification ────────────────────────────────────────

def manual_review_subject(invoice_number: str, facility_name: str) -> str:
    return f"[ACTION REQUIRED] Reply detected – Invoice {invoice_number} / {facility_name}"


def manual_review_body(
    invoice_number: str,
    facility_name: str,
    facility_email: str,
    total: float,
    currency: str,
    due_date: Optional[datetime],
) -> str:
    return f"""
<div style="font-family:Arial,sans-serif;max-width:640px;margin:0 auto;color:#222">
  <h3 style="color:#e67e22">Manual review needed</h3>
  <p>
    A reply has been detected from <strong>{facility_name}</strong>
    ({facility_email}) regarding the following overdue invoice.
    Please check your inbox and handle it manually.
  </p>
  <table style="border-collapse:collapse;margin:16px 0">
    <tr>
      <td style="padding:4px 16px 4px 0;color:#555">Invoice</td>
      <td><strong>{invoice_number}</strong></td>
    </tr>
    <tr>
      <td style="padding:4px 16px 4px 0;color:#555">Facility</td>
      <td><strong>{facility_name}</strong></td>
    </tr>
    <tr>
      <td style="padding:4px 16px 4px 0;color:#555">Amount</td>
      <td><strong>{_fmt_amount(total, currency)}</strong></td>
    </tr>
    <tr>
      <td style="padding:4px 16px 4px 0;color:#555">Due date</td>
      <td><strong>{_fmt_date(due_date)}</strong></td>
    </tr>
  </table>
  <p>No further automated reminders will be sent for this invoice until it is
  marked as paid in Holded.</p>
</div>
"""
