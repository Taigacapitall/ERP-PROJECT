"""Brique H1 : ``POST /api/v1/imports/inspect`` (PostgreSQL : gardes, plafond de réception, contrat)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from fastapi.testclient import TestClient

from tests.plateforme import api_world as aw
from tests.plateforme import h1_files as h
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import (
    ADMIN_A,
    NOBODY_A,
    World,
    build_app,
    csrf_headers,
    login_ok,
    new_client,
)
from tests.plateforme.test_runtime import set_company
from vorpal.plateforme.api.routes import imports

box = aw.box
strategy = aw.strategy
world = aw.world

URL = "/api/v1/imports/inspect"
MAX = 10 * 1024 * 1024


def client_of(world: World, email: str = ADMIN_A) -> tuple[TestClient, dict[str, str]]:
    client = new_client(build_app(world, imports.router))
    return client, csrf_headers(login_ok(client, email))


def send(client: TestClient, headers: dict[str, str], data: bytes, name: str = "a.csv") -> Any:
    return client.post(URL, files={"file": (name, data)}, headers=headers)


def test_inspection_returns_a_preview_of_twenty_rows(world: World) -> None:
    client, headers = client_of(world)
    response = send(client, headers, b"a;b\n" + b"1;2\n" * 30)
    assert response.status_code == 200, response.text
    sheet = response.json()["sheets"][0]
    assert sheet["row_count"] == 30 and len(sheet["preview_rows"]) == 20
    macro = h.rezip(h.xlsx(["a"]), add={"xl/vbaProject.bin": b"x"})
    body = send(client, headers, macro, "a.xlsm").json()
    assert [w["code"] for w in body["warnings"]] == ["macros_ignored"]


def test_guards(world: World) -> None:
    anonymous = new_client(build_app(world, imports.router))
    assert_problem(send(anonymous, {}, b"a\n"), 401, "session_required")
    client, _ = client_of(world)
    assert_problem(send(client, {}, b"a\n"), 403, "csrf_failed")
    nobody, their_headers = client_of(world, NOBODY_A)
    assert_problem(send(nobody, their_headers, b"a\n"), 403, "permission_denied")


def test_read_only_subscription_refuses_the_upload(world: World) -> None:
    from tests.plateforme.api_world import ADMIN_B
    from vorpal.plateforme.api import deps

    client, headers = client_of(world, ADMIN_B)
    gate = world.services.subscription_gate

    def read_only(db: Any, entreprise_id: str, method: str) -> None:
        assert method == "POST"
        raise deps.ApiError(403, "subscription_read_only", "Lecture seule.")

    original = gate.enforce
    gate.enforce = read_only  # type: ignore[method-assign]
    try:
        assert_problem(send(client, headers, b"a\n"), 403, "subscription_read_only")
    finally:
        gate.enforce = original  # type: ignore[method-assign]


def test_suspended_company(world: World) -> None:
    client, headers = client_of(world)
    set_company(world.control, world.company_a, statut="suspendue")
    world.runtime.invalidate(world.company_a)
    assert_problem(send(client, headers, b"a\n"), 403, "company_suspended")


def test_ten_megabytes_and_one_byte(world: World) -> None:
    client, headers = client_of(world)
    exact = (b"a\n" + (b"x" * 999 + b"\n") * 10_485)
    exact += b"\n" * (MAX - len(exact))
    assert send(client, headers, exact).status_code == 200
    assert_problem(send(client, headers, exact + b"\n"), 413, "file_too_large")


def test_the_limit_does_not_trust_content_length(world: World) -> None:
    client, headers = client_of(world)
    sent: list[int] = []

    def endless() -> Iterator[bytes]:
        for _ in range(12):
            sent.append(1)
            yield b"x" * (1024 * 1024)

    response = client.post(
        URL, content=endless(), headers={**headers, "Content-Type": "multipart/form-data; boundary=b"}
    )
    assert_problem(response, 413, "file_too_large")


def test_refusals_have_stable_codes(world: World) -> None:
    client, headers = client_of(world)
    assert_problem(send(client, headers, b"x", "a.exe"), 415, "unsupported_file_type")
    assert_problem(client.post(URL, json={}, headers=headers), 415, "unsupported_file_type")
    assert_problem(client.post(URL, files={"autre": ("a.csv", b"a")}, headers=headers), 422, "invalid_upload")
    two = [("file", ("a.csv", b"a")), ("file", ("b.csv", b"b"))]
    assert_problem(client.post(URL, files=two, headers=headers), 422, "invalid_upload")
    truncated = client.post(
        URL,
        content=b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n\r\na;b',
        headers={**headers, "Content-Type": "multipart/form-data; boundary=b"},
    )
    assert_problem(truncated, 422, "invalid_upload")
    response = send(client, headers, b"PK\x03\x04coupe", "secret-client.xlsx")
    assert_problem(response, 422, "file_unreadable")
    assert "secret-client" not in response.text
