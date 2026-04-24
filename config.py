import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # Holded
    holded_api_key: str = field(default_factory=lambda: os.getenv("HOLDED_API_KEY", ""))

    # Gmail OAuth
    gmail_credentials_file: str = field(
        default_factory=lambda: os.getenv("GMAIL_CREDENTIALS_FILE", "credentials/gmail_oauth.json")
    )
    gmail_token_file: str = field(
        default_factory=lambda: os.getenv("GMAIL_TOKEN_FILE", "credentials/gmail_token.json")
    )
    gmail_sender: str = field(default_factory=lambda: os.getenv("GMAIL_SENDER", ""))

    # Admin notifications
    admin_email: str = field(default_factory=lambda: os.getenv("ADMIN_EMAIL", ""))

    # Bank details
    bank_name: str = field(default_factory=lambda: os.getenv("BANK_NAME", ""))
    bank_account_holder: str = field(default_factory=lambda: os.getenv("BANK_ACCOUNT_HOLDER", ""))
    bank_iban: str = field(default_factory=lambda: os.getenv("BANK_IBAN", ""))
    bank_swift: str = field(default_factory=lambda: os.getenv("BANK_SWIFT", ""))

    # Workflow timing
    pre_due_reminder_days: int = field(
        default_factory=lambda: int(os.getenv("PRE_DUE_REMINDER_DAYS", "5"))
    )
    follow_up_days: int = field(
        default_factory=lambda: int(os.getenv("FOLLOW_UP_DAYS", "15"))
    )

    # Scheduler
    run_time: str = field(default_factory=lambda: os.getenv("RUN_TIME", "09:00"))

    # State DB
    state_db_path: str = field(
        default_factory=lambda: os.getenv("STATE_DB_PATH", "data/reminder_state.db")
    )

    def validate(self):
        missing = []
        if not self.holded_api_key:
            missing.append("HOLDED_API_KEY")
        if not self.gmail_sender:
            missing.append("GMAIL_SENDER")
        if not self.admin_email:
            missing.append("ADMIN_EMAIL")
        if missing:
            raise ValueError(f"Missing required environment variables: {', '.join(missing)}")


config = Config()
