"""Alertes automatiques (G5) : courriel (SMTP) et/ou webhook.

Une alerte part quand l'ensemble des contrôles en échec CHANGE, un rappel toutes les 6 heures tant
que la panne dure, et un message de rétablissement. L'état n'est mémorisé qu'après un envoi réussi :
un envoi raté est retenté au passage suivant.
"""

from __future__ import annotations

import json
import smtplib
import socket
import ssl
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from email.message import EmailMessage
from pathlib import Path

import httpx

REMINDER_SECONDS = 6 * 3600
TIMEOUT = 15

Sender = Callable[[str, str], None]  # (sujet, texte)


@dataclass(frozen=True)
class AlertSettings:
    webhook_url: str = field(default="", repr=False)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = field(default="", repr=False)
    sender: str = ""
    recipients: tuple[str, ...] = ()

    @classmethod
    def from_environ(cls, env: Mapping[str, str]) -> AlertSettings:
        def get(name: str) -> str:
            return env.get(f"VORPAL_ALERT_{name}", "").strip()

        port = get("SMTP_PORT") or "587"
        if not port.isdigit():
            raise ValueError("VORPAL_ALERT_SMTP_PORT doit être un nombre.")
        settings = cls(
            webhook_url=get("WEBHOOK_URL"),
            smtp_host=get("SMTP_HOST"),
            smtp_port=int(port),
            smtp_user=get("SMTP_USER"),
            smtp_password=get("SMTP_PASSWORD"),
            sender=get("FROM") or get("SMTP_USER"),
            recipients=tuple(a.strip() for a in get("TO").split(",") if a.strip()),
        )
        if settings.webhook_url and not settings.webhook_url.startswith("https://"):
            raise ValueError("VORPAL_ALERT_WEBHOOK_URL doit commencer par https://.")
        if settings.smtp_host and not (settings.sender and settings.recipients):
            raise ValueError("Courriel : VORPAL_ALERT_FROM et VORPAL_ALERT_TO sont requis.")
        return settings

    def senders(self) -> list[Sender]:
        found: list[Sender] = []
        if self.smtp_host:
            found.append(self._mail)
        if self.webhook_url:
            found.append(self._webhook)
        return found

    def _mail(self, subject: str, text: str) -> None:
        message = EmailMessage()
        message["Subject"], message["From"] = subject, self.sender
        message["To"] = ", ".join(self.recipients)
        message.set_content(text)
        context = ssl.create_default_context()
        if self.smtp_port == 465:
            server: smtplib.SMTP = smtplib.SMTP_SSL(
                self.smtp_host, self.smtp_port, timeout=TIMEOUT, context=context
            )
        else:
            server = smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=TIMEOUT)
        with server:
            if self.smtp_port != 465:
                server.starttls(context=context)  # jamais de mot de passe en clair
            if self.smtp_user:
                server.login(self.smtp_user, self.smtp_password)
            server.send_message(message)

    def _webhook(self, subject: str, text: str) -> None:
        body = f"{subject}\n{text}"
        # « text » : Slack, Mattermost ; « content » : Discord.
        httpx.post(self.webhook_url, json={"text": body, "content": body}, timeout=TIMEOUT).raise_for_status()


def deliver(senders: list[Sender], subject: str, text: str) -> bool:
    """Vrai si au moins un canal a accepté le message. Les erreurs ne divulguent aucun secret."""
    delivered = False
    for send in senders:
        try:
            send(subject, text)
            delivered = True
        except Exception as exc:
            print(f"envoi d'alerte impossible ({type(exc).__name__})")
    return delivered


class Alerter:
    def __init__(
        self, senders: list[Sender], state_file: Path, *, clock: Callable[[], float] = time.time
    ) -> None:
        self._senders = senders
        self._path = state_file
        self._clock = clock
        self._state: tuple[list[str], float] = self._load()

    def _load(self) -> tuple[list[str], float]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return [str(n) for n in data["failing"]], float(data["sent_at"])
        except (OSError, ValueError, KeyError, TypeError):
            return [], 0.0

    def handle(self, report: Mapping[str, str]) -> bool:
        """Envoie ce qu'il faut pour ce rapport. Faux seulement si un envoi nécessaire a échoué."""
        failing = sorted(name for name, result in report.items() if result != "ok")
        previous, sent_at = self._state
        now = self._clock()
        if failing == previous and (not failing or now - sent_at < REMINDER_SECONDS):
            return True
        host = socket.gethostname()
        if failing:
            subject = f"[Vorpal] ALERTE sur {host}"
            text = "\n".join(f"- {name} : {report[name]}" for name in failing)
        else:
            subject = f"[Vorpal] Rétabli sur {host}"
            text = "Tous les contrôles sont de nouveau au vert."
        if not deliver(self._senders, subject, text):
            return False
        self._state = (failing, now)  # gardé en mémoire même si le disque est plein
        try:
            self._path.write_text(json.dumps({"failing": failing, "sent_at": now}), encoding="utf-8")
        except OSError:
            print("état des alertes non enregistré (disque ?)")
        return True
