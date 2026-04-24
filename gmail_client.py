"""
Gmail API client.

First-time setup
----------------
1. Go to Google Cloud Console → APIs & Services → Credentials.
2. Create an OAuth 2.0 Client ID (Desktop app).
3. Download the JSON and save it as the path in GMAIL_CREDENTIALS_FILE.
4. Run `python main.py auth` once – a browser window will open so you can
   grant access.  The token is saved to GMAIL_TOKEN_FILE for future runs.

Scopes used
-----------
- gmail.send   : send reminder/notification emails
- gmail.readonly: search the inbox for facility replies
"""

import base64
import logging
import os
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",
]


class GmailClient:
    def __init__(self, credentials_file: str, token_file: str, sender: str):
        self._credentials_file = credentials_file
        self._token_file = token_file
        self._sender = sender
        self._service = None

    # ── Auth ──────────────────────────────────────────────────────────────────

    def authenticate(self):
        """Load stored credentials or run the OAuth flow."""
        creds: Optional[Credentials] = None

        if os.path.exists(self._token_file):
            creds = Credentials.from_authorized_user_file(self._token_file, SCOPES)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not os.path.exists(self._credentials_file):
                    raise FileNotFoundError(
                        f"Gmail OAuth credentials not found at '{self._credentials_file}'. "
                        "Download them from Google Cloud Console and place them there."
                    )
                flow = InstalledAppFlow.from_client_secrets_file(
                    self._credentials_file, SCOPES
                )
                creds = flow.run_local_server(port=0)

            os.makedirs(os.path.dirname(self._token_file) or ".", exist_ok=True)
            with open(self._token_file, "w") as fh:
                fh.write(creds.to_json())

        self._service = build("gmail", "v1", credentials=creds)
        logger.info("Gmail authenticated as %s", self._sender)

    def _ensure_authenticated(self):
        if self._service is None:
            self.authenticate()

    # ── Send ──────────────────────────────────────────────────────────────────

    def send_email(self, to: str, subject: str, body_html: str) -> bool:
        """Send a plain HTML email from the configured sender. Returns True on success."""
        self._ensure_authenticated()

        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = self._sender
        msg["To"] = to
        msg.attach(MIMEText(body_html, "html"))

        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        try:
            self._service.users().messages().send(
                userId="me", body={"raw": raw}
            ).execute()
            logger.info("Email sent to %s — %s", to, subject)
            return True
        except HttpError as exc:
            logger.error("Failed to send email to %s: %s", to, exc)
            return False

    # ── Reply detection ───────────────────────────────────────────────────────

    def has_reply_from(self, from_email: str, since: datetime) -> bool:
        """
        Return True if any email has arrived FROM from_email since the given
        datetime.  Used to detect whether a facility has responded after a
        reminder was sent.
        """
        self._ensure_authenticated()

        # Gmail search: after: accepts Unix timestamps or YYYY/MM/DD
        after_str = since.strftime("%Y/%m/%d")
        query = f"from:{from_email} after:{after_str}"

        try:
            result = self._service.users().messages().list(
                userId="me", q=query, maxResults=1
            ).execute()
            messages = result.get("messages", [])
            found = len(messages) > 0
            if found:
                logger.info("Reply detected from %s since %s", from_email, after_str)
            return found
        except HttpError as exc:
            logger.error("Gmail search error for %s: %s", from_email, exc)
            # Err on the side of caution: assume no reply so we don't skip a follow-up
            return False
