"""Emplacements de stockage des sauvegardes (``BackupStore``).

``DirectoryStore`` sert au stockage principal et à la copie hors serveur (dossier MONTÉ : sshfs, rclone,
NFS). Un stockage objet natif pourra implémenter la même interface.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from abc import ABC, abstractmethod
from pathlib import Path


def file_sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


class BackupStore(ABC):
    @abstractmethod
    def put(self, key: str, source: Path) -> None:
        """Copie ``source`` sous ``key`` ; visible seulement une fois complet."""

    @abstractmethod
    def fetch(self, key: str, destination: Path) -> None:
        """Copie ``key`` vers ``destination`` (``FileNotFoundError`` si absent)."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Supprime ``key`` ; sans effet s'il n'existe pas."""

    @abstractmethod
    def sha256(self, key: str) -> str:
        """Empreinte relue depuis le stockage."""


class DirectoryStore(BackupStore):
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def path(self, key: str) -> Path:
        target = (self.root / key).resolve()
        if not target.is_relative_to(self.root) or target == self.root:
            raise ValueError("Clé de sauvegarde hors du dossier de stockage.")
        return target

    def prepare(self, key: str) -> Path:
        """Crée le dossier parent (0700) et renvoie le chemin final."""
        target = self.path(key)
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        return target

    def put(self, key: str, source: Path) -> None:
        target = self.prepare(key)
        partial = target.with_name(target.name + ".partial")
        try:
            with source.open("rb") as src, partial.open("wb") as dst:
                partial.chmod(0o600)
                shutil.copyfileobj(src, dst, 1 << 20)
                dst.flush()
                os.fsync(dst.fileno())
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)

    def fetch(self, key: str, destination: Path) -> None:
        shutil.copyfile(self.path(key), destination)

    def delete(self, key: str) -> None:
        self.path(key).unlink(missing_ok=True)

    def sha256(self, key: str) -> str:
        return file_sha256(self.path(key))
