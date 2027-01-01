"""Modèle de la base de contrôle (brique B1, cahier §5.1).

Une seule base de contrôle (entreprises, utilisateurs, appartenances, rôles, sessions, appareils,
abonnements, tâches, sauvegardes, journaux) ; les tables des modules métier vivent dans la base de
chaque entreprise. Toutes les contraintes et tous les index portent un nom explicite, repris à
l'identique par la migration Alembic ``0001``.

``site_id`` est une colonne réservée (multi-sites, reporté) : toujours NULL en V1.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ENTREPRISE_STATUTS = ("en_attente_validation", "active", "suspendue", "archivee")
# C2 : progression du provisionnement (dernière étape terminée) ; « echec » = reprise à faire.
PROVISIONNEMENT_ETATS = (
    "non_provisionnee", "reserve", "role_cree", "base_creee", "schema_applique", "termine", "echec",
)
ABONNEMENT_STATUTS = ("essai", "actif", "grace", "suspendu", "resilie")
TACHE_STATUTS = ("en_attente", "en_cours", "terminee", "echouee")
SAUVEGARDE_STATUTS = ("en_cours", "terminee", "echouee", "verifiee")

# BIGINT en PostgreSQL ; INTEGER en SQLite (seul type qui s'auto-incrémente comme clé primaire).
BigId = BigInteger().with_variant(Integer(), "sqlite")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _uuid() -> str:
    return str(uuid.uuid4())


class ControlBase(DeclarativeBase):
    """Base déclarative propre à la base de contrôle (distincte de celle des modules)."""


def _created() -> Mapped[datetime]:
    return mapped_column("cree_le", DateTime(timezone=True), server_default=func.now(), nullable=False)


class Entreprise(ControlBase):
    __tablename__ = "entreprises"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_entreprises_slug"),
        UniqueConstraint("nom_base", name="uq_entreprises_nom_base"),
        CheckConstraint(_in("statut", ENTREPRISE_STATUTS), name="ck_entreprises_statut_valide"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    slug: Mapped[str] = mapped_column(String(63), nullable=False)
    nom: Mapped[str] = mapped_column(String(200), nullable=False)
    statut: Mapped[str] = mapped_column(
        String(30), nullable=False, default="en_attente_validation",
        server_default="en_attente_validation",
    )
    # Base PostgreSQL de l'entreprise : renseignée seulement après validation (cahier §5.1).
    nom_base: Mapped[str | None] = mapped_column(String(63), nullable=True)
    # Réglage d'entreprise (B4, migration 0002) : autorise les sessions d'appareil de confiance.
    appareils_confiance_autorises: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    # C2 (migration 0004) : provisionnement idempotent. Les identifiants de la base de l'entreprise
    # sont chiffrés (B2, contexte « entreprise:<id>:base »), jamais en clair.
    etat_provisionnement: Mapped[str] = mapped_column(
        String(20), nullable=False, default="non_provisionnee", server_default="non_provisionnee"
    )
    derniere_erreur: Mapped[str | None] = mapped_column(Text, nullable=True)
    identifiants_chiffres: Mapped[str | None] = mapped_column(Text, nullable=True)
    modules_actifs: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    provisionnement_verrou_le: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # D6 (migration 0005) : profil de l'entreprise (éditable par plateforme.company) et version
    # pour la concurrence optimiste (ETag / If-Match). NIF et RCCM : formats A_VALIDER.
    nif: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rccm: Mapped[str | None] = mapped_column(String(64), nullable=True)
    adresse: Mapped[str | None] = mapped_column(String(500), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    # C4 (migration 0007) : l'API répond 503 à l'entreprise pendant la mise à jour de sa base.
    maintenance: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    cree_le: Mapped[datetime] = _created()
    modifie_le: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # C5 (migration 0009) : interrupteur global de l'accès de support, appliqué par le serveur.
    support_autorise: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )


class Utilisateur(ControlBase):
    __tablename__ = "utilisateurs"
    __table_args__ = (
        UniqueConstraint("email", name="uq_utilisateurs_email"),
        CheckConstraint("email = lower(email)", name="ck_utilisateurs_email_minuscules"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    nom: Mapped[str] = mapped_column(String(200), nullable=False)
    # Empreinte Argon2id (brique B3) ; jamais de mot de passe en clair.
    mot_de_passe_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mot_de_passe_temporaire: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    actif: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    cree_le: Mapped[datetime] = _created()
    modifie_le: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # C5 (migration 0009) : opérateur Vorpal, posé par ``scripts/c5_support.py`` seulement.
    operateur_vorpal: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


class Role(ControlBase):
    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("entreprise_id", "code", name="uq_roles_entreprise_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # NULL = rôle par défaut de la Plateforme.
    entreprise_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("entreprises.id", name="fk_roles_entreprise_id", ondelete="CASCADE"),
        nullable=True,
    )
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    nom: Mapped[str] = mapped_column(String(100), nullable=False)
    permissions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # B5 (migration 0003) : ce rôle impose la double authentification (TOTP).
    exige_2fa: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


class Appartenance(ControlBase):
    __tablename__ = "appartenances"
    __table_args__ = (
        UniqueConstraint("utilisateur_id", "entreprise_id", name="uq_appartenances_utilisateur_entreprise"),
        Index("ix_appartenances_entreprise_id", "entreprise_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    utilisateur_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("utilisateurs.id", name="fk_appartenances_utilisateur_id", ondelete="CASCADE"),
        nullable=False,
    )
    entreprise_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("entreprises.id", name="fk_appartenances_entreprise_id", ondelete="CASCADE"),
        nullable=False,
    )
    role_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("roles.id", name="fk_appartenances_role_id"), nullable=False
    )
    actif: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    site_id: Mapped[str | None] = mapped_column(String(36), nullable=True)  # réservé
    cree_le: Mapped[datetime] = _created()
    # D6 (migration 0005) : version de l'appartenance (If-Match) et dernière modification.
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    modifie_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Appareil(ControlBase):
    __tablename__ = "appareils"
    __table_args__ = (UniqueConstraint("utilisateur_id", "device_id", name="uq_appareils_utilisateur_device"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    utilisateur_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("utilisateurs.id", name="fk_appareils_utilisateur_id", ondelete="CASCADE"),
        nullable=False,
    )
    device_id: Mapped[str] = mapped_column(String(64), nullable=False)
    libelle: Mapped[str | None] = mapped_column(String(100), nullable=True)
    de_confiance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    site_id: Mapped[str | None] = mapped_column(String(36), nullable=True)  # réservé
    cree_le: Mapped[datetime] = _created()
    dernier_vu_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoque_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Session(ControlBase):
    __tablename__ = "sessions"
    __table_args__ = (Index("ix_sessions_utilisateur_id", "utilisateur_id"),)

    # Empreinte SHA-256 (hex) de l'identifiant de session ; l'identifiant lui-même n'est jamais stocké.
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    utilisateur_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("utilisateurs.id", name="fk_sessions_utilisateur_id", ondelete="CASCADE"),
        nullable=False,
    )
    entreprise_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("entreprises.id", name="fk_sessions_entreprise_id", ondelete="CASCADE"),
        nullable=True,
    )
    appareil_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("appareils.id", name="fk_sessions_appareil_id", ondelete="SET NULL"),
        nullable=True,
    )
    cree_le: Mapped[datetime] = _created()
    derniere_activite_le: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expire_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # J6 : poste de bureau d'où la session a été ouverte (``bureau-…``), sinon NULL.
    poste_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    revoque_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    adresse_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)


class TentativeConnexion(ControlBase):
    __tablename__ = "tentatives_connexion"
    __table_args__ = (
        Index("ix_tentatives_connexion_identifiant_cree_le", "identifiant", "cree_le"),
        Index("ix_tentatives_connexion_adresse_ip_cree_le", "adresse_ip", "cree_le"),
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    identifiant: Mapped[str] = mapped_column(String(254), nullable=False)
    adresse_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    reussie: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cree_le: Mapped[datetime] = _created()


class OctroiSupport(ControlBase):
    __tablename__ = "octrois_support"
    __table_args__ = (CheckConstraint("fin_le > debut_le", name="ck_octrois_support_periode_valide"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    entreprise_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("entreprises.id", name="fk_octrois_support_entreprise_id", ondelete="CASCADE"),
        nullable=False,
    )
    accorde_par: Mapped[str] = mapped_column(
        String(36), ForeignKey("utilisateurs.id", name="fk_octrois_support_accorde_par"), nullable=False
    )
    beneficiaire_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("utilisateurs.id", name="fk_octrois_support_beneficiaire_id"), nullable=False
    )
    motif: Mapped[str | None] = mapped_column(Text, nullable=True)
    debut_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fin_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoque_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # C5 (migration 0009) : l'écriture est un octroi distinct ; lecture seule par défaut.
    ecriture: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


# G2 : prédicat de l'index d'unicité des tâches actives (repris à l'identique par la migration 0006).
_TACHE_ACTIVE = "cle_dedoublonnage IS NOT NULL AND statut IN ('en_attente', 'en_cours')"


class Tache(ControlBase):
    __tablename__ = "taches"
    __table_args__ = (
        CheckConstraint(_in("statut", TACHE_STATUTS), name="ck_taches_statut_valide"),
        Index("ix_taches_statut_planifiee_le", "statut", "planifiee_le"),
        # G2 : une seule tâche ACTIVE par clé de dédoublonnage (index partiel, PostgreSQL et SQLite).
        Index(
            "uq_taches_cle_dedoublonnage_active",
            "cle_dedoublonnage",
            unique=True,
            postgresql_where=text(_TACHE_ACTIVE),
            sqlite_where=text(_TACHE_ACTIVE),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    type: Mapped[str] = mapped_column(String(100), nullable=False)
    entreprise_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("entreprises.id", name="fk_taches_entreprise_id", ondelete="CASCADE"),
        nullable=True,
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    statut: Mapped[str] = mapped_column(
        String(20), nullable=False, default="en_attente", server_default="en_attente"
    )
    tentatives: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    erreur: Mapped[str | None] = mapped_column(Text, nullable=True)
    planifiee_le: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    cree_le: Mapped[datetime] = _created()
    modifie_le: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # G2 : file de tâches (bail, relance, dédoublonnage).
    max_tentatives: Mapped[int] = mapped_column(
        Integer, nullable=False, default=5, server_default="5"
    )
    verrou_par: Mapped[str | None] = mapped_column(String(100), nullable=True)
    verrou_jusqu_a: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cle_dedoublonnage: Mapped[str | None] = mapped_column(String(200), nullable=True)
    termine_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


PLANIFICATION_PORTEES = ("plateforme", "par_entreprise")


class Planification(ControlBase):
    """G2 : échéance récurrente qui dépose des tâches (une pour la plateforme, ou une par entreprise active)."""

    __tablename__ = "planifications"
    __table_args__ = (
        CheckConstraint(_in("portee", PLANIFICATION_PORTEES), name="ck_planifications_portee_valide"),
        CheckConstraint(
            "(intervalle_secondes IS NULL) <> (heure_utc IS NULL)",
            name="ck_planifications_recurrence_valide",
        ),
        Index("ix_planifications_actif_prochaine_echeance", "actif", "prochaine_echeance"),
    )

    nom: Mapped[str] = mapped_column(String(100), primary_key=True)
    type_tache: Mapped[str] = mapped_column(String(100), nullable=False)
    portee: Mapped[str] = mapped_column(String(20), nullable=False)
    intervalle_secondes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    heure_utc: Mapped[str | None] = mapped_column(String(5), nullable=True)  # "HH:MM", chaque jour
    prochaine_echeance: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    derniere_execution: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    actif: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())


class Sauvegarde(ControlBase):
    __tablename__ = "sauvegardes"
    __table_args__ = (
        CheckConstraint(_in("statut", SAUVEGARDE_STATUTS), name="ck_sauvegardes_statut_valide"),
        Index("ix_sauvegardes_entreprise_id_cree_le", "entreprise_id", "cree_le"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    entreprise_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("entreprises.id", name="fk_sauvegardes_entreprise_id", ondelete="CASCADE"),
        nullable=False,
    )
    chemin: Mapped[str] = mapped_column(String(500), nullable=False)
    taille_octets: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    empreinte_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    chiffree: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    statut: Mapped[str] = mapped_column(
        String(20), nullable=False, default="en_cours", server_default="en_cours"
    )
    cree_le: Mapped[datetime] = _created()
    verifiee_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MigrationEntreprise(ControlBase):
    """C4 : une étape de mise à jour de la base d'une entreprise (module par module)."""

    __tablename__ = "tenant_migrations"
    __table_args__ = (
        CheckConstraint(
            _in("statut", ("en_cours", "reussie", "inchangee", "echouee", "ignoree")),
            name="ck_tenant_migrations_statut_valide",
        ),
        Index("ix_tenant_migrations_entreprise_id_debut_le", "entreprise_id", "debut_le"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    execution_id: Mapped[str] = mapped_column(String(36), nullable=False)
    entreprise_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("entreprises.id", name="fk_tenant_migrations_entreprise_id", ondelete="CASCADE"),
        nullable=False,
    )
    module: Mapped[str] = mapped_column(String(128), nullable=False)
    version_avant: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version_apres: Mapped[int | None] = mapped_column(Integer, nullable=True)
    statut: Mapped[str] = mapped_column(String(20), nullable=False)
    erreur: Mapped[str | None] = mapped_column(Text, nullable=True)
    debut_le: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    fin_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PolitiqueApprobation(ControlBase):
    """B7 : réglage de séparation des tâches d'une entreprise pour une opération."""

    __tablename__ = "politiques_approbation"
    __table_args__ = (
        CheckConstraint(
            "(seuil_montant IS NULL) = (seuil_devise IS NULL)",
            name="ck_politiques_approbation_seuil_complet",
        ),
    )

    entreprise_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("entreprises.id", name="fk_politiques_approbation_entreprise_id", ondelete="CASCADE"),
        primary_key=True,
    )
    operation: Mapped[str] = mapped_column(String(40), primary_key=True)
    createur_distinct: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    seuil_montant: Mapped[str | None] = mapped_column(String(40), nullable=True)  # décimal en texte
    seuil_devise: Mapped[str | None] = mapped_column(String(3), nullable=True)
    modifie_le: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DemandeApprobation(ControlBase):
    """B7 : demande d'approbation, à usage unique."""

    __tablename__ = "demandes_approbation"
    __table_args__ = (
        CheckConstraint(
            _in("statut", ("en_attente", "approuvee", "rejetee", "annulee", "consommee")),
            name="ck_demandes_approbation_statut_valide",
        ),
        Index("ix_demandes_approbation_entreprise_id_cree_le", "entreprise_id", "cree_le"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    entreprise_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("entreprises.id", name="fk_demandes_approbation_entreprise_id", ondelete="CASCADE"),
        nullable=False,
    )
    operation: Mapped[str] = mapped_column(String(40), nullable=False)
    cible_id: Mapped[str] = mapped_column(String(64), nullable=False)
    cible_version: Mapped[int] = mapped_column(Integer, nullable=False)
    empreinte: Mapped[str] = mapped_column(String(64), nullable=False)
    demandeur_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("utilisateurs.id", name="fk_demandes_approbation_demandeur_id", ondelete="CASCADE"),
        nullable=False,
    )
    createur: Mapped[str | None] = mapped_column(String(254), nullable=True)
    montant: Mapped[str | None] = mapped_column(String(40), nullable=True)
    devise: Mapped[str | None] = mapped_column(String(3), nullable=True)
    statut: Mapped[str] = mapped_column(String(20), nullable=False)
    valideur_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("utilisateurs.id", name="fk_demandes_approbation_valideur_id", ondelete="SET NULL"),
        nullable=True,
    )
    cree_le: Mapped[datetime] = _created()
    expire_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decide_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consommee_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class JournalControle(ControlBase):
    __tablename__ = "journal_controle"
    __table_args__ = (Index("ix_journal_controle_entreprise_id_cree_le", "entreprise_id", "cree_le"),)

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    acteur_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("utilisateurs.id", name="fk_journal_controle_acteur_id", ondelete="SET NULL"),
        nullable=True,
    )
    entreprise_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("entreprises.id", name="fk_journal_controle_entreprise_id", ondelete="SET NULL"),
        nullable=True,
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    cree_le: Mapped[datetime] = _created()


