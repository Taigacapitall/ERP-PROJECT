import pytest

from vorpal.plateforme.imports.executor import execute, status
from vorpal.plateforme.imports.validation import Line, fingerprint


class Journal(dict):
    def put(self, key, state, code=None):
        self[key] = state


class Writer:
    def __init__(self):
        self.records, self.writes, self.crash = {}, 0, False

    def current(self, record_id):
        return self.records.get(record_id)

    def matches(self, record, data):
        return record["values"] == data

    def create(self, record_id, data):
        self.records[record_id] = {"id": record_id, "values": dict(data)}
        self.writes += 1
        if self.crash:
            self.crash = False
            raise RuntimeError("arrêt brutal")

    def update(self, record_id, data, version):
        self.create(record_id, data)


def line(number=2, action="create", key="F1", **extra):
    return Line(number=number, action=action, key=key, data={"name": "A"}, **extra)


def test_rejouer_ne_cree_aucun_doublon():
    writer, journal = Writer(), Journal()
    for _ in range(2):
        counts = execute("lot", [line(), line(3, key="")], writer, journal, lambda: None)
    assert (writer.writes, counts["done"], status(counts)) == (2, 2, "succeeded")


def test_reprise_apres_arret_entre_ecriture_et_trace():
    writer, journal = Writer(), Journal()
    writer.crash = True
    with pytest.raises(RuntimeError):
        execute("lot", [line()], writer, journal, lambda: None)
    assert execute("lot", [line()], writer, journal, lambda: None)["done"] == 1
    assert writer.writes == 1


def test_modification_depuis_l_apercu_sans_ecrasement():
    writer = Writer()
    old = {"id": "F1", "values": {"name": "avant"}}
    writer.records["F1"] = {"id": "F1", "values": {"name": "modifié ailleurs"}}
    target = line(action="update", existing_id="F1", existing_fingerprint=fingerprint(old))
    counts = execute("lot", [target], writer, Journal(), lambda: None)
    assert (counts["conflict"], writer.writes, status(counts)) == (1, 0, "failed")


def test_droit_retire_arrete_sans_ecrire():
    def refuse():
        raise PermissionError

    writer = Writer()
    with pytest.raises(PermissionError):
        execute("lot", [line()], writer, Journal(), refuse)
    assert writer.writes == 0
