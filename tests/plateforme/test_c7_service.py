"""Brique C7 : service d'abonnement sur la vraie base de contrôle (SQLite ; PostgreSQL si fournie).

Deux entreprises réelles (acme, beta), un utilisateur membre des deux, de vraies sessions : suspendre
acme ne doit toucher ni la session, ni le statut, ni l'accès de beta (R5, R6).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme.conftest import GOOD_PASSWORD, FakeClock
from vorpal.core.errors import NotFoundError, ValidationError
from vorpal.plateforme.control.models import (
    Abonnement,
    Appartenance,
    Entreprise,
    JournalLicence,
    Role,
)
from vorpal.plateforme.control.models import Session as SessionRow
from vorpal.plateforme.control.users import create_user
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.sessions import SessionService, hash_token
from vorpal.plateforme.tenancy import subscription_apply as svc_module
from vorpal.plateforme.tenancy.subscription import SubscriptionState
from vorpal.plateforme.tenancy.subscription_apply import ensure_subscription
from vorpal.plateforme.tenancy.subscription_service import SubscriptionService

STATUTS = ("essai", "actif", "grace", "suspendu", "resilie")
TODAY = date(2026, 11, 29)  # le jour de FakeClock (2026-11-29 12:00 UTC)


@dataclass
class Two:
    engine: Engine
    clock: FakeClock
    sessions: SessionService
    a: str  # acme
    b: str  # beta
    user_a: str
    user_b: str
    multi: str  # membre des deux
    tokens: dict[str, str]  # « a », « b », « multi_a », « multi_b » -> jeton de session


@pytest.fixture
def two(migrated: Engine, clock: FakeClock, hasher: PasswordService) -> Two:
    sessions = SessionService(clock=clock)
    tokens: dict[str, str] = {}
    with Session(migrated) as db:
        ids: dict[str, str] = {}
        for slug in ("acme", "beta"):
            company = Entreprise(slug=slug, nom=slug, statut="active")
            db.add(company)
            db.flush()
            role = Role(entreprise_id=company.id, code="admin", nom="Admin", permissions=[])
            db.add(role)
            db.flush()
            ids[slug] = company.id
            ids[f"role_{slug}"] = role.id

        def member(email: str, slug: str) -> str:
            user = create_user(db, email=email, nom=email, password=GOOD_PASSWORD, hasher=hasher)
            db.add(
                Appartenance(
                    utilisateur_id=user.id, entreprise_id=ids[slug], role_id=ids[f"role_{slug}"]
                )
            )
            db.flush()
            return user.id

        user_a = member("a@exemple.cd", "acme")
        user_b = member("b@exemple.cd", "beta")
        multi = member("m@exemple.cd", "acme")
        db.add(
            Appartenance(
                utilisateur_id=multi, entreprise_id=ids["beta"], role_id=ids["role_beta"]
            )
        )
        db.flush()
        tokens["a"] = sessions.issue(db, user_id=user_a, entreprise_id=ids["acme"]).token
        tokens["b"] = sessions.issue(db, user_id=user_b, entreprise_id=ids["beta"]).token
        tokens["multi_a"] = sessions.issue(db, user_id=multi, entreprise_id=ids["acme"]).token
        tokens["multi_b"] = sessions.issue(db, user_id=multi, entreprise_id=ids["beta"]).token
        db.commit()
    return Two(migrated, clock, sessions, ids["acme"], ids["beta"], user_a, user_b, multi, tokens)


def service(two: Two, **kwargs: Any) -> SubscriptionService:
    return SubscriptionService(two.engine, clock=two.clock, **kwargs)


def journal(engine: Engine, entreprise_id: str) -> list[JournalLicence]:
    with Session(engine) as db:
        rows = db.scalars(
            select(JournalLicence)
            .where(JournalLicence.entreprise_id == entreprise_id)
            .order_by(JournalLicence.id)
        ).all()
        db.expunge_all()
        return list(rows)


def company_status(engine: Engine, entreprise_id: str) -> str:
    with Session(engine) as db:
        return db.scalar(select(Entreprise.statut).where(Entreprise.id == entreprise_id)) or ""


def stored(engine: Engine, entreprise_id: str) -> Abonnement | None:
    with Session(engine) as db:
        row = db.scalar(select(Abonnement).where(Abonnement.entreprise_id == entreprise_id))
        if row is not None:
            db.expunge(row)
        return row


def alive(two: Two, key: str) -> bool:
    with Session(two.engine) as db:
        return two.sessions.validate(db, two.tokens[key]) is not None


def revoked(two: Two, key: str) -> bool:
    """Session révoquée EN BASE (indépendant de l'inactivité : l'horloge de test avance de plusieurs jours)."""
    with Session(two.engine) as db:
        row = db.get(SessionRow, hash_token(two.tokens[key]))
        return row is not None and row.revoque_le is not None


def put(two: Two, entreprise_id: str, statut: str, due: date | None = None, grace: int = 7) -> None:
    with Session(two.engine) as db:
        db.add(
            Abonnement(
                entreprise_id=entreprise_id, statut=statut, echeance_le=due, delai_grace_jours=grace
            )
        )
        db.commit()


# -- 1. première écriture et lecture -------------------------------------------------------------------------
def test_a_company_without_a_row_reads_as_none_and_is_not_created_by_reading(two: Two) -> None:
    s = service(two)
    assert s.read(two.a) is None
    assert stored(two.engine, two.a) is None
    assert journal(two.engine, two.a) == []


def test_first_update_creates_the_row_and_journals_it(two: Two) -> None:
    result = service(two).update(
        two.a, operateur="josh", motif="Ouverture du suivi", statut="essai", echeance=TODAY + timedelta(days=30)
    )
    assert result.changed and result.avant is None
    row = stored(two.engine, two.a)
    assert row is not None and (row.statut, row.echeance_le) == ("essai", TODAY + timedelta(days=30))
    created = journal(two.engine, two.a)
    assert [j.evenement for j in created] == ["subscription_created"]  # un seul événement : les valeurs initiales
    assert created[0].details["statut"] == "essai" and created[0].details["motif"] == "Ouverture du suivi"
    assert created[0].details["operateur"] == "josh"
    assert stored(two.engine, two.b) is None


def test_find_company_id_by_slug(two: Two) -> None:
    s = service(two)
    assert s.find_company_id("acme") == two.a
    with pytest.raises(NotFoundError):
        s.find_company_id("inconnue")


# -- 2. transitions manuelles : toutes les paires ---------------------------------------------------------------
@pytest.mark.parametrize(("start", "target"), list(itertools.permutations(STATUTS, 2)))
def test_every_manual_transition_is_allowed_journaled_and_applied(
    two: Two, start: str, target: str
) -> None:
    put(two, two.a, start)  # sans échéance : le statut effectif est le statut posé
    result = service(two).update(two.a, operateur="josh", motif=f"{start} vers {target}", statut=target)
    assert result.changed
    row = stored(two.engine, two.a)
    assert row is not None and row.statut == target
    event = [j for j in journal(two.engine, two.a) if j.evenement == "status_changed"][-1]
    assert event.details["avant"] == start and event.details["apres"] == target
    assert event.details["motif"] == f"{start} vers {target}"
    assert event.details["source"] == "operateur" and event.details["operateur"] == "josh"
    assert event.acteur_id is None
    expected = "suspendue" if target in ("suspendu", "resilie") else "active"
    assert company_status(two.engine, two.a) == expected
    assert company_status(two.engine, two.b) == "active"


def test_identical_transition_changes_nothing_and_journals_nothing(two: Two) -> None:
    put(two, two.a, "actif", TODAY + timedelta(days=40))
    before = stored(two.engine, two.a)
    result = service(two).update(
        two.a, operateur="josh", motif="répété", statut="actif", echeance=TODAY + timedelta(days=40)
    )
    assert not result.changed and result.evenements == ()
    assert journal(two.engine, two.a) == []
    after = stored(two.engine, two.a)
    assert before is not None and after is not None and before.modifie_le == after.modifie_le


def test_due_date_and_grace_changes_are_journaled_with_before_and_after(two: Two) -> None:
    put(two, two.a, "actif", TODAY + timedelta(days=5), grace=7)
    s = service(two)
    s.update(two.a, operateur="josh", motif="renouvellement", echeance=TODAY + timedelta(days=35))
    s.update(two.a, operateur="josh", motif="client en retard", delai_grace_jours=14)
    s.update(two.a, operateur="josh", motif="plus d'échéance", echeance=None)
    rows = journal(two.engine, two.a)
    due = [j for j in rows if j.evenement == "due_date_changed"]
    grace = [j for j in rows if j.evenement == "grace_changed"]
    assert [d.details["apres"] for d in due] == [str(TODAY + timedelta(days=35)), None]
    assert due[0].details["avant"] == str(TODAY + timedelta(days=5))
    assert (grace[0].details["avant"], grace[0].details["apres"]) == (7, 14)
    row = stored(two.engine, two.a)
    assert row is not None and row.echeance_le is None and row.delai_grace_jours == 14


# -- 3. validations --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("motif", ["", "   ", "x" * 501])
def test_a_reason_is_required_and_bounded(two: Two, motif: str) -> None:
    with pytest.raises(ValidationError) as info:
        service(two).update(two.a, operateur="josh", motif=motif, statut="actif")
    assert info.value.code == "reason_required"
    assert stored(two.engine, two.a) is None


@pytest.mark.parametrize("operateur", ["", "  ", "a" * 65, "jo;sh", "jo\nsh"])
def test_the_operator_name_is_required_and_plain(two: Two, operateur: str) -> None:
    with pytest.raises(ValidationError) as info:
        service(two).update(two.a, operateur=operateur, motif="m", statut="actif")
    assert info.value.code == "operator_required"


def test_invalid_values_are_refused(two: Two) -> None:
    s = service(two)
    with pytest.raises(ValidationError) as info:
        s.update(two.a, operateur="josh", motif="m", statut="gratuit")
    assert info.value.code == "invalid_status"
    for bad in (-1, 366):
        with pytest.raises(ValidationError) as info:
            s.update(two.a, operateur="josh", motif="m", delai_grace_jours=bad)
        assert info.value.code == "invalid_grace_days"
    with pytest.raises(NotFoundError):
        s.update("00000000-0000-0000-0000-000000000000", operateur="josh", motif="m", statut="actif")
    assert stored(two.engine, two.a) is None


# -- 4. suspension : sessions de l'entreprise seulement (R5, R6) ----------------------------------------------------
def test_suspension_revokes_the_company_sessions_and_only_those(two: Two) -> None:
    put(two, two.a, "actif")
    put(two, two.b, "actif")
    assert all(alive(two, k) for k in ("a", "b", "multi_a", "multi_b"))
    result = service(two).update(two.a, operateur="josh", motif="impayé", statut="suspendu")
    assert result.sessions_revoquees == 2
    assert (company_status(two.engine, two.a), company_status(two.engine, two.b)) == ("suspendue", "active")
    assert not alive(two, "a") and not alive(two, "multi_a")  # rejouer le jeton : refusé
    assert alive(two, "b") and alive(two, "multi_b")  # beta intacte, y compris pour l'utilisateur des deux
    assert stored(two.engine, two.b) is not None and journal(two.engine, two.b) == []


def test_suspension_works_without_a_previous_row_through_an_explicit_status(two: Two) -> None:
    service(two).update(two.a, operateur="josh", motif="coupure", statut="suspendu")
    assert company_status(two.engine, two.a) == "suspendue" and not alive(two, "a")


def test_reactivation_restores_the_company_but_not_the_old_sessions(two: Two) -> None:
    s = service(two)
    s.update(two.a, operateur="josh", motif="impayé", statut="suspendu")
    s.update(two.a, operateur="josh", motif="paiement reçu", statut="actif")
    assert company_status(two.engine, two.a) == "active"
    assert not alive(two, "a")  # une nouvelle connexion est nécessaire
    with Session(two.engine) as db:
        fresh = two.sessions.issue(db, user_id=two.user_a, entreprise_id=two.a)
        db.commit()
        assert two.sessions.validate(db, fresh.token) is not None


def test_grace_revokes_nothing_and_keeps_the_company_active(two: Two) -> None:
    put(two, two.a, "actif")
    result = service(two).update(two.a, operateur="josh", motif="retard", statut="grace")
    assert result.sessions_revoquees == 0
    assert company_status(two.engine, two.a) == "active" and alive(two, "a")


def test_an_operator_status_that_is_cut_by_its_own_due_date_suspends_the_company(two: Two) -> None:
    """« actif » avec une échéance très dépassée est, en fait, suspendu : l'entreprise n'est pas laissée ouverte."""
    result = service(two).update(
        two.a, operateur="josh", motif="saisie", statut="actif", echeance=TODAY - timedelta(days=60)
    )
    assert result.effectif.statut == "suspendu"
    assert company_status(two.engine, two.a) == "suspendue" and not alive(two, "a")


# -- 5. entreprises archivée ou en attente : jamais modifiées ---------------------------------------------------------
@pytest.mark.parametrize("protected", ["archivee", "en_attente_validation"])
def test_archived_and_pending_companies_are_never_modified(two: Two, protected: str) -> None:
    with Session(two.engine) as db:
        company = db.get(Entreprise, two.a)
        assert company is not None
        company.statut = protected
        db.commit()
    result = service(two).update(two.a, operateur="josh", motif="essai", statut="suspendu")
    assert result.entreprise_avant == result.entreprise_apres == protected
    assert company_status(two.engine, two.a) == protected
    assert result.sessions_revoquees == 0 and alive(two, "a")
    reactivated = service(two).update(two.a, operateur="josh", motif="retour", statut="actif")
    assert company_status(two.engine, two.a) == protected and reactivated.sessions_revoquees == 0


# -- 6. atomicité et rappels après validation -------------------------------------------------------------------------
def test_a_failed_application_writes_nothing(two: Two, monkeypatch: pytest.MonkeyPatch) -> None:
    put(two, two.a, "actif")

    def boom(*_a: object, **_k: object) -> int:
        raise RuntimeError("panne simulée")

    monkeypatch.setattr(svc_module, "revoke_company_sessions", boom)
    with pytest.raises(RuntimeError):
        service(two).update(two.a, operateur="josh", motif="impayé", statut="suspendu")
    row = stored(two.engine, two.a)
    assert row is not None and row.statut == "actif"
    assert journal(two.engine, two.a) == []
    assert company_status(two.engine, two.a) == "active" and alive(two, "a")


def test_hooks_run_after_commit_only_when_something_changed(two: Two) -> None:
    changed: list[str] = []
    company_changed: list[str] = []
    s = service(two, on_change=[changed.append], on_company_status_change=[company_changed.append])
    s.update(two.a, operateur="josh", motif="m", statut="actif")
    assert (changed, company_changed) == ([two.a], [])
    s.update(two.a, operateur="josh", motif="m", statut="actif")  # sans effet
    assert changed == [two.a]
    s.update(two.a, operateur="josh", motif="coupure", statut="suspendu")
    assert (changed, company_changed) == ([two.a, two.a], [two.a])


def test_a_failing_hook_never_undoes_the_change(two: Two) -> None:
    def broken(_id: str) -> None:
        raise RuntimeError("cache indisponible")

    s = service(two, on_change=[broken], on_company_status_change=[broken])
    s.update(two.a, operateur="josh", motif="coupure", statut="suspendu")
    assert company_status(two.engine, two.a) == "suspendue"


# -- 7. journal ----------------------------------------------------------------------------------------------------------
def test_journal_details_hold_only_known_plain_keys(two: Two) -> None:
    s = service(two)
    s.update(two.a, operateur="josh", motif="impayé", statut="suspendu", echeance=TODAY, delai_grace_jours=3)
    allowed = {
        "avant", "apres", "motif", "source", "operateur", "entreprise_avant", "entreprise_apres",
        "sessions_revoquees", "statut", "echeance_le", "delai_grace_jours",
    }
    for row in journal(two.engine, two.a):
        assert set(row.details) <= allowed, row.details
        blob = str(row.details).lower()
        assert "password" not in blob and "mot_de_passe" not in blob and "token" not in blob


def test_the_company_status_change_is_its_own_journal_event(two: Two) -> None:
    service(two).update(two.a, operateur="josh", motif="impayé", statut="suspendu")
    event = [j for j in journal(two.engine, two.a) if j.evenement == "company_status_changed"]
    assert len(event) == 1
    assert (event[0].details["avant"], event[0].details["apres"]) == ("active", "suspendue")
    assert event[0].details["sessions_revoquees"] == 2


# -- 8. balayage (matérialisation des transitions automatiques) ---------------------------------------------------------
def test_sweep_materializes_grace_then_suspension_and_is_idempotent(two: Two) -> None:
    put(two, two.a, "actif", TODAY - timedelta(days=1))  # hier : grâce (7 jours)
    put(two, two.b, "actif", TODAY + timedelta(days=20))
    s = service(two)
    first = s.sweep()
    assert [c.entreprise_id for c in first.changes] == [two.a] and not first.errors
    row = stored(two.engine, two.a)
    assert row is not None and row.statut == "grace"
    auto = [j for j in journal(two.engine, two.a) if j.evenement == "auto_transition"]
    assert auto[0].details["source"] == "automatique" and auto[0].details["operateur"] == "systeme"
    assert (auto[0].details["avant"], auto[0].details["apres"]) == ("actif", "grace")
    assert company_status(two.engine, two.a) == "active" and alive(two, "a")
    assert s.sweep().changes == ()  # rien de plus le même jour

    two.clock.advance(days=8)  # la grâce est finie
    second = s.sweep()
    assert [c.entreprise_id for c in second.changes] == [two.a]
    row = stored(two.engine, two.a)
    assert row is not None and row.statut == "suspendu"
    assert company_status(two.engine, two.a) == "suspendue"
    assert revoked(two, "a") and revoked(two, "multi_a")
    assert not revoked(two, "b") and not revoked(two, "multi_b")  # beta : échéance lointaine, jamais touchée
    assert s.sweep().changes == ()


def test_sweep_repairs_a_company_left_active_by_a_suspended_subscription(two: Two) -> None:
    put(two, two.a, "suspendu")  # posé hors du service : l'entreprise est restée « active »
    report = service(two).sweep()
    assert [c.entreprise_id for c in report.changes] == [two.a]
    assert company_status(two.engine, two.a) == "suspendue" and not alive(two, "a")


def test_sweep_skips_companies_without_a_row_and_protected_companies(two: Two) -> None:
    with Session(two.engine) as db:
        company = db.get(Entreprise, two.b)
        assert company is not None
        company.statut = "archivee"
        db.commit()
    put(two, two.b, "actif", TODAY - timedelta(days=100))
    report = service(two).sweep()  # acme n'a pas de ligne ; beta est archivée
    assert report.changes == () and company_status(two.engine, two.b) == "archivee"
    assert alive(two, "b")


# -- 9. provisionnement ----------------------------------------------------------------------------------------------------
def test_ensure_subscription_creates_a_trial_once(two: Two) -> None:
    with Session(two.engine) as db:
        assert ensure_subscription(db, two.a, now=two.clock()) is True
        assert ensure_subscription(db, two.a, now=two.clock()) is False  # reprise : aucun doublon
        db.commit()
        count = db.scalar(select(func.count()).select_from(Abonnement).where(Abonnement.entreprise_id == two.a))
    assert count == 1
    row = stored(two.engine, two.a)
    assert row is not None and (row.statut, row.echeance_le) == ("essai", None)
    first = journal(two.engine, two.a)
    assert [j.evenement for j in first] == ["subscription_created"]
    assert first[0].details["source"] == "provisionnement"


def test_state_is_a_plain_value(two: Two) -> None:
    assert service(two).update(
        two.a, operateur="josh", motif="m", statut="actif", delai_grace_jours=3
    ).apres == SubscriptionState("actif", None, 3)


def test_session_rows_of_other_companies_are_untouched_at_the_row_level(two: Two) -> None:
    service(two).update(two.a, operateur="josh", motif="coupure", statut="suspendu")
    with Session(two.engine) as db:
        revoked = db.scalars(select(SessionRow.entreprise_id).where(SessionRow.revoque_le.is_not(None))).all()
        live = db.scalars(select(SessionRow.entreprise_id).where(SessionRow.revoque_le.is_(None))).all()
    assert set(revoked) == {two.a} and set(live) == {two.b}
