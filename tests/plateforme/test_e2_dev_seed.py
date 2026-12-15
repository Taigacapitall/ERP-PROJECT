"""Données de développement (E2) : parcours réels de connexion, idempotence, refus hors base de développement."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

# Fixtures partagées (importées pour pytest).
from tests.plateforme.api_world import BASE_URL, box, csrf_headers, login, strategy  # noqa: F401
from tests.plateforme.conftest import FakeClock
from tests.plateforme.test_runtime import RecordingStrategy, make_runtime
from vorpal.plateforme.api.composition import create_secured_app
from vorpal.plateforme.api.deps import ApiServices
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control.models import (
    Appartenance,
    Entreprise,
    TentativeConnexion,
    Utilisateur,
)
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.secrets import SecretBox
from vorpal.plateforme.security.totp import TotpService, totp_code
from vorpal.plateforme.settings import ApiSettings

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "dev_seed.py"


@pytest.fixture(scope="module")
def dev_seed() -> ModuleType:
    spec = importlib.util.spec_from_file_location("dev_seed", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["dev_seed"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def seeded(
    dev_seed: ModuleType,
    migrated: Engine,
    strategy: RecordingStrategy,  # noqa: F811
    box: SecretBox,  # noqa: F811
    hasher: PasswordService,
) -> Iterator[tuple[Engine, FastAPI, dict]]:
    report = dev_seed.seed(migrated, strategy, box, hasher)
    runtime = make_runtime(migrated, strategy, box, FakeClock())
    services = ApiServices.create(
        control_engine=migrated, runtime=runtime, hasher=hasher, entries=load_catalog(),
        totp=TotpService(box),
    )  # fmt: skip
    app = create_secured_app(services, ApiSettings())
    yield migrated, app, report.credentials
    runtime.close()


def client(app: FastAPI) -> TestClient:
    return TestClient(app, base_url=BASE_URL, raise_server_exceptions=False)


def sign_in(app: FastAPI, credentials: dict, key: str, **extra: object) -> object:
    info = credentials["users"][key]
    return login(client(app), info["email"], info["password"], **extra)


def test_every_user_is_created_with_the_expected_state(seeded: tuple[Engine, FastAPI, dict], dev_seed: ModuleType) -> None:
    control, _app, credentials = seeded
    with Session(control) as db:
        assert db.scalar(select(func.count(Entreprise.id))) == len(dev_seed.COMPANIES)
        assert db.scalar(select(func.count(Utilisateur.id))) == len(dev_seed.USERS)
        disabled = db.scalar(select(Utilisateur.actif).where(Utilisateur.email == credentials["users"]["desactive"]["email"]))
        assert disabled is False


def test_ordinary_login_reaches_a_company(seeded: tuple[Engine, FastAPI, dict]) -> None:
    _control, app, credentials = seeded
    response = sign_in(app, credentials, "admin")
    assert response.status_code == 200  # type: ignore[attr-defined]
    body = response.json()  # type: ignore[attr-defined]
    assert body["entreprise"]["slug"] == "acme"
    assert not body["must_change_password"]
    assert not body["must_enroll_2fa"]


def test_each_special_case_behaves_as_documented(seeded: tuple[Engine, FastAPI, dict]) -> None:
    _control, app, credentials = seeded
    multi = sign_in(app, credentials, "multi").json()  # type: ignore[attr-defined]
    assert multi["entreprise"] is None  # le client doit choisir
    nobody = sign_in(app, credentials, "sans-entreprise").json()  # type: ignore[attr-defined]
    assert nobody["entreprise"] is None
    temp = sign_in(app, credentials, "temporaire").json()  # type: ignore[attr-defined]
    assert temp["must_change_password"] is True
    owner = sign_in(app, credentials, "proprietaire-acme").json()  # type: ignore[attr-defined]
    assert owner["must_enroll_2fa"] is True
    refused = sign_in(app, credentials, "desactive")
    assert refused.status_code == 401  # type: ignore[attr-defined]
    assert refused.json()["code"] == "invalid_credentials"  # type: ignore[attr-defined]


def test_totp_users_need_their_code(seeded: tuple[Engine, FastAPI, dict]) -> None:
    _control, app, credentials = seeded
    first = sign_in(app, credentials, "totp-valide")
    assert first.json()["code"] == "totp_required"  # type: ignore[attr-defined]
    secret = credentials["users"]["totp-valide"]["totp_secret"]
    code = totp_code(secret, datetime.now(UTC))
    assert sign_in(app, credentials, "totp-valide", totp_code=code).status_code == 200  # type: ignore[attr-defined]
    wrong = sign_in(app, credentials, "totp-invalide", totp_code="000000")
    assert wrong.json()["code"] == "totp_invalid"  # type: ignore[attr-defined]


def test_running_twice_is_idempotent_and_restores_the_original_state(
    seeded: tuple[Engine, FastAPI, dict],
    dev_seed: ModuleType,
    strategy: RecordingStrategy,  # noqa: F811
    box: SecretBox,  # noqa: F811
    hasher: PasswordService,
) -> None:
    control, app, credentials = seeded
    # 1. un changement de mot de passe, puis un blocage (par compte ET par adresse), comme après un parcours de test
    c = client(app)
    info = credentials["users"]["temporaire"]
    csrf = login(c, info["email"], info["password"]).json()["csrf_token"]
    changed = c.post(
        "/api/v1/auth/password",
        json={"current_password": info["password"], "new_password": "Un-Autre-Mot-2026!"},
        headers=csrf_headers(csrf),
    )
    assert changed.status_code == 204
    for _ in range(5):
        login(client(app), credentials["users"]["blocage"]["email"], "mauvais-mot-de-passe-1")
    blocked = sign_in(app, credentials, "blocage")
    assert blocked.json()["code"] == "too_many_attempts"  # type: ignore[attr-defined]
    # 2. relancer le script
    again = dev_seed.seed(control, strategy, box, hasher).credentials
    with Session(control) as db:
        assert db.scalar(select(func.count(Utilisateur.id))) == len(dev_seed.USERS)
        assert db.scalar(select(func.count(Appartenance.id))) == sum(len(u.memberships) for u in dev_seed.USERS)
        assert db.scalar(select(func.count(TentativeConnexion.id))) == 0
    assert sign_in(app, again, "blocage").status_code == 200  # type: ignore[attr-defined]
    temp = sign_in(app, again, "temporaire")
    assert temp.json()["must_change_password"] is True  # type: ignore[attr-defined]
    secret = again["users"]["totp-valide"]["totp_secret"]
    assert secret != credentials["users"]["totp-valide"]["totp_secret"]  # facteur réenrôlé : secret neuf
    code = totp_code(secret, datetime.now(UTC))
    assert sign_in(app, again, "totp-valide", totp_code=code).status_code == 200  # type: ignore[attr-defined]


def test_refuses_a_database_without_the_development_marker(dev_seed: ModuleType, migrated: Engine) -> None:
    assert dev_seed.read_marker(migrated) is None
    with pytest.raises(dev_seed.SeedError, match="marqueur"):
        dev_seed.assert_development_database(migrated)


@pytest.mark.parametrize("name", ["vorpal_prod", "vorpal", "dev_vorpal", "vorpal_dev2", "production"])
def test_marker_is_never_placed_on_a_database_that_is_not_named_for_development(
    dev_seed: ModuleType, name: str
) -> None:
    engine = create_engine(f"postgresql+psycopg://u:p@127.0.0.1:1/{name}")  # jamais connecté : refus avant
    with pytest.raises(dev_seed.SeedError, match="_dev ou _e2e"):
        dev_seed.init_marker(engine)


def test_the_marker_is_refused_on_sqlite(dev_seed: ModuleType, tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'x_dev.db'}")
    with pytest.raises(dev_seed.SeedError):
        dev_seed.init_marker(engine)


def test_development_credentials_exist_only_in_the_script() -> None:
    root = Path(__file__).resolve().parents[2] / "vorpal"
    offenders = [p for p in root.rglob("*.py") if "Vorpal-Dev-2026" in p.read_text(encoding="utf-8")]
    assert offenders == []
