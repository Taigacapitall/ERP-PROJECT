"""Concurrence optimiste HTTP (D3) : ETag fort derive de la version, If-Match, codes 412 / 428.

L'ETag est `"v<version>"`. Il est lie a la ressource par l'URL (If-Match s'applique a la ressource ciblee).
Le controle a proprement parler n'est PAS fait ici : il est atomique en base
(`UPDATE ... WHERE version = :v`), l'en-tete ne fait qu'y transporter la version attendue.
"""

from __future__ import annotations

import re

from vorpal.plateforme.api.errors import ApiError

_STRONG_TAG = re.compile(r'^"v([1-9][0-9]{0,9})"$')


def etag_for(version: int) -> str:
    if version < 1:
        raise ValueError("Une version commence a 1.")
    return f'"v{version}"'


def parse_if_match(header: str | None, *, required: bool) -> int | None:
    """Version attendue d'apres `If-Match`.

    - absent : 428 si `required`, sinon `None` (ecriture non gardee) ;
    - `*` : la ressource doit exister, aucune version precise (`None`) ;
    - etiquette faible (`W/"..."`) ou liste : refusees (comparaison forte exigee, RFC 9110 §13.1.1).
    """
    if header is None or not header.strip():
        if required:
            raise ApiError(
                428, "precondition_required", "L'en-tete If-Match est obligatoire pour modifier cette ressource."
            )
        return None
    value = header.strip()
    if value == "*":
        return None
    match = _STRONG_TAG.fullmatch(value)
    if match is None:
        raise ApiError(400, "invalid_if_match", "If-Match doit contenir une seule etiquette forte (ETag) valide.")
    return int(match.group(1))