class CleIdempotence(ControlBase):
    __tablename__ = "cles_idempotence"
    __table_args__ = (Index("ix_cles_idempotence_expire_le", "expire_le"),)

    entreprise_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("entreprises.id", name="fk_cles_idempotence_entreprise_id", ondelete="CASCADE"),
        primary_key=True,
    )
    cle: Mapped[str] = mapped_column(String(100), primary_key=True)
    empreinte_requete: Mapped[str] = mapped_column(String(64), nullable=False)
    statut_http: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reponse: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    cree_le: Mapped[datetime] = _created()
    expire_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Abonnement(ControlBase):
    __tablename__ = "abonnements"
    __table_args__ = (
        UniqueConstraint("entreprise_id", name="uq_abonnements_entreprise_id"),
        CheckConstraint(_in("statut", ABONNEMENT_STATUTS), name="ck_abonnements_statut_valide"),
        CheckConstraint("delai_grace_jours >= 0", name="ck_abonnements_delai_grace_positif"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    entreprise_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("entreprises.id", name="fk_abonnements_entreprise_id", ondelete="CASCADE"),
        nullable=False,
    )
    statut: Mapped[str] = mapped_column(String(20), nullable=False, default="essai", server_default="essai")
    echeance_le: Mapped[date | None] = mapped_column(Date, nullable=True)
    delai_grace_jours: Mapped[int] = mapped_column(Integer, nullable=False, default=7, server_default="7")
    modifie_le: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class JournalLicence(ControlBase):
    __tablename__ = "journal_licences"
    __table_args__ = (Index("ix_journal_licences_entreprise_id_cree_le", "entreprise_id", "cree_le"),)

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    entreprise_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("entreprises.id", name="fk_journal_licences_entreprise_id", ondelete="CASCADE"),
        nullable=False,
    )
    evenement: Mapped[str] = mapped_column(String(50), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    acteur_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("utilisateurs.id", name="fk_journal_licences_acteur_id", ondelete="SET NULL"),
        nullable=True,
    )
    cree_le: Mapped[datetime] = _created()


