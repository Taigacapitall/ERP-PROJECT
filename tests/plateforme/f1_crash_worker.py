"""Processus tué pendant une projection : ``python f1_crash_worker.py URL SCHEMA run|rebuild N``."""

import sys

from sqlalchemy import create_engine

from tests.plateforme.f1_helpers import FakeProjector
from vorpal.plateforme.dashboard.projector import ProjectionRunner

url, schema, action, after = sys.argv[1:]
options = {"options": f"-csearch_path={schema}"} if schema != "-" else {}
engine = create_engine(url, connect_args=options)
runner = ProjectionRunner(engine, FakeProjector(kill_after=int(after)), batch_size=3)
runner.run() if action == "run" else runner.rebuild()
