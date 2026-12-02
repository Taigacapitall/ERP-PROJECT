"""Assistants communs des tests de l'API (brique D1)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from fastapi import APIRouter
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import BaseModel, Field

from vorpal.plateforme.api.app import create_app
from vorpal.plateforme.api.errors import PROBLEM_MEDIA_TYPE, Problem
from vorpal.plateforme.api.health import ReadinessCheck
from vorpal.plateforme.settings import ApiSettings

CODE_FORMAT = re.compile(r"^[a-z][a-z0-9_]*$")
HEX32 = re.compile(r"^[0-9a-f]{32}$")


class Item(BaseModel):
    name: str
    password: str = Field(min_length=12)


def make_client(
    *routers: APIRouter,
    settings: ApiSettings | None = None,
    readiness: Sequence[ReadinessCheck] = (),
    raise_server_exceptions: bool = False,
) -> TestClient:
    app = create_app(settings or ApiSettings(), readiness=readiness, routers=list(routers))
    return TestClient(app, raise_server_exceptions=raise_server_exceptions)


def assert_problem(response: Response, status: int, code: str) -> dict[str, Any]:
    """Vérifie le format RFC 9457 complet et la cohérence avec l'en-tête X-Request-ID."""
    assert response.status_code == status, response.text
    assert response.headers["content-type"].split(";")[0] == PROBLEM_MEDIA_TYPE
    body: dict[str, Any] = response.json()
    Problem.model_validate(body)  # conforme au schéma publié dans l'OpenAPI
    assert body["status"] == status and body["code"] == code
    assert CODE_FORMAT.fullmatch(code)
    assert body["type"] == f"urn:vorpal:problem:{code}"
    assert body["request_id"] == response.headers["x-request-id"]
    assert body["instance"] == f"urn:vorpal:request:{body['request_id']}"
    assert isinstance(body["title"], str) and body["title"]
    assert isinstance(body["detail"], str) and body["detail"]
    return body
