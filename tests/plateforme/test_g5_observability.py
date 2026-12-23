"""Brique G5 : journaux JSON sans donnée sensible, métriques protégées, état du service."""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from scripts import g5_status
from tests.plateforme import api_world as aw
from vorpal.core.errors import VorpalError
from vorpal.plateforme.api.app import create_app
from vorpal.plateforme.control import migrate
from vorpal.plateforme.observability import alerts
from vorpal.plateforme.observability.logging import clean, configure_logging
from vorpal.plateforme.settings import ApiSettings

TOKEN = "jeton-de-test-metriques-0123456789"

# Fixtures de api_world (rattachées par nom).
box = aw.box
strategy = aw.strategy
world = aw.world


@pytest.fixture
def journal() -> Iterator[io.StringIO]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    access, disabled = logging.getLogger("uvicorn.access"), logging.getLogger("uvicorn.access").disabled
    stream = io.StringIO()
    configure_logging({"VORPAL_MASTER_KEY": "cle-maitre-tres-secrete"}, stream=stream)
    yield stream
    root.handlers[:] = handlers
    root.setLevel(level)
    access.disabled = disabled


def lines(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def make_client(settings: ApiSettings | None = None) -> TestClient:
    router = APIRouter()

    @router.get("/choses/{chose_id}")
    def chose(chose_id: str) -> dict[str, str]:
        return {"id": chose_id}

    @router.get("/panne")
    def panne() -> None:
        raise RuntimeError("client Dupont, solde 12500")

    app = create_app(settings or ApiSettings(), routers=[router])
    return TestClient(app, raise_server_exceptions=False)


def test_access_line_uses_route_template_and_request_id(journal: io.StringIO) -> None:
    response = make_client().get("/api/v1/choses/abc-secret?courriel=a@b.ht")
    entry = next(e for e in lines(journal) if e["logger"] == "vorpal.access")
    assert entry["route"] == "/api/v1/choses/{chose_id}"
    assert entry["request_id"] == response.headers["X-Request-ID"]
    assert entry["status"] == 200
    ours = [e for e in lines(journal) if str(e["logger"]).startswith("vorpal")]
    assert "abc-secret" not in json.dumps(ours) and "a@b.ht" not in json.dumps(ours)


def test_exception_message_never_logged(journal: io.StringIO) -> None:
    assert make_client().get("/api/v1/panne").status_code == 500
    text = journal.getvalue()
    assert "Dupont" not in text and "12500" not in text
    error = next(e for e in lines(journal) if "exception" in e)
    assert error["exception"] == "builtins.RuntimeError"
    assert error["stack"]


@pytest.mark.parametrize(
    "raw",
    [
        "postgresql://u:motdepasse@h/db",
        "password=motdepasse",
        "Authorization: Bearer motdepasse",
        "erreur [parameters: ('motdepasse',)]",
        "GET /x?q=motdepasse",
    ],
)
def test_clean_masks_secrets(raw: str) -> None:
    assert "motdepasse" not in clean(raw)


def test_registered_secret_and_bad_format(journal: io.StringIO) -> None:
    log = logging.getLogger("vorpal.test")
    log.warning("clé %s", "cle-maitre-tres-secrete")
    log.warning("%d", "pas-un-nombre")
    assert "cle-maitre-tres-secrete" not in journal.getvalue()
    assert lines(journal)[-1]["message"] == "message de journal illisible"


def test_metrics_disabled_without_token() -> None:
    assert make_client().get("/metrics").status_code == 404


def test_metrics_requires_the_right_token() -> None:
    client = make_client(ApiSettings(metrics_token=TOKEN))
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer faux"}).status_code == 401
    assert client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200


def test_metric_labels_stay_bounded() -> None:
    client = make_client(ApiSettings(metrics_token=TOKEN))
    for i in range(20):
        client.get(f"/api/v1/inconnue-{i}")
        client.request(f"VERBE{i}", "/api/v1/choses/x")
    client.get("/api/v1/choses/identifiant-unique")
    body = client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).text
    assert "inconnue-" not in body and "identifiant-unique" not in body and "VERBE" not in body
    assert 'route="unmatched"' in body
    assert 'route="/api/v1/choses/{chose_id}"' in body
    assert "vorpal_disk_free_bytes" in body


def test_broken_source_does_not_break_metrics(tmp_path: Path) -> None:
    client = make_client(ApiSettings(metrics_token=TOKEN, disk_path=str(tmp_path / "absent")))
    body = client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).text
    assert 'vorpal_scrape_errors{source="disk"} 1.0' in body


