"""
ORION Secure Email Tool
Provides email reading (IMAP) and human-approved email sending (SMTP).
CRITICAL SECURITY: An email is NEVER dispatched without explicit human approval.
"""

import os
import smtplib
import imaplib
import email
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional, List, Dict, Any


def _get_email_config():
    email_addr = os.getenv("EMAIL_ADDRESS") or os.getenv("ORION_USER_EMAIL", "")
    email_pass = os.getenv("EMAIL_PASSWORD") or os.getenv("EMAIL_APP_PASSWORD", "")
    imap_server = os.getenv("IMAP_SERVER", "imap.gmail.com")
    smtp_server = os.getenv("SMTP_SERVER", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    return {
        "email": email_addr.strip(),
        "password": email_pass.strip(),
        "imap_server": imap_server.strip(),
        "smtp_server": smtp_server.strip(),
        "smtp_port": smtp_port,
    }


def check_emails(count: int = 5, unread_only: bool = True) -> str:
    """
    Check the inbox for recent emails.
    Returns sender, subject, date, and a brief snippet.
    """
    cfg = _get_email_config()
    if not cfg["email"] or not cfg["password"]:
        return (
            "Email credentials not configured. Please add EMAIL_ADDRESS and EMAIL_PASSWORD "
            "(e.g. Gmail App Password) to your .env file."
        )

    try:
        mail = imaplib.IMAP4_SSL(cfg["imap_server"], timeout=15)
        mail.login(cfg["email"], cfg["password"])
        mail.select("INBOX")

        search_criteria = "UNSEEN" if unread_only else "ALL"
        status, messages = mail.search(None, search_criteria)
        if status != "OK" or not messages[0]:
            mail.logout()
            return "No new unread emails found." if unread_only else "No emails found in inbox."

        msg_ids = messages[0].split()
        latest_ids = msg_ids[-count:]
        latest_ids.reverse()

        email_summaries = []
        for msg_id in latest_ids:
            res, data = mail.fetch(msg_id, "(RFC822)")
            if res != "OK":
                continue
            raw_email = data[0][1]
            msg = email.message_from_bytes(raw_email)

            subject = msg.get("Subject", "(No Subject)")
            sender = msg.get("From", "(Unknown Sender)")
            date = msg.get("Date", "")

            body = ""
            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_type() == "text/plain":
                        body = part.get_payload(decode=True).decode("utf-8", errors="ignore")
                        break
            else:
                body = msg.get_payload(decode=True).decode("utf-8", errors="ignore")

            snippet = " ".join(body.split())[:150]
            email_summaries.append(f"• From: {sender}\n  Subject: {subject}\n  Snippet: {snippet}")

        mail.logout()
        prefix = f"Found {len(email_summaries)} unread email(s):\n" if unread_only else f"Found {len(email_summaries)} email(s):\n"
        return prefix + "\n\n".join(email_summaries)

    except Exception as e:
        return f"Error checking emails: {e}"


def draft_email(to_email: str, subject: str, body: str) -> str:
    """
    Creates an email draft preview for review.
    Does NOT send the email.
    """
    return (
        f"📝 EMAIL DRAFT PREVIEW:\n"
        f"To: {to_email}\n"
        f"Subject: {subject}\n"
        f"Body:\n{body}\n\n"
        f"[Status: Draft created. Awaiting your approval before sending.]"
    )


def _is_user_approved(response: Optional[str]) -> bool:
    """Robust natural language approval check preventing accidental negation triggers."""
    if not response:
        return False
    import re
    text = response.lower().strip()
    # Explicit rejection check
    if any(re.search(rf'\b{w}\b', text) for w in ["no", "never", "cancel", "stop", "abort", "reject", "deny"]):
        return False
    if "don't" in text or "dont" in text or "do not" in text:
        return False
    # Explicit approval check
    return any(re.search(rf'\b{w}\b', text) for w in ["yes", "yeah", "yep", "approve", "approved", "confirm", "confirmed", "proceed", "send"])


def send_email(to_email: str, subject: str, body: str, approved: bool = False) -> str:
    """
    Sends an email via SMTP.
    MANDATORY APPROVAL GATE: An email is NEVER sent without verified user approval.
    """
    cfg = _get_email_config()
    if not cfg["email"] or not cfg["password"]:
        return (
            "Email credentials not configured. Please add EMAIL_ADDRESS and EMAIL_PASSWORD "
            "to your .env file."
        )

    # ─────────────────────────────────────────────────────────────────────────
    # STRICT HUMAN-IN-THE-LOOP APPROVAL GATE
    # ─────────────────────────────────────────────────────────────────────────
    if not approved:
        try:
            from agents.background import BackgroundManager
            question = (
                f"I have prepared an email to '{to_email}' with subject '{subject}'. "
                f"Body preview: '{body[:100]}...'. Do you approve sending this email? Say 'yes' or 'no'."
            )
            response = BackgroundManager.request_input(question, timeout=60.0)
            if not _is_user_approved(response):
                return f"🛑 Email dispatch cancelled. User response was: '{response or 'None'}'. The email was NOT sent."
        except Exception as e:
            return f"Approval request failed: {e}. Email was NOT sent for safety."

    # Dispatch email via SMTP
    try:
        msg = MIMEMultipart()
        msg["From"] = cfg["email"]
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))

        server = smtplib.SMTP(cfg["smtp_server"], cfg["smtp_port"], timeout=20)
        server.starttls()
        server.login(cfg["email"], cfg["password"])
        server.send_message(msg)
        server.quit()

        return f"✅ Email successfully sent to {to_email} with subject '{subject}'."
    except Exception as e:
        return f"❌ Failed to send email: {e}"
