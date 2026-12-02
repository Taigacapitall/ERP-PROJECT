"""API HTTP de la Plateforme (``/api/v1``, FastAPI) : une seule API pour tous les clients (ADR-012).

Brique D1 : squelette (application, erreurs RFC 9457, intergiciels, sondes de santé). Les routes
d'authentification et de droits (D2), la pagination (D3) et les routes des modules (D5, dans
``api/modules/``, importées seulement si le module est actif, R2) viennent s'y brancher.
"""