class SeauDebit(ControlBase):
    """Seau à jetons de la limitation de débit (B4, migration 0002)."""

    __tablename__ = "seaux_debit"

    cle: Mapped[str] = mapped_column(String(200), primary_key=True)
    jetons: Mapped[float] = mapped_column(Float, nullable=False)
    maj_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class FacteurTotp(ControlBase):
    """Facteur TOTP d'un utilisateur (B5, migration 0003) ; le secret est chiffré (B2)."""

    __tablename__ = "facteurs_totp"

    utilisateur_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("utilisateurs.id", name="fk_facteurs_totp_utilisateur_id", ondelete="CASCADE"),
        primary_key=True,
    )
    secret_chiffre: Mapped[str] = mapped_column(Text, nullable=False)
    actif: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Dernière étape de 30 s acceptée : un code d'une étape déjà utilisée est refusé (rejeu).
    derniere_etape: Mapped[int] = mapped_column(
        BigId, nullable=False, default=0, server_default="0"
    )
    cree_le: Mapped[datetime] = _created()
    active_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProjectionEtat(ControlBase):
    """Dernière mesure d'une projection (F1), lue par les métriques G5."""

    __tablename__ = "projections_etat"

    entreprise_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("entreprises.id", name="fk_projections_etat_entreprise_id", ondelete="CASCADE"),
        primary_key=True,
    )
    projecteur: Mapped[str] = mapped_column(String(64), primary_key=True)
    retard: Mapped[int] = mapped_column(Integer, nullable=False)
    rejets: Mapped[int] = mapped_column(Integer, nullable=False)
    en_erreur: Mapped[bool] = mapped_column(Boolean, nullable=False)
    mesure_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ReconciliationEtat(ControlBase):
    """Dernier contrôle des agrégats d'une entreprise (F4) : des compteurs, jamais de donnée métier."""

    __tablename__ = "reconciliations_etat"

    entreprise_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("entreprises.id", name="fk_reconciliations_etat_entreprise_id", ondelete="CASCADE"),
        primary_key=True,
    )
    projecteur: Mapped[str] = mapped_column(String(64), primary_key=True)
    statut: Mapped[str] = mapped_column(String(16), nullable=False)
    ecarts: Mapped[int] = mapped_column(Integer, nullable=False)
    empreinte: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tente_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    verifie_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dernier_ecart_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CodeSecours(ControlBase):
    """Code de secours à usage unique (B5) : seule l'empreinte SHA-256 est conservée."""

    __tablename__ = "codes_secours"
    __table_args__ = (
        UniqueConstraint("utilisateur_id", "code_hash", name="uq_codes_secours_utilisateur_hash"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    utilisateur_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("utilisateurs.id", name="fk_codes_secours_utilisateur_id", ondelete="CASCADE"),
        nullable=False,
    )
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    utilise_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cree_le: Mapped[datetime] = _created()
