import smtplib
from email.message import EmailMessage

from realtor.config import Settings
from realtor.notify.base import Summary


class EmailNotifier:
    def __init__(self, settings: Settings, to: str, smtp_factory=smtplib.SMTP):
        self._settings = settings
        self._to = to
        self._smtp_factory = smtp_factory

    def send(self, summary: Summary) -> None:
        s = self._settings
        msg = EmailMessage()
        msg["Subject"] = summary.title
        msg["From"] = s.smtp_from
        msg["To"] = self._to
        msg.set_content(f"{summary.message}\n\n{summary.click_url}")
        with self._smtp_factory(s.smtp_host, s.smtp_port, timeout=15) as smtp:
            smtp.starttls()
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password)
            smtp.send_message(msg)
