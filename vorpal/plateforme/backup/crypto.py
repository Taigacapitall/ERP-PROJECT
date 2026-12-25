"""Fichier de sauvegarde chiffré (``.vbk``), écrit et lu en flux.

``MAGIC | u32 | jeton`` puis des trames ``drapeau | u32 | texte chiffré``. Le jeton est la clé de
données (une par fichier) scellée par ``SecretBox`` (B2) avec le contexte de la sauvegarde. Chaque trame
est en AES-256-GCM, nonce = compteur + drapeau « dernière trame », en-tête authentifié : une trame
altérée, déplacée ou manquante (fichier tronqué) est refusée. La première trame est le manifeste.
"""

from __future__ import annotations

import hashlib
import json
import struct
from collections.abc import Iterable, Iterator
from typing import Any, BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from vorpal.plateforme.security.secrets import SecretBox, SecretError

MAGIC = b"VPLBK1\n"
CHUNK_SIZE = 1 << 20
_MAX_FRAME = 16 << 20


class BackupFileError(Exception):
    """Fichier illisible : mauvaise clé, mauvaise sauvegarde, altération ou troncature."""


def _nonce(index: int, last: bool) -> bytes:
    return index.to_bytes(11, "big") + bytes([last])


def _rechunk(chunks: Iterable[bytes]) -> Iterator[bytes]:
    buffer = bytearray()
    for chunk in chunks:
        buffer += chunk
        while len(buffer) >= CHUNK_SIZE:
            yield bytes(buffer[:CHUNK_SIZE])
            del buffer[:CHUNK_SIZE]
    if buffer:
        yield bytes(buffer)


def write_encrypted(
    out: BinaryIO, box: SecretBox, context: str, manifest: dict[str, Any], data: Iterable[bytes]
) -> None:
    dek = AESGCM.generate_key(bit_length=256)
    token = box.encrypt(dek, context).encode("ascii")
    header = MAGIC + struct.pack(">I", len(token)) + token
    out.write(header)
    aad = hashlib.sha256(header).digest()
    cipher = AESGCM(dek)
    index = 0

    def frame(plain: bytes, last: bool) -> None:
        nonlocal index
        sealed = cipher.encrypt(_nonce(index, last), plain, aad)
        out.write(struct.pack(">BI", last, len(sealed)) + sealed)
        index += 1

    frame(json.dumps(manifest, sort_keys=True).encode("utf-8"), False)
    for chunk in _rechunk(data):
        frame(chunk, False)
    frame(b"", True)  # fin explicite : un fichier tronqué ne la contient pas


def _exactly(source: BinaryIO, size: int) -> bytes:
    data = source.read(size)
    if len(data) != size:
        raise BackupFileError("Fichier de sauvegarde tronqué.")
    return data


def read_encrypted(
    source: BinaryIO, box: SecretBox, context: str
) -> tuple[dict[str, Any], Iterator[bytes]]:
    """Manifeste puis flux en clair. Le flux doit être consommé EN ENTIER pour être vérifié."""
    if source.read(len(MAGIC)) != MAGIC:
        raise BackupFileError("Ce fichier n'est pas une sauvegarde Vorpal.")
    raw_size = _exactly(source, 4)
    size = struct.unpack(">I", raw_size)[0]
    if size > 4096:
        raise BackupFileError("En-tête de sauvegarde invalide.")
    token = _exactly(source, size)
    aad = hashlib.sha256(MAGIC + raw_size + token).digest()
    try:
        cipher = AESGCM(box.decrypt(token.decode("ascii"), context))
    except (SecretError, UnicodeDecodeError, ValueError):
        raise BackupFileError("Clé maître ou identité de la sauvegarde incorrecte.") from None

    def frames() -> Iterator[bytes]:
        index = 0
        while True:
            last, length = struct.unpack(">BI", _exactly(source, 5))
            if last not in (0, 1) or length > _MAX_FRAME:
                raise BackupFileError("Trame de sauvegarde invalide.")
            try:
                yield cipher.decrypt(_nonce(index, bool(last)), _exactly(source, length), aad)
            except InvalidTag:
                raise BackupFileError("Sauvegarde altérée.") from None
            index += 1
            if last:
                if source.read(1):
                    raise BackupFileError("Données ajoutées après la fin de la sauvegarde.")
                return

    stream = frames()
    manifest = json.loads(next(stream))
    return manifest, stream
