"""G6 : commandes du serveur et fichiers de déploiement."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from vorpal.plateforme.security.clock import utc_now
from vorpal.plateforme.security.secrets import KeyRing, generate_master_key
from vorpal.plateforme.security.totp import totp_code

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"
sys.path.insert(0, str(ROOT / "scripts"))


def test_compose_publishes_only_the_proxy() -> None:
    text = (DEPLOY / "compose.prod.yml").read_text(encoding="utf-8")
    assert text.count("\n    ports:") == 1
    assert text.index("\n  proxy:") < text.index("\n    ports:")
    assert "log_statement=none" in text and "log_min_error_statement=panic" in text


def test_images_are_pinned_and_seed_is_excluded() -> None:
    dockerfile = (DEPLOY / "Dockerfile").read_text(encoding="utf-8")
    images = re.findall(r"^FROM (\S+)", dockerfile, re.M)
    assert images and all(re.search(r":\d+\.\d+", image) for image in images)
    assert "scripts/dev_seed.py" in (ROOT / ".dockerignore").read_text(encoding="utf-8")


def test_secrets_are_created_once(tmp_path: Path) -> None:
    env = os.environ | {"VORPAL_ETC": str(tmp_path), "VORPAL_DOMAINE": "essai.example"}
    command = ["bash", str(DEPLOY / "vorpal.sh"), "secrets"]
    subprocess.run(command, env=env, check=True, capture_output=True)
    first = (tmp_path / "vorpal.env").read_text(encoding="utf-8")
    subprocess.run(command, env=env, check=True, capture_output=True)
    assert (tmp_path / "vorpal.env").read_text(encoding="utf-8") == first
    assert stat.S_IMODE((tmp_path / "vorpal.env").stat().st_mode) == 0o600
    values = dict(
        line.split("=", 1) for line in first.splitlines() if "=" in line and line[0] != "#"
    )
    KeyRing.from_environment(values)  # la clé générée par le shell est acceptée par l'application
    assert len(values["VORPAL_METRICS_TOKEN"]) >= 32
    assert values["VORPAL_SITE_ADDRESS"] == "essai.example"


def test_company_then_second_factor(capsys: pytest.CaptureFixture[str]) -> None:
    """PostgreSQL réel : créer, activer la 2FA, refuser le doublon, remplacer."""
    admin = os.environ.get("VORPAL_TEST_DATABASE_URL")
    if not admin:
        pytest.skip("VORPAL_TEST_DATABASE_URL absente")
    import uuid

    import g6_entreprise
    from sqlalchemy import select

    from vorpal.plateforme.control import migrate
    from vorpal.plateforme.control.models import Entreprise, Utilisateur
    from vorpal.plateforme.security.totp import has_active_factor
    from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy

    name = f"g6ctl_{uuid.uuid4().hex[:8]}"
    slug = f"g6{uuid.uuid4().hex[:8]}"
    url = make_url(admin).set(drivername="postgresql+psycopg")
    root = create_engine(url, isolation_level="AUTOCOMMIT")
    with root.connect() as conn:
        conn.exec_driver_sql(f'CREATE DATABASE "{name}"')
    control = create_engine(url.set(database=name))
    env = {
        "VORPAL_CONTROL_DATABASE_URL": url.set(database=name).render_as_string(hide_password=False),
        "VORPAL_ADMIN_DATABASE_URL": admin,
        "VORPAL_MASTER_KEY": generate_master_key("g6"),
    }
    out: list[str] = []

    def answer(_: str) -> str:
        secret = next(line for line in out if line.startswith("Clé à saisir")).split(": ")[1]
        return totp_code(secret, utc_now())

    def run(*args: str) -> int:
        return g6_entreprise.main(list(args), env=env, ask=answer, out=out.append)

    try:
        migrate.upgrade(control)
        assert run("creer", slug, "Essai", "--courriel", "p@essai.cd", "--admin", "P") == 0
        assert any(line.startswith("Mot de passe temporaire") for line in out)
        assert run("2fa", "p@essai.cd") == 0
        with Session(control) as db:
            user = db.scalar(select(Utilisateur).where(Utilisateur.email == "p@essai.cd"))
            assert user is not None and has_active_factor(db, user.id)
            assert db.scalar(select(Entreprise.statut)) == "active"
        assert run("2fa", "p@essai.cd") == 1  # déjà active
        out.clear()
        assert run("2fa", "p@essai.cd", "--remplacer") == 0
        assert run("2fa", "inconnu@essai.cd") == 1
    finally:
        control.dispose()
        PostgresDedicatedStrategy(admin).drop(f"vorpal_{slug}")
        with root.connect() as conn:
            conn.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')
        root.dispose()
    capsys.readouterr()


def test_image_does_not_depend_on_the_workstation_permissions() -> None:
    """Un dépôt aux droits restreints donnait « Permission denied » au démarrage."""
    dockerfile = (DEPLOY / "Dockerfile").read_text(encoding="utf-8")
    assert dockerfile.index("RUN chmod -R a+rX /app") < dockerfile.index("\nUSER vorpal")
