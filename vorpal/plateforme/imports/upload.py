"""Extraction du SEUL fichier d'un corps ``multipart/form-data`` déjà borné, entièrement en mémoire."""

from __future__ import annotations

from python_multipart.multipart import MultipartParser, parse_options_header

from vorpal.plateforme.imports.errors import ImportRefused

FIELD = b"file"


def _invalid() -> ImportRefused:
    return ImportRefused("invalid_upload", "Envoi invalide : un seul fichier, dans le champ « file ».")


def boundary_of(content_type: str) -> bytes:
    kind, options = parse_options_header(content_type)
    boundary = options.get(b"boundary", b"")
    if kind != b"multipart/form-data" or not 0 < len(boundary) <= 200:
        raise ImportRefused("unsupported_file_type", "Envoyez le fichier en multipart/form-data.", 415)
    return boundary


def single_file(body: bytes, boundary: bytes) -> tuple[str, bytes]:
    """Nom (pour l'extension seulement) et contenu. Toute partie de plus est un refus."""
    content = bytearray()
    header_name = bytearray()
    header_value = bytearray()
    dispositions: list[bytes] = []
    parts = 0
    ended = False

    def part_begin() -> None:
        nonlocal parts
        parts += 1
        if parts > 1:
            raise _invalid()

    def part_data(data: bytes, start: int, end: int) -> None:
        content.extend(data[start:end])

    def on_name(data: bytes, start: int, end: int) -> None:
        header_name.extend(data[start:end])

    def on_value(data: bytes, start: int, end: int) -> None:
        header_value.extend(data[start:end])

    def header_end() -> None:
        if bytes(header_name).lower() == b"content-disposition":
            dispositions.append(bytes(header_value))
        header_name.clear()
        header_value.clear()

    def end() -> None:
        nonlocal ended
        ended = True

    try:
        parser = MultipartParser(
            boundary,
            {
                "on_part_begin": part_begin,
                "on_part_data": part_data,
                "on_header_field": on_name,
                "on_header_value": on_value,
                "on_header_end": header_end,
                "on_end": end,
            },
        )
        parser.write(body)
        parser.finalize()
    except ImportRefused:
        raise
    except Exception as exc:
        raise _invalid() from exc
    if parts != 1 or not ended or len(dispositions) != 1:
        raise _invalid()
    _, options = parse_options_header(dispositions[0])
    if options.get(b"name") != FIELD or not options.get(b"filename"):
        raise _invalid()
    return options[b"filename"].decode("utf-8", "replace"), bytes(content)
