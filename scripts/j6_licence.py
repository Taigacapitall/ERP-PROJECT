#!/usr/bin/env python3
"""Licences du bureau (brique J6) : créer la clé de signature, voir et révoquer des postes.

  python scripts/j6_licence.py keygen --sortie CHEMIN_HORS_DEPOT
  python scripts/j6_licence.py list
  python scripts/j6_licence.py revoke --appareil bureau-...

``list`` et ``revoke`` utilisent ``--control-url`` ou ``VORPAL_CONTROL_DATABASE_URL``.
"""

from __future__ import annotations

import argparse
import base64
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from vorpal.plateforme.control.models import Appareil
from vorpal.plateforme.security.clock import utc_now
from vorpal.plateforme.security.sessions import close_poste_sessions

REPOSITORY = Path(__file__).resolve().parents[1]


def keygen(target: Path) -> int:
    target = target.expanduser().resolve()
    if target.is_relative_to(REPOSITORY):
        print("Refusé : la clé privée ne doit jamais être dans le dépôt (il est public).")
        return 1
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    try:
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print(f"Refusé : {target} existe déjà.")
        return 1
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(pem)
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    print(f"Clé privée (serveur seulement, à sauvegarder hors ligne) : {target}")
    print(f"VORPAL_LICENCE_PUBLIC_KEY={base64.b64encode(public).decode('ascii')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--control-url")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("keygen").add_argument("--sortie", type=Path, required=True)
    sub.add_parser("list")
    sub.add_parser("revoke").add_argument("--appareil", required=True)
    args = parser.parse_args(argv)
    if args.command == "keygen":
        return keygen(args.sortie)
    url = args.control_url or os.environ.get("VORPAL_CONTROL_DATABASE_URL")
    if not url:
        print("URL du plan de contrôle absente.")
        return 1
    engine = create_engine(url)
    try:
        with Session(engine) as db:
            query = select(Appareil).where(Appareil.device_id.startswith("bureau-"))
            if args.command == "revoke":
                query = query.where(Appareil.device_id == args.appareil)
            rows = db.scalars(query).all()
            if args.command == "list":
                for row in rows:
                    print(row.device_id, row.utilisateur_id, "révoqué" if row.revoque_le else "actif")
                return 0
            if not rows:
                print("Poste inconnu.")
                return 1
            for row in rows:
                row.revoque_le = row.revoque_le or utc_now()
            close_poste_sessions(
                db, args.appareil, [row.utilisateur_id for row in rows], now=utc_now()
            )
            db.commit()
            print(f"Révoqué : {args.appareil} (effet à la prochaine synchronisation ou à l'expiration).")
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
