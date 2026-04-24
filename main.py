"""
Invoice reminder automation – entry point.

Usage
-----
  python main.py auth        # One-time Gmail OAuth setup (opens browser)
  python main.py run         # Run the workflow once right now
  python main.py schedule    # Run daily at the time set in RUN_TIME (default 09:00)
  python main.py status      # Print recent reminder history from the DB
"""

import argparse
import logging
import sys
import time

import schedule

from config import config
from gmail_client import GmailClient
from holded_client import HoldedClient
from reminder_workflow import ReminderWorkflow
from state_manager import StateManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s – %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def _build_workflow() -> ReminderWorkflow:
    config.validate()
    holded = HoldedClient(config.holded_api_key)
    gmail = GmailClient(
        credentials_file=config.gmail_credentials_file,
        token_file=config.gmail_token_file,
        sender=config.gmail_sender,
    )
    state = StateManager(config.state_db_path)
    return ReminderWorkflow(holded, gmail, state)


def cmd_auth():
    """Trigger the Gmail OAuth flow so a token is stored before the first run."""
    gmail = GmailClient(
        credentials_file=config.gmail_credentials_file,
        token_file=config.gmail_token_file,
        sender=config.gmail_sender,
    )
    gmail.authenticate()
    print("Gmail authentication successful. Token saved.")


def cmd_run():
    workflow = _build_workflow()
    workflow.run()


def cmd_schedule():
    logger.info("Scheduling daily workflow at %s", config.run_time)
    workflow = _build_workflow()

    schedule.every().day.at(config.run_time).do(workflow.run)

    # Run immediately on start so you don't have to wait until tomorrow
    logger.info("Running once immediately before entering schedule loop…")
    workflow.run()

    while True:
        schedule.run_pending()
        time.sleep(60)


def cmd_status():
    state = StateManager(config.state_db_path)
    rows = state.get_all_reminders()
    if not rows:
        print("No reminders recorded yet.")
        return

    header = f"{'Invoice':<16} {'Facility':<30} {'Type':<10} {'#':<4} {'Sent at':<22} {'Reply':<7} {'Manual'}"
    print(header)
    print("─" * len(header))
    for row in rows:
        print(
            f"{row['invoice_number']:<16} "
            f"{row['facility_name'][:28]:<30} "
            f"{row['reminder_type']:<10} "
            f"{row['reminder_index']:<4} "
            f"{row['sent_at'][:19]:<22} "
            f"{'yes' if row['reply_detected'] else 'no':<7} "
            f"{'YES' if row['manual_review'] else 'no'}"
        )


def main():
    parser = argparse.ArgumentParser(
        description="Automated invoice reminder workflow",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("auth", help="Authenticate Gmail (run once before first use)")
    subparsers.add_parser("run", help="Run the reminder workflow once")
    subparsers.add_parser("schedule", help="Run on a daily schedule")
    subparsers.add_parser("status", help="Show reminder history")

    args = parser.parse_args()

    if args.command == "auth":
        cmd_auth()
    elif args.command == "run":
        cmd_run()
    elif args.command == "schedule":
        cmd_schedule()
    elif args.command == "status":
        cmd_status()
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
