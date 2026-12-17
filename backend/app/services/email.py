"""Outgoing email for CC-16 SOS escalation, using only the Python standard library.

EMAIL_BACKEND=file (default) writes each message as an .eml file in EMAIL_OUTBOX_DIR, so the
demo needs no mail account. EMAIL_BACKEND=smtp sends through SMTP_HOST/SMTP_PORT, optionally
with STARTTLS and a login. Nothing here decides who is emailed; the emergency service does.
"""
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path
from uuid import uuid4

DEFAULT_OUTBOX = Path(__file__).resolve().parents[2] / 'outbox'


def build(sender, to, subject, body):
    message = EmailMessage()
    message['From'], message['To'], message['Subject'] = sender, to, subject
    message.set_content(body)
    return message


class FileOutbox:
    def __init__(self, folder=None, sender=None):
        self.folder = Path(folder or os.environ.get('EMAIL_OUTBOX_DIR') or DEFAULT_OUTBOX)
        self.sender = sender or os.environ.get('SMTP_FROM', 'carecircle@example.test')

    def send(self, to, subject, body):
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f'{uuid4().hex}.eml'
        path.write_bytes(bytes(build(self.sender, to, subject, body)))
        return path


class SmtpSender:
    def __init__(self):
        self.host = os.environ.get('SMTP_HOST', 'localhost')
        self.port = int(os.environ.get('SMTP_PORT', '1025'))
        self.username = os.environ.get('SMTP_USERNAME', '')
        self.password = os.environ.get('SMTP_PASSWORD', '')
        self.starttls = os.environ.get('SMTP_STARTTLS', 'false').lower() == 'true'
        self.sender = os.environ.get('SMTP_FROM', 'carecircle@example.test')

    def send(self, to, subject, body):
        with smtplib.SMTP(self.host, self.port, timeout=20) as server:
            if self.starttls:
                server.starttls()
            if self.username:
                server.login(self.username, self.password)
            server.send_message(build(self.sender, to, subject, body))


def configured_sender():
    backend = os.environ.get('EMAIL_BACKEND', 'file').lower()
    if backend == 'smtp':
        return SmtpSender()
    if backend == 'file':
        return FileOutbox()
    raise RuntimeError('EMAIL_BACKEND must be file or smtp')