def test_short_token_refused() -> None:
    with pytest.raises(VorpalError):
        ApiSettings(metrics_token="court")


def test_status_healthy_then_missing_database(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'controle.db'}"
    engine = create_engine(url)
    migrate.upgrade(engine)
    engine.dispose()
    report = g5_status.collect(url, None, str(tmp_path))
    assert report["base_de_controle"] == "ok"
    assert report["file"] == "ok" and report["taches_mortes"] == "ok"
    broken = g5_status.collect(f"sqlite:///{tmp_path / 'vide.db'}", None, str(tmp_path))
    assert broken["base_de_controle"] != "ok"


def test_status_without_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VORPAL_CONTROL_DATABASE_URL", raising=False)
    assert g5_status.main([]) == 2


def test_authenticated_access_line_carries_internal_ids(world: aw.World, journal: io.StringIO) -> None:
    client = aw.new_client(aw.build_app(world))
    aw.login_ok(client, aw.ADMIN_A)
    assert client.get("/api/v1/whoami").status_code == 200
    entry = next(e for e in lines(journal) if e["logger"] == "vorpal.access" and e["route"] == "/api/v1/whoami")
    assert entry["entreprise_id"] == world.company_a
    assert entry["utilisateur_id"]
    assert aw.ADMIN_A not in journal.getvalue()


def test_alert_on_change_reminder_and_recovery(tmp_path: Path) -> None:
    sent: list[str] = []
    now = [1000.0]
    alerter = alerts.Alerter([lambda s, t: sent.append(s)], tmp_path / "etat.json", clock=lambda: now[0])
    alerter.handle({"file": "ok"})
    assert sent == []
    alerter.handle({"file": "attente de 1000 s"})
    alerter.handle({"file": "attente de 1060 s"})  # même panne : silence
    assert len(sent) == 1 and "ALERTE" in sent[0]
    now[0] += alerts.REMINDER_SECONDS
    alerter.handle({"file": "attente"})
    assert len(sent) == 2
    again = alerts.Alerter([lambda s, t: sent.append(s)], tmp_path / "etat.json", clock=lambda: now[0])
    again.handle({"file": "attente"})  # l'état survit au redémarrage
    assert len(sent) == 2
    again.handle({"file": "ok"})
    assert "Rétabli" in sent[-1]


def test_failed_delivery_is_retried_without_leaking(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    calls: list[str] = []

    def broken(subject: str, text: str) -> None:
        calls.append(subject)
        raise OSError("https://hooks.example/secret-du-webhook")

    alerter = alerts.Alerter([broken], tmp_path / "etat.json")
    assert alerter.handle({"file": "panne"}) is False
    assert alerter.handle({"file": "panne"}) is False
    assert len(calls) == 2
    assert "secret-du-webhook" not in capsys.readouterr().out


def test_mail_uses_tls_before_login(monkeypatch: pytest.MonkeyPatch) -> None:
    steps: list[str] = []

    class FakeSMTP:
        def __init__(self, *args: object, **kwargs: object) -> None: ...
        def __enter__(self) -> FakeSMTP:
            return self

        def __exit__(self, *args: object) -> None: ...
        def starttls(self, **kwargs: object) -> None:
            steps.append("tls")

        def login(self, user: str, password: str) -> None:
            steps.append("login")

        def send_message(self, message: object) -> None:
            steps.append("send")

    monkeypatch.setattr(alerts.smtplib, "SMTP", FakeSMTP)
    settings = alerts.AlertSettings.from_environ(
        {
            "VORPAL_ALERT_SMTP_HOST": "smtp.example",
            "VORPAL_ALERT_SMTP_USER": "a@example.org",
            "VORPAL_ALERT_SMTP_PASSWORD": "x",
            "VORPAL_ALERT_TO": "b@example.org",
        }
    )
    assert alerts.deliver(settings.senders(), "s", "t")
    assert steps == ["tls", "login", "send"]


def test_alert_configuration_is_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError):
        alerts.AlertSettings.from_environ({"VORPAL_ALERT_WEBHOOK_URL": "http://clair.example"})
    for name in ("VORPAL_ALERT_WEBHOOK_URL", "VORPAL_ALERT_SMTP_HOST"):
        monkeypatch.delenv(name, raising=False)
    assert g5_status.main(["--alert"]) == 2
