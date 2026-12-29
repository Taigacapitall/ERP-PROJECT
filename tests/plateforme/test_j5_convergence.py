"""J5 (ADR-058) : deux postes, réponses perdues, vraie API et vrai flux : aucun doublon, aucune perte."""

from __future__ import annotations

import random
import uuid

import pytest
from fastapi import FastAPI

from tests.plateforme import api_world as aw
from tests.plateforme.api_world import ADMIN_A, World, build_app
from tests.plateforme.test_d3_api import Session, walk
from tests.plateforme.test_d7_changes_api import client_of, prepare
from tests.plateforme.test_d7_changes_api import walk as walk_feed
from vorpal.plateforme.api.modules.ventes import router as ventes_router

box = aw.box
strategy = aw.strategy
world = aw.world


@pytest.fixture
def app(world: World) -> FastAPI:
    prepare(world)
    return build_app(world, ventes_router)


@pytest.mark.parametrize("seed", [58000, 58001, 58002])
def test_lost_responses_converge_without_duplicate(app: FastAPI, seed: int) -> None:
    rng = random.Random(seed)
    posts = [Session(app, ADMIN_A), Session(app, ADMIN_A)]
    expected: set[str] = set()
    for number in range(12):
        post = rng.choice(posts)
        identifier = str(uuid.uuid4())
        body = {"id": identifier, "name": f"Client {seed}-{number}"}
        headers = {"Idempotency-Key": str(uuid.uuid4())}
        assert post.post("/customers", body, headers).status_code == 201
        # Réponse « perdue » : le poste renvoie la même opération, une à trois fois.
        for _ in range(rng.randint(0, 3)):
            replay = post.post("/customers", body, headers)
            assert replay.status_code == 201, replay.text
        expected.add(identifier)

    assert len(walk(posts[0], "/customers")) == len(expected)
    items, _ = walk_feed(client_of(app, ADMIN_A), limit=5)  # reprise page par page
    seen = [item["id"] for item in items if item["entity_type"] == "customer"]
    assert sorted(seen) == sorted(expected)
