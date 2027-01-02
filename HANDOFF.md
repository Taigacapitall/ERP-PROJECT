# HANDOFF — Vorpal Business Management

> **Document unique de reprise.** C'est le seul fichier à tenir à jour. L'historique des anciennes sessions est archivé dans
> `docs/archive/HANDOFF_HISTORIQUE_2026-11-24.md` (ne plus le modifier). Dernière mise à jour : **16 décembre 2026** (état vérifié sur le dépôt : A2 à A4 ; B1 à B6 ; C1 à C3 ; D1 à D7 ; E0 à E3 ; G1 ; A1 partielle : voir « Avancement au 16/12/2026 » en fin de fichier). E0 validée par Josh le 2 décembre 2026 ; D4 et D7 validées les 5 et 10 décembre 2026.

## 1. Vérifier l'état en 1 minute
```bash
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q                     # attendu : à remesurer avec PostgreSQL 16 (2697 passed, 8 skipped après D7, 10/12 ; 2076 passed, 610 skipped sans PostgreSQL, 16/12)
python -m ruff check .                  # attendu : All checks passed
python -m mypy vorpal                   # attendu : Success, 0 erreur (245 fichiers au 16/12/2026)
git diff core-v1 -- vorpal/core         # attendu après A3 : uniquement des lignes ajoutées (pagination.py, contracts/__init__.py) ; `--numstat` : 0 suppression
```
Le chiffre fait foi seulement s'il est reproduit par ces commandes. Référence avant A1 (sortie fournie par Josh, 27/11/2026) : **886 passed, 2 skipped** ; ruff `.` 62 erreurs ; mypy 3 erreurs (toutes dans l'adaptateur Odoo). Les anciens chiffres 719 et 770 de ce fichier étaient périmés.

## 2. Carte du dépôt
| Chemin | Rôle |
|---|---|
| `vorpal/core/` | Core v1 **gelé** (tag `core-v1`) + **ajouts v1.1** (A3) : `contracts/pagination.py` (`PageRequest`, `Page[T]`, `SortSpec`, exportés par `contracts/`). Ajouts seulement ; tag `core-v1.1` à poser par Josh |
| `vorpal/modules/ventes/` | Clients, catalogue, devis, commandes, factures, paiements, avoirs, PDF, persistance SQL |
| `vorpal/modules/dgi/` | Circuit de certification fiscale (client **simulé** uniquement) |
| `vorpal/modules/achats/` | Fournisseurs, commandes d'achat, réceptions, factures fournisseurs |
| `vorpal/modules/comptabilite/` | **Comptabilité native** (décision E16) : plan OHADA, journaux, écritures, exercices, grand livre, balance, bilan, compte de résultat, clôture |
| `legacy/` | **Archive A1** : adaptateur Odoo (`vorpal/modules/adapters/odoo`), `odoo_addons` et leurs tests, déplacés sans modification. Hors paquet, hors CI, hors Ruff. Voir `legacy/README.md` |
| `tests/` | core, dgi, ventes, achats, stock, comptabilite, integration |
| `docs/` | Documentation de référence (voir §8) |
| `.github/workflows/ci.yml` | **CI (A2)** : Python 3.11 et 3.12, service PostgreSQL 16 ; ruff `.`, mypy strict, contrôle Core (aucune ligne supprimée par rapport à `core-v1`), pytest. Bloquant : aucune étape n'ignore une erreur |
| `vorpal/plateforme/` | **Squelette (A4)** : couche hôte. N'importe que le Core |
| `vorpal/plateforme/control/` | **B1** : `models.py` (14 tables de la base de contrôle, noms de contraintes explicites, `site_id` réservé), `migrate.py` (montée/descente Alembic), `migrations/versions/0001_plan_de_controle.py`. **Écrit mais non exécuté par Claude** (SQLAlchemy/Alembic absents de son environnement) : à valider par `pytest tests/plateforme/test_control_models.py` |
| `vorpal/plateforme/security/secrets.py` | **B2** : chiffrement par enveloppe AES-256-GCM (`SecretBox`, `KeyRing`), rotation sans perte, contexte authentifié, `Secret` et `RedactingFilter` (secrets absents des journaux). Clés maîtres : `VORPAL_MASTER_KEY` (`id:base64`), `VORPAL_MASTER_KEY_PREVIOUS`, ou `VORPAL_MASTER_KEY_FILE` (0600). Testé par Claude : 12 tests, mypy strict propre |
| `vorpal/plateforme/security/passwords.py`, `control/users.py`, `data/common_passwords.txt` | **B3** : Argon2id 19 Mio/2 passes/1 (`Argon2Params`), 8 à 128 caractères, NFKC, mots courants refusés (source et licence : `docs/MOTS_DE_PASSE_COURANTS.md`), force, mot de passe temporaire, `authenticate` à temps constant, création/désactivation/réinitialisation (révoque les sessions). Pas de migration. Fixtures `engine`/`migrated`/`db` partagées dans `tests/plateforme/conftest.py` |
| `vorpal/plateforme/security/{clock,csrf,ratelimit,lockout,sessions,login}.py` | **B4** : sessions serveur (256 bits, SHA-256, inactivité 30 min, absolue 12 h, appareil de confiance 30 j, révocation immédiate, rotation), cookie `__Host-`, CSRF HMAC lié à la session, seau à jetons en base (compare-and-swap sur `version`), verrouillage progressif 1/5/15/60 min par compte et par adresse déduit de `tentatives_connexion`, `login()` (valide lui-même). **Migration 0002** (additive) : `seaux_debit`, `entreprises.appareils_confiance_autorises`. `test_control_models.py` mis à jour (révision 0002, `seaux_debit`). B3 : base de référence 931 réussis, 0 ignoré (PostgreSQL), ruff et mypy propres (189 fichiers) |
| `vorpal/plateforme/catalog.py`, `data/modules_catalog.json` | **C1** : catalogue validé (`load_catalog`, `parse_catalog`, erreurs `CatalogError`), 6 modules (ventes, achats, stock, comptabilite, dgi, `comptabilite_odoo` archivé), libellés FR/EN, maturité `stable`/`beta`/`experimental`/`archived`, permissions, dépendances, navigation. `load_modules` ignore un module absent, archivé (jamais importé) ou invalide. `describe_modules` (états), `manifest_mismatches` (catalogue contre manifestes), `navigation` (module chargé, non archivé, activé pour l'entreprise, maturité ≥ `beta` par défaut, dépendances satisfaites). Navigation déclarée seulement pour Ventes (routes du contrat D5/E4, P3) ; Achats, Stock, Comptabilité et DGI : vide jusqu'à P6. Maturités initiales **à valider par Josh** : ventes, stock, comptabilite = `beta` ; achats, dgi = `experimental`. Le chemin reste `vorpal/plateforme/catalog.py` (et non `tenancy/catalog.py` du cahier) pour ne pas casser A4. Tests : `tests/plateforme/test_catalog.py` |
| `vorpal/plateforme/security/rbac.py`, `data/default_roles.json` | **B6** : 7 rôles par défaut (propriétaire, administrateur, comptable, vendeur, acheteur, magasinier, lecteur ; matrice de l'annexe A du cahier, **à valider par Josh**, modifiable dans le JSON). Permissions = celles du catalogue C1 + 7 permissions Plateforme (`plateforme.users/company/backup/audit/import/support/subscription`, `PLATEFORME_PERMISSIONS`). Le propriétaire (`all_permissions`) reçoit toutes les permissions connues. `load_default_roles`/`parse_roles` rejettent toute permission inconnue, doublon ou rôle manquant. `build_authorization` + `is_allowed` : refus par défaut (permission non déclarée refusée). `install_default_roles` (idempotent, `entreprise_id` NULL = rôles par défaut ; à rappeler après l'ajout d'un module pour que le propriétaire reçoive les nouvelles permissions). `core_user(db, utilisateur_id, entreprise_id, known)` : `vorpal.core.User` ; aucun droit si utilisateur inactif ou absent, appartenance absente, inactive ou d'une autre entreprise ; permissions inconnues d'un rôle en base ignorées. Aucune migration (tables `roles` et `appartenances` de B1). Tests : `tests/plateforme/test_rbac.py` |
| `vorpal/plateforme/security/totp.py`, migration `0003` | **B5** : double authentification TOTP (RFC 6238, SHA-1, 6 chiffres, pas de 30 s, tolérance ±1 pas), écrite avec la bibliothèque standard : **aucune dépendance ajoutée** (pas de `pyotp`), vecteurs de test officiels. Anti-rejeu : `facteurs_totp.derniere_etape` mise à jour par compare-and-swap (un code d'une étape déjà utilisée est refusé). Secret chiffré par B2 (contexte `totp:<utilisateur>`). 10 codes de secours de 80 bits (`XXXX-XXXX-XXXX-XXXX`), à usage unique, seule l'empreinte SHA-256 est stockée, affichés une seule fois. `TotpService` : `begin_enrollment`, `confirm_enrollment`, `verify`, `regenerate_backup_codes`, `remaining_backup_codes`, `disable`. Migration additive `0003` : `roles.exige_2fa`, tables `facteurs_totp` et `codes_secours`. Le rôle propriétaire exige la 2FA par défaut (`require_2fa` dans `default_roles.json`, **à valider par Josh**) ; `requires_enrollment(db, utilisateur_id, entreprise_id)`. `login()` : nouveaux paramètres facultatifs `totp` et `totp_code` ; avec un facteur actif, mot de passe seul → `SecondFactorRequiredError` (aucune session, rien d'enregistré), code faux → `InvalidSecondFactorError` et échec compté (blocage progressif), échec fermé si le service TOTP est absent ; `LoginResult.must_enroll_2fa` (le rôle exige la 2FA et aucun facteur actif : D2 devra limiter la session à l'enrôlement). Un appareil de confiance ne dispense pas du code. Tests : `tests/plateforme/test_totp.py`, `test_rbac.py` |
| `vorpal/plateforme/audit/{schema,persistent_audit,event_store}.py` | **G1** : audit et événements persistants, dans la base de CHAQUE entreprise (pas la base de contrôle). `apply_schema(engine)` (SchemaMigrationManager du Core, module `plateforme`, version 1) crée `plateforme_audit` (ajout seul garanti par triggers PostgreSQL/SQLite), `plateforme_audit_tete` (tête de chaîne : verrou d'écriture, détection de troncature) et `plateforme_evenements` ; **C2 doit l'appeler** à la création d'une entreprise, **C3 doit brancher** `PersistentAuditLog(engine)` (hérite de `AuditLog`, même chaîne SHA-256 que le Core : hachage identique, vérifié par test) et `SqlEventStore(engine)` (`EventStore`, dédoublonnage par `id`) dans l'`AppContext`. Écritures = transactions courtes autonomes, sérialisées par la tête de chaîne ; horodatage stocké en ISO exact (offset et microsecondes conservés) ; `before`/`after`/`payload` en JSON canonique (Decimal et datetime relus comme texte, comme le Core les hache). `verify_chain()` détecte modification, suppression, trou et troncature ; `AuditError` si le schéma est absent. Aucune migration Alembic (base de contrôle inchangée). Tests : `tests/plateforme/test_persistent_audit.py` (dont 9 cas d'altération, 8 écrivains concurrents), `test_event_store.py` |
| `vorpal/plateforme/tenancy/{strategy,provisioner}.py`, migration `0004` | **C2** : provisionnement idempotent d'une entreprise. `TenantProvisioner.provision_new(slug, nom, admin_email, admin_nom, modules=None)` (ou `register` puis `provision`) : 5 étapes `reserve` → `role` → `base` → `schema` → `finalisation`, chacune idempotente, un commit de contrôle par étape, jamais de transaction de contrôle autour de `CREATE DATABASE`. Base et rôle `vorpal_<slug>` (slug `^[a-z][a-z0-9_]{0,55}$`), mot de passe du rôle généré puis **chiffré (B2, contexte `entreprise:<id>:base`) AVANT la création du rôle** : une reprise le réutilise. `TenantStrategy` (interface minimale) + `PostgresDedicatedStrategy` : DDL par `psycopg.sql` (noms validés, `Identifier`/`Literal`, jamais de f-string), connexion d'administration en AUTOCOMMIT depuis une URL de configuration, rôle `LOGIN` sans SUPERUSER/CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS, `CONNECTION LIMIT 6` (4+2), `REVOKE ALL ON DATABASE ... FROM PUBLIC`. Les migrations (`apply_schema` G1 puis `install` de chaque module activé) s'exécutent connecté EN TANT QUE rôle de l'entreprise (il possède ses tables). Finalisation atomique : rôles par défaut (B6), administrateur (B3, mot de passe temporaire renvoyé UNE fois dans `ProvisionResult`, absent de son `repr`), appartenance propriétaire, statut `active`. Échec : `etat_provisionnement='echec'`, `derniere_erreur` sans secret ; relancer `provision` reprend sans doublon. Verrou portable (`provisionnement_verrou_le`, expire après 15 min). **Migration 0004** (additive) : colonnes `entreprises.etat_provisionnement`, `derniere_erreur`, `identifiants_chiffres`, `modules_actifs`, `provisionnement_verrou_le` ; `test_control_models.py` vise la révision `0004`. Modules : par défaut ceux du catalogue chargés, non archivés et instanciables sans argument (donc **pas DGI**, dont le constructeur exige un client et une table de taxes : fournir `module_factory`, composition à faire en P6/I4 ou D1). Contexte de provisionnement : audit et bus **en mémoire** (C3 branche G1). **Écrit mais non exécuté par Claude** (SQLAlchemy, pytest et PostgreSQL absents de son environnement) : à valider par Josh. Prérequis : l'utilisateur de `VORPAL_ADMIN_DATABASE_URL` (ou de l'URL passée à `PostgresDedicatedStrategy`) doit pouvoir créer rôles et bases (superutilisateur ; en production, un rôle dédié avec CREATEROLE et CREATEDB et l'appartenance aux rôles créés, à régler en G6). Ne pas activer `log_statement=ddl|all` (`CREATE ROLE ... PASSWORD`). Tests : `tests/plateforme/test_provisioner.py` (orchestration sur doublure SQLite, base de contrôle SQLite et PostgreSQL), `test_tenancy_postgres.py` (PostgreSQL réel : drapeaux du rôle, propriété des tables, accès croisés refusés, reprise, mot de passe à caractères spéciaux, durée < 60 s), `tenancy_helpers.py` |
| `vorpal/plateforme/tenancy/{cache,runtime}.py` (+ `PoolSettings` et `open_pooled` dans `strategy.py`), `docs/adr/ADR-014.md` | **C3** : contexte d'exécution par entreprise. `TenantRuntime(control_engine, strategy, secret_box, entries, settings=, module_factory=, base_config=, clock=)` ; `with runtime.acquire(entreprise_id) as tenant:` (l'identifiant vient de la SESSION, R5) donne un `TenantContext` (`engine`, `app` = `AppContext` complet, `registry`, `audit` = `PersistentAuditLog`, `events` = `SqlEventStore`, `modules`, `module_states`, `skipped`, `module(nom)` qui refuse un module non démarré). Rien n'est partagé entre entreprises (moteur, bus, autorisations, instances de module, journaux). Ouverture : lecture de la ligne `entreprises`, refus si non `active` ou provisionnement inachevé (`TenantUnavailableError` : `company_suspended`, `company_archived`, `company_not_active`, `company_not_provisioned`, `tenant_credentials_unreadable`, `tenant_unreachable`, `tenant_schema_missing` ; `NotFoundError` `company_not_found`), mot de passe déchiffré (contexte `entreprise:<id>:base`, jamais conservé, masqué des journaux), `strategy.open_pooled(...)` = pool 4+2, `pool_pre_ping`, `pool_recycle`, refusé si > limite du rôle ; contrôle de connexion et du schéma G1 ; modules = ceux de `entreprises.modules_actifs` seulement (absent, archivé, constructeur sans fabrique, dépendance manquante, échec de `start` : signalé, jamais bloquant). Échec d'ouverture : moteur libéré (`dispose`), rien ne reste. **Cache** (`cache.py`, stdlib seule, `LeasedCache`) : LRU borné `max_contexts` (6 par défaut), expiration d'inactivité (15 min), bail par utilisateur : un contexte utilisé n'est JAMAIS fermé (`invalidate`/arrêt le retirent, fermeture au dernier bail rendu), une seule instance vivante par entreprise (le rôle est limité à 6 connexions : le remplaçant attend la fermeture de l'ancien), construction unique en cas de demandes simultanées (erreur partagée, pas de tempête), fermeture = arrêt des modules puis `dispose()` même en erreur, bail oublié rendu à sa destruction. **Réglages** `RuntimeSettings` (relire après la mesure G6) : `max_contexts x (pool+débordement) <= max_total_connections` vérifié (6 x 6 <= 40), surcharge par `VORPAL_TENANT_POOL_SIZE`, `_MAX_OVERFLOW`, `_MAX_CONTEXTS`, `_MAX_CONNECTIONS`, `_IDLE_SECONDS` (`RuntimeSettings.from_environ`). Le statut est relu au plus toutes les 30 s sur un contexte ouvert : une suspension prend effet sans redémarrage ; appeler `runtime.invalidate(id)` après changement d'identifiants ou de modules (C6/C7). `runtime.reap_idle()` est aussi appelé à chaque `acquire` (G2 pourra le planifier) ; `runtime.close()` laisse 10 s aux requêtes en cours puis ferme tout. **Les modules démarrent à l'ouverture** (`start_all` appelle `install` : migrations en attente appliquées par le rôle de l'entreprise) ; C4 devra migrer AVANT d'exposer l'entreprise. DGI exige une `module_factory` (comme en C2). **Écrit mais non exécuté en entier par Claude** : `test_cache.py` a été exécuté (25 tests, relances et mutations), la logique de `runtime.py` a été exécutée sur doublures, mais `test_runtime.py` et `test_runtime_postgres.py` (SQLAlchemy, PostgreSQL) sont à valider par Josh. Tests : `tests/plateforme/test_cache.py`, `test_runtime.py` (100 entreprises, isolation, statut, modules, fuite de moteurs, arrêt), `test_runtime_postgres.py` (PostgreSQL réel : pool 4+2, 7e connexion refusée, aucune connexion restante dans `pg_stat_activity` après éviction et arrêt) |
| `vorpal/plateforme/settings.py`, `vorpal/plateforme/api/{app,errors,middleware,health,context}.py` (+ paquets vides `api/routes/`, `api/modules/`), `scripts/export_openapi.py`, `docs/api/openapi.json`, `docs/adr/ADR-016.md` | **D1** : squelette FastAPI. `create_app(settings=None, *, readiness=(), routers=(), shutdown_hooks=())` n'ouvre AUCUNE ressource : tout s'injecte (D2/P6 composent `TenantRuntime`, base de contrôle, routeurs). Lancement : `uvicorn --factory vorpal.plateforme.api.app:create_app`. **Erreurs RFC 9457** (`application/problem+json`) pour TOUTES les erreurs : `type` `urn:vorpal:problem:<code>`, `code` stable (minuscules et soulignés ; le front traduit), `request_id`, `instance`, `errors[{pointer,code,message}]` pour une validation (jamais la valeur reçue) ; 5xx : détail générique, le détail va au journal. Les routes lèvent `ApiError(statut, code, message, headers=, extra=)` ou une `VorpalError` : table `_RULES` de `errors.py` (Core : validation 422, introuvable 404, conflit 409, conformité 422, externe 502 ; `AuthenticationError`/2FA 401 ; `TooManyAttemptsError` 429 + `Retry-After` ; `TenantUnavailableError` suspendue/archivée/inactive 403, autres 503 ; `CacheSaturatedError` 503 + `Retry-After: 1`). **Intergiciels ASGI** (externe vers interne) : `RequestIdMiddleware` (`X-Request-ID`, repris s'il est sûr : 8 à 64 caractères `[A-Za-z0-9._-]`, sinon uuid4 hex ; `current_request_id()` pour les journaux de G5), `SecurityHeadersMiddleware` (CSP `default-src 'none'; frame-ancestors 'none'...`, HSTS `max-age` sans includeSubDomains, nosniff, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` sans écraser une valeur posée par la route), CORS strict (`VORPAL_CORS_ORIGINS`, liste blanche, jamais `*`, credentials, refus de préflight en problème `cors_forbidden`), `UnhandledErrorMiddleware` (INTÉRIEUR : le 500 porte identifiant, en-têtes de sécurité et CORS). Réglages `ApiSettings` : `VORPAL_CORS_ORIGINS`, `VORPAL_HSTS_MAX_AGE` (0 = désactivé), `VORPAL_READINESS_TIMEOUT`. **Sondes à la racine** : `/healthz` (aucune dépendance), `/readyz` (vérifications `ReadinessCheck(nom, fonction)` hors boucle d'événements, délai, verrou par vérification tenu par le fil ; 503 `not_ready` avec `checks` `ok`/`failed`/`timeout`, jamais le texte de l'erreur ; 503 `shutting_down` pendant l'arrêt) ; `control_database_check(engine)` exige la base de contrôle à la DERNIÈRE révision Alembic. OpenAPI à `/api/v1/openapi.json`, **pas de Swagger/ReDoc** (CSP) ; instantané versionné `docs/api/openapi.json` : après tout changement de contrat, `python scripts/export_openapi.py` (`--check` pour vérifier ; un test échoue si périmé). Routeurs montés sous `/api/v1` avec les réponses d'erreur communes (`PROBLEM_RESPONSES`). **Exécuté par Claude** : 127 tests D1 sur SQLite ET PostgreSQL 16 (0 ignoré), ruff et mypy propres. Tests : `tests/plateforme/test_api_{errors,middleware,health,app,integration}.py`, `api_helpers.py` |
| `vorpal/plateforme/api/{guards,deps,composition}.py`, `api/routes/auth.py`, `docs/adr/ADR-017.md` | **D2** : session, entreprise et droits. `create_secured_app(services, settings, routers=…)` compose D1 + authentification et REFUSE de démarrer si une route n'est pas gardée (`guards.PUBLIC_ROUTES` = liste blanche : `/healthz`, `/readyz`, OpenAPI, `/auth/login`). Gardes : `require_session()`, `require_company()`, `require_permission("module.action")` (yield : bail `TenantRuntime` rendu en fin de requête). Session par cookie `__Host-` + CSRF `X-CSRF-Token` sur méthodes non sûres ; entreprise issue de la SESSION (corps `extra="forbid"`) ; ressource d'une autre entreprise = 404. Routes : `POST /auth/login`, `/auth/logout`, `GET /auth/me`, `POST /auth/company` (rotation), `POST /auth/password` (seule action avec un mot de passe temporaire). `ApiServices.create(control_engine, runtime, hasher, entries, sessions=, totp=)` s'injecte dans `app.state.services`. Tests : `tests/plateforme/test_api_{guards,session,isolation}.py` (matrice d'isolation générée depuis la table des routes ; une route D5/D6 y entre seule ; paramètres de chemin à déclarer dans `PARAMS`/`BODIES`). **Reste** : 2FA imposée (`must_enroll_2fa` seulement signalé, B5/P4) ; `docs/api/openapi.json` à régénérer avec le routeur d'auth (P6/E1) ; uvicorn `--proxy-headers` (G6). |
| `docs/design/{tokens.json,direction-visuelle.md,assets/}`, `scripts/generate_design_tokens.py`, `web/src/design/{tokens.css,fonts/}`, `docs/adr/ADR-015.md` | **E0 (première livraison : jetons, VALIDÉE par Josh le 2 décembre 2026)** : direction visuelle, jetons de design, polices et logos. `tokens.json` = source unique (palette de la charte sans couleur ajoutée, rôles `clair.*` / `sombre.*`, verre, rayons, typographie, états, 30 paires de contraste WCAG) ; `web/src/design/tokens.css` est GÉNÉRÉ (`python scripts/generate_design_tokens.py`, `--check` pour vérifier, `--contrasts` pour afficher les ratios) : ne jamais le modifier à la main. Pas de rouge (décision de Josh). Polices Saira et Inter (woff2 latin, OFL) hébergées dans `web/src/design/fonts/`. Logos PNG transparents (sans retouche de forme) dans `docs/design/assets/` ; un SVG vectoriel reste à fournir pour E1. Reste à livrer : maquettes HTML/PDF des cinq écrans (reproduction des maquettes des cahiers) et inventaire des composants ; E0 n'est terminée qu'à la validation écrite de Josh (annexe B). E1 devra générer la configuration Tailwind depuis `tokens.json`. Tests : `tests/plateforme/test_design_tokens.py` (106 tests, sans base de données ; exécutés par Claude, mutations détectées) |
| `docs/design/maquettes/{composants.css,01-coquille.html,02-tableau-de-bord.html,03-liste-factures.html,04-connexion.html,05-abonnement-acces.html,index.html,pdf/}`, `docs/design/inventaire-composants.md`, `scripts/{build_mockups.py,export_mockups_pdf.py}` | **E0 (deuxième livraison : maquettes, VALIDÉES par Josh le 2 décembre 2026 (annexe B du cahier : docs/design/annexe-B-validation.md))** : cinq écrans « Direction A » reproduits depuis le cahier v1.1 (p. 13 à 15), chacun en HTML autonome (CSS, polices et logos intégrés, aucune ressource externe) et en PDF d'une page. Les pages sont GÉNÉRÉES (`python scripts/build_mockups.py`, `--check` pour vérifier) à partir de `web/src/design/tokens.css`, de `composants.css` (uniquement des `var(--…)`) et des gabarits du script : ne jamais les modifier à la main. PDF : `python scripts/export_mockups_pdf.py` (Playwright + Chromium, hors dépendances du dépôt ; non vérifiés par les tests, rendu dépendant du navigateur ; la carte translucide perd son flou à l'export PDF, repli sans flou). Aucun jeton ni couleur ajouté. Reste : revue écrite de Josh (annexe B), puis le formulaire de facture (explicitement après validation). Tests : `tests/plateforme/test_mockups.py` (30 tests, sans base de données) |
| `docs/adr/` | **ADR-001 à 013** (voir `docs/adr/README.md`) ; 001 à 010 dérivés de R1 à R8 et §5.1/5.5, à valider par Josh |
| `scripts/check_additive_changes.py` | Refuse toute ligne supprimée par rapport à `core-v1` (utilisé par la CI) |
| `tests/plateforme/` | Tests d'architecture : aucun module/Core n'importe la Plateforme, modules indépendants entre eux, Plateforme sans import de module, `offline-core` sans DOM ni service worker (vacuité tant que le paquet n'existe pas), démarrage sans module absent/archivé |
| `docker-compose.yml` | PostgreSQL 16 de développement (`docker compose up -d db`) |

## 3. État par module (preuves : tests exécutés le 24/11/2026 ; lignes API et interface mises à jour le 16/12/2026)
| Module | Statut | Remarque |
|---|---|---|
| Core | Vérifié, inchangé | Identique à `core-v1` |
| Ventes — devis, commandes, clients | Vérifié | Cycle complet exécuté sur base SQL |
| Ventes — **facturation classique (sans DGI)** | Vérifié (lot 1) | Voir §5 |
| DGI | Simulateur seulement | Pas de client réel, pas d'homologation (évolution distincte) |
| Achats | Présent, peu de tests dédiés (9) | Pas encore exercé par scénario complet ni relié à la comptabilité |
| Comptabilité native | Vérifié (51 tests) | Grand livre, états, clôture ; branchée aux événements Ventes (facture classique, avoir, encaissement, annulation) et DGI (facture/avoir certifié) ; **Achats et Paie non branchés** ; plan de base à valider ; voir `docs/COMPTABILITE.md` |
| Comptabilité (Odoo) | **Archivé** (`legacy/`, A1) | Voie abandonnée ; code conservé tel quel, non testé en CI |
| API / authentification | **Présentes** (D1 à D7) | API v1 exécutable (`vorpal.plateforme.api.bootstrap`), routes Ventes (D5), profil et membres (D6), flux de changements (D7) ; enrôlement 2FA et branchement P6 restent à faire |
| Interface web | **Partielle** (E0 à E4, E7) | Écrans Clients, Factures, Paiements, Impayés et formulaire de facture livrés ; jalon J1 prêt à valider |

## 4. Qualité mesurée
- Tests : avant A1, 886 réussis, 2 ignorés. Après A1 (mesuré par Josh le 28/11/2026) : **829 réussis, 0 ignoré**, ruff `.` sans erreur, mypy sans erreur (175 fichiers), `git diff core-v1 -- vorpal/core` vide. La différence (57 réussis + 2 ignorés) correspond aux tests Odoo archivés. Couverture `vorpal/` : 93 % (mesurée avant le lot 1).
- Avant A1 : `ruff check .` 62 erreurs (6 `adapters/odoo`, 9 `odoo_addons`, 47 `tests`) ; mypy 3 erreurs (`odoo/handlers.py`, `odoo/inbox.py`).
- Après A1 : Odoo archivé dans `legacy/` (exclu de Ruff via `extend-exclude`, hors paquet donc hors Mypy) ; 34 erreurs Ruff de `tests/ventes` corrigées (style seul). Résultat confirmé : Ruff 0 erreur, Mypy 0 erreur.
- Les 17 fichiers `*.backup*` / `*.bak` restent en place, ignorés par `.gitignore`, **non supprimés** (décision Josh en attente).
- Ne jamais relâcher Ruff/Mypy ni ajouter `type: ignore` pour masquer une erreur.

## 4 bis. CI (A2)
- La CI expose `VORPAL_TEST_DATABASE_URL` (PostgreSQL 16), lue par `tests/plateforme/test_control_models.py` (B1) ; en local sans cette variable, les cas PostgreSQL sont ignorés (skipped). Dépendances ajoutées en B1, extra `plateforme` (inclus dans `dev`) : `alembic>=1.13,<2` (migrations de la base de contrôle, imposé par le cahier B1) et `psycopg[binary]>=3.2,<4` (pilote PostgreSQL pour les tests et la base de contrôle) ; B3 : `argon2-cffi>=23.1,<26` (Argon2id ; 25.1.0 testé par Josh, argon2-cffi-bindings 26.2.0) ; B2 : `cryptography>=43,<51` (AES-GCM ; version 50.0.1 utilisée par Claude pour ses essais). Bornes de version, non vérifiées sur PyPI depuis l'environnement de Claude.
- Le contrôle Core de la CI utilise `scripts/check_additive_changes.py` (A4). Pré-requis : le tag `core-v1` doit exister sur GitHub (`git push origin core-v1` si absent).
- À faire par Josh : activer la protection de branche `main` (exiger le contrôle « Contrôles (Python 3.11) » et « (3.12) » avant fusion) ; vérifier qu'une erreur volontaire fait échouer la CI (voir livraison A2).

## 4 ter. Dépendances D1
Extras `plateforme` et `dev` : `fastapi>=0.115,<1` (testé : 0.165.0, starlette 1.10.0) et `uvicorn>=0.30,<1` (testé : 0.55.0). `python-multipart` sera ajouté avec H1 (téléversement), pas avant. `httpx2` est dans l'extra `dev` (3 décembre 2026) : Starlette l'utilise pour `TestClient`, plus aucun avertissement (httpx reste une dépendance du projet).

## 5. Facturation commerciale classique (lot 1, sans DGI)
Services (exposés par `VentesModule`) : `classic_service` (`services/classic_invoicing.py`), `query_service` (`services/invoice_queries.py`), `documents.py` (PDF, CSV), plus `customer_service`, `pricing_service`, `quote_service`, `order_service`, `invoice_service` (mode DGI).
- **Émission** : numérote, fige les totaux, **n'émet aucun événement DGI**. Statut `VALIDATED` = « Émise » (pas de nouveau statut ni de changement de schéma). Client sans NIF accepté.
- **Facture depuis commande** (totale ou partielle, suivi des reliquats) ; devis → commande → facture.
- **Paiements** : partiels, acomptes lettrés plus tard, annulation, refus des doublons de référence et des dépassements de solde ; événement `payment.received` émis après commit.
- **Avoirs** (totaux ou partiels, motif obligatoire, cumul ≤ facture) ; **annulation = avoir total**, refusée si encaissée ou déjà créditée. Le motif est conservé dans le journal d'audit (pas de champ dédié dans le domaine).
- **Consultation** : liste filtrée, impayés échus, relevé client par devise (USD/CDF).
- **Documents** : PDF facture / avoir / devis (reportlab, extra `pdf`), mention « non certifié par la DGI » ; export CSV.
- **Numérotation** : allocation atomique `UPDATE … RETURNING` (corrige un défaut constaté : 3 échecs sur 8 émissions simultanées ; désormais 8/8 sans doublon).
- Permissions : émission `ventes.confirm` · création/paiement `ventes.create` · avoir, annulation, annulation de paiement `ventes.admin` · lecture `ventes.view`.
- Fichiers existants modifiés (autorisés explicitement) : `ventes/domain/invoices.py` (+ paramètre `allow_uncertified_original`, défaut inchangé), `ventes/module.py`, `ventes/adapters/persistence/numbering.py`, `pyproject.toml` (extra `pdf`).
- Tests : `tests/integration/test_ventes_classic_flow.py` (10 tests : flux complet, garde-fous, permissions, redémarrage sur base fichier, concurrence, PDF/CSV).

## 6. Feuille de route MVP (issue de l'audit du 23/11/2026)
| # | Élément | État |
|---|---|---|
| E1–E7 | Facturation classique, clients sans NIF, paiements, consultation/impayés, avoirs/annulation, commande → facture, PDF/CSV | **Livré (lot 1)** |
| E11 | Services Ventes tous exposés par le module | **Livré (lot 1)** |
| E13 | Concurrence et base fichier | **Partiel** : numérotation et redémarrage testés ; PostgreSQL non testé |
| E8 | API + authentification + rôles | **Livré** (D1 à D7) ; reste : enrôlement 2FA imposé (P4), branchement P6 |
| E9 | Interface web | **Partiel** : E1 à E4 (a à d) et E7 livrés ; jalon J1 prêt à valider (`verify_e4d.sh`) ; devis, commandes, PWA (E5) et hors ligne à faire |
| E10 | Installation, base persistante, sauvegarde/restauration, profil entreprise éditable, audit persistant | **Partiel** : plan de contrôle, audit persistant et profil d'entreprise (D6) livrés ; sauvegarde/restauration (G3, G4) et installation (G6) à faire (**critique**) |
| E12 | Règles métier `A_VALIDER` (TVA, arrondis, numérotation, relances) | À valider par un comptable |
| E14 | Relances automatiques | À faire |
| E15 | Achats exploitable (paiement fournisseur, écrans) | À faire |
| E16 | Comptabilité native (grand livre, balance, bilan, résultat, clôture) | **Socle et branchement Ventes/DGI livrés** ; reste : Achats/Paie, états PDF/CSV, balance âgée, validation comptable |
| E17 | Corriger Ruff/Mypy Odoo, nettoyer le dépôt | A1 : Odoo archivé, Ruff nettoyé ; 17 sauvegardes à traiter |
| E18 | Tableaux de bord, e-mail, import CSV, taux de change | À faire |
| E19 | DGI réelle et facture normalisée | Plus tard, évolution distincte |

**Verdict actuel (16/12/2026)** : l'API protégée, l'authentification et le socle de l'interface existent ; **pas encore un produit utilisable** tant que les écrans Ventes (E4, qui attend E7), l'abonnement (C7), les sauvegardes (G3) et l'installation (G6) ne sont pas livrés. Le prochain lot est E7 puis E4 (jalon J1), avec C7 et G2 en parallèle.

## 7. Règles de travail
- Ne pas modifier `vorpal/core/` ni les contrats sans autorisation explicite. Zones sensibles : `vorpal/modules/ventes/domain/`, `settings.py`, `ports/`.
- Ne pas supprimer ni affaiblir de tests ; ne pas relâcher Ruff/Mypy.
- Commit et push **uniquement avec autorisation explicite**, par lots, avec résultats de tests rapportés exactement.
- Ne jamais ajouter au dépôt de sauvegardes (`*.backup*`, `*.bak`, `_backups*`, `_sauvegardes_*`) : elles sont ignorées par `.gitignore`.
- **Un seul HANDOFF** : toute mise à jour se fait dans ce fichier (section §3, §4, §6) ; ne pas créer de nouvelles copies datées.

## 8. Documents de référence
| Document | Contenu |
|---|---|
| `HANDOFF.md` | État, procédure de reprise, feuille de route (ce fichier) |
| `docs/CORE_DOCUMENTATION.md` | Architecture et règles du Core |
| `docs/VENTES_DOCUMENTATION.md` | Module Ventes (§16 : facturation classique) |
| `docs/COMPTABILITE.md` | État de la comptabilité Odoo/OHADA |
| `docs/AUDIT_COMPTA_OHADA.md`, `docs/README_ADAPTATEUR_ODOO.md` | Audit OHADA ; installation de l'adaptateur Odoo (archivé) |
| `docs/archive/` | Historique (lecture seule) |

## 9. Points ouverts
- Valider avec un comptable les points `A_VALIDER` (taux de TVA, arrondi par ligne ou global, formats de numérotation, délais de relance).
- Avoirs avec remboursement client : le solde net négatif est affiché mais aucun remboursement n'est géré.
- **D1 fait** (voir la carte du dépôt). **Pour D2** : la dépendance de session lit `request.app.state` (`settings`, `probe`) ; ouvrir le contexte par `with runtime.acquire(session.entreprise_id)` (dépendance à `yield`, route SYNCHRONE : elle s'exécute dans le pool de fils, le moteur est synchrone) ; `runtime.close` et `engine.dispose` se passent en `shutdown_hooks` ; lever `ApiError(401, "session_required", ...)` ; ajouter à `_RULES` toute erreur d'auth nouvelle ; la matrice d'isolation de D2 doit couvrir `/healthz` et `/readyz` comme seules routes sans garde (liste blanche explicite). Brancher `control_database_check` et le `TenantRuntime` à la composition de l'application (P6).
- **C3 fait** : `TenantRuntime` (voir la carte du dépôt). **À brancher ensuite** : D2 ouvre le contexte par `runtime.acquire(session.entreprise_id)` à chaque requête (dépendance FastAPI à `yield`, bail rendu en fin de requête) ; C6/C7 appellent `runtime.invalidate(id)` à la suspension ; la composition de `TenantRuntime` (stratégie PostgreSQL, `SecretBox`, catalogue, `module_factory` pour DGI) se fait au démarrage de l'application (P6/I4).
- Le journal d'audit (`AuditLog` du Core) est en mémoire : côté Plateforme il est persistant (G1) et branché dans le contexte de chaque entreprise par C3, sans toucher au Core.
- DGI réelle : client HTTP, mapping des groupes de taxe, homologation (hors périmètre MVP).

## Tests PostgreSQL en local
1. `docker compose up -d db`, puis une seule fois :
   `docker compose exec db psql -U vorpal -d vorpal_dev -c "CREATE DATABASE vorpal_test;"`
2. `export VORPAL_TEST_DATABASE_URL="postgresql://vorpal:vorpal_dev@127.0.0.1:5432/vorpal_test"`
   (utiliser 127.0.0.1 et non localhost : le compose publie le port en IPv4 seulement)
3. `ruff check . && mypy vorpal && pytest -q -rs` → attendu : 0 skipped.

Chaque test PostgreSQL crée puis supprime son propre schéma temporaire `t_<hex>`.
`test_migration_matches_models` compare migration et modèles (défauts serveur, types sur PostgreSQL).
Versions testées (28/11/2026, Python 3.14) : alembic 1.20.1, cryptography 50.0.2,
psycopg[binary] 3.3.9, SQLAlchemy 2.1.9.
Base de référence : 893 tests réussis, 0 ignoré (B1 validée sur SQLite et PostgreSQL 16).

après B4 : 981 passed in 128.91s (0:02:08)
            All checks passed!
            Success: no issues found in 196 source files
            
apres c2 : 1517 passed in 509.53s (0:08:29)
après D2 : 1938 passed in 620.65s (0:10:20) (PostgreSQL 16, 0 ignoré)

<!-- D3-BEGIN -->
## D3 — Pagination, filtres, idempotence (patch du 05/12/2026, à valider par Josh)

**État : livré dans ce patch, non commité.** Voir `docs/adr/ADR-018.md` et `docs/design/D3-pagination-idempotence.md`.

- **Plateforme** (`vorpal/plateforme/api/`) : `pagination.py` (curseur signé HMAC, lié à l'entreprise, à la ressource, au tri et aux filtres), `filters.py`, `idempotency.py` (table `cles_idempotence` existante), `concurrency.py` (ETag `"v<n>"`, `If-Match`), `encoding.py` (montants en chaînes, UUID canoniques). Extensions additives : `ApiServices.cursor_key`, `errors.py` (412 pour `version_conflict`).
- **Ventes** : colonnes `version`, `updated_at`, `deleted_at` sur clients, paiements, factures (migration étape 2, idempotente, retour arrière manuel) ; `ports/versioning.py`, `ports/queries.py`, adaptateurs SQL et mémoire ; services : `payment_id`, `invoice_id`, `expected_version`, `capture`, `delete_draft`. Le module expose `queries`.
- **Core : inchangé** (`vorpal/core/`, `tests/core/`, `docs/CORE_DOCUMENTATION.md`).
- **Un test existant adapté** : `test_migrations_registers_version_one` (la liste des migrations passe de [1] à [1, 2]).
- **À faire au branchement (P6)** : passer `cursor_key=derive_cursor_key(keyring)` à `ApiServices.create`. Ajouter une purge planifiée de `cles_idempotence` (G2). D4 étend `ports/queries.py` (impayés…). Ajouter la ligne ADR-018 à `docs/adr/README.md`.
- **Décisions ouvertes** : suppression logique d'un client ou d'un paiement (règle métier) ; montants non filtrables ni triables (texte sous SQLite).
- **Mesures** (PostgreSQL 16 local, 100 000 factures, page de 50) : p95 de 4 à 20 ms selon le scénario ; à refaire sur le VPS.
- **Tests** : voir `RAPPORT_D3.md` pour les résultats exécutés.
<!-- D3-END -->

<!-- D4-BEGIN -->
## D4 — Ports de lecture Ventes : impayés (05/12/2026, validé par Josh)

**État : exécuté et validé en local (Kali, Python 3.14), branche `feature/d4-lecture-ventes`.** Décision : `docs/adr/ADR-019.md` ; guide : `docs/design/D4-lecture-impayes.md`.

- **Déjà couvert par D3 (non touché)** : listes paginées par curseur, filtres typés et tris autorisés pour clients, paiements, factures (`SalesQueries`). Aucune méthode existante modifiée.
- **Ajouté** : `ports/queries.py` (`UnpaidInvoice`, `UnpaidQueries`, `FILTER_AS_OF`, `FILTER_OVERDUE`) ; `adapters/persistence/queries.py` (`build_unpaid_queries` : préfiltrage SQL puis solde net par lots, arithmétique `Money` identique au service) ; `VentesModule.unpaid`.
- **Règle** : impayé = facture de vente VALIDATED ou CERTIFIED, solde net > 0. Mêmes résultats que `InvoiceQueryService.list_overdue` et `list_invoices(unpaid_only=True, status=…)` (test d'équivalence). Les brouillons et rejetées, que `list_invoices(unpaid_only=True)` laisse passer, sont hors périmètre.
- **Additif** : 3 lignes supprimées au total (fusion d'imports : 1 dans `adapters/persistence/queries.py`, 2 dans `module.py`). Core, domaine, `settings.py`, migrations inchangés ; aucune colonne ni index ajouté. `check_additive_changes.py` : conforme.

### Résultats mesurés (Josh, 05/12/2026)
- `tests/ventes/adapters/persistence/test_queries.py` : **88 réussis** (SQLite + PostgreSQL). Un test erroné (`status = DRAFT`, valeur hors énumération, rejetée par la validation) a été corrigé ; la suite complète est ensuite verte.
- Avant cette correction, suite complète : 2273 réussis, 2 échecs (ce test, ×2 bases), 7 ignorés. Base de référence avant D4 : 2187 réussis, 5 ignorés.
- `ruff check .` : propre. `mypy vorpal` : 232 fichiers, 0 erreur.
- **Performance** (PostgreSQL local, 100 000 factures, page de 50 ; jeu : 90 % soldées, 4 % partielles, 6 % impayées, réparties au hasard ; `VORPAL_D4_PERF=1`) :

| Scénario | PostgreSQL médiane / p95 | SQLite médiane / p95 |
|---|---|---|
| tous les impayés, page 1 | 91,4 / 99,0 ms | 83,0 / 86,6 ms |
| impayés échus, page 1 | 88,4 / 101,7 ms | 85,0 / 90,5 ms |
| un client | 35,0 / 39,8 ms | 50,8 / 65,6 ms |
| page suivante (curseur) | 88,7 / 95,8 ms | 86,0 / 91,5 ms |

  Cible §7.2 (< 200 ms) tenue sur PostgreSQL local avec ~2× de marge. Aucun index ni colonne de solde nécessaire à ce stade.

### À faire / limites
- **Refaire la mesure sur le VPS réel** (cible du cahier) et sur des données réelles : le coût de la première page croît quand les impayés sont rares dans l'ordre demandé. Si > 200 ms : index additif `(due_date, id)` (migration étape 3 + adaptation du test de migration) ou colonne de solde, avec autorisation.
- Date de référence par défaut : `clock().date()` (UTC) ; à aligner avec `ApplicationService._today` si un autre fuseau y est appliqué.
- Brancher la route des impayés (P6/D5+) avec `ventes_module.unpaid` ; vérifier le rendu de `UnpaidInvoice` par `paginate`/`jsonable`.
- Décision ouverte : `list_invoices(unpaid_only=True)` inclut brouillons et rejetées (comportement existant conservé).
- ADR-018 et ADR-019 ajoutés au registre `docs/adr/README.md`.
<!-- D4-END -->

<!-- D5-BEGIN -->
## D5 — Routes Ventes (code présent ; section ajoutée le 16/12/2026)

**État : code, tests et documentation présents dans le dépôt (vérifié le 16/12/2026) ; mesures et validation écrite de Josh à consigner ici.**
Guide : `docs/api/D5_VENTES.md`.

- `vorpal/plateforme/api/modules/ventes.py` : 38 routes (clients, devis, commandes, factures, paiements, avoirs, impayés,
  PDF, export CSV des factures) au-dessus des gardes D2, des contrats D3 (pagination, filtres, idempotence, ETag) et des
  ports de lecture D4. Aucune règle métier dans la route ; la Plateforme n'importe aucun module métier (R1/R2).
- Côté module : façade **additive** `vorpal/modules/ventes/api_facade.py` (`SalesApi`), qui traduit des types simples en objets
  du domaine et appelle les services existants. Un test de conformité compare `SalesApiPort` et `SalesApi`.
- Tests : `tests/plateforme/test_api_ventes.py` (31 fonctions de test) et matrice d'isolation `test_api_isolation.py`.
- À faire : typer les réponses OpenAPI avant E4 (voir « Points ouverts » en fin de fichier).
<!-- D5-END -->

<!-- D6-BEGIN -->
## D6 — Profil de l'entreprise et utilisateurs (code présent ; section ajoutée le 16/12/2026)

**État : code, tests et documentation présents dans le dépôt (vérifié le 16/12/2026) ; ADR-020 « accepté » ; validation écrite de Josh à consigner ici.**
Décision : `docs/adr/ADR-020.md` ; guide : `docs/api/D6_PROFIL_UTILISATEURS.md`.

- Routes : `api/routes/company.py` (profil, `PATCH` avec `If-Match`), `api/routes/users.py` (liste paginée, détail, création avec mot de
  passe temporaire rendu une seule fois, changement de rôle, désactivation, réactivation, réinitialisation), `api/routes/d6_support.py`.
  Droits : `plateforme.company` (profil) et `plateforme.users` (membres, rôles). Écritures protégées par CSRF.
- Données : `control/team.py` ; **migration 0005** (additive) : `entreprises.nif`, `rccm`, `adresse`, `version` ; script d'import du profil :
  `scripts/d6_import_company_profile.py`.
- Tests : `tests/plateforme/test_d6_users.py` (24 fonctions), `test_d6_company.py` (13), `d6_world.py`.
<!-- D6-END -->

<!-- D7-BEGIN -->
## D7 — Flux de changements (10/12/2026, validé par Josh)

**État : exécuté et validé en local (Kali, Python 3.14.8, PostgreSQL 16 docker), branche `feature/d7-flux-changements`.**
Décision : `docs/adr/ADR-021.md` (accepté) ; protocole client : `docs/api/D7_FLUX_CHANGEMENTS.md`.

- **Principe** : journal `plateforme_changes` par entreprise, alimenté par des **triggers SQL posés par la Plateforme** sur
  `ventes_{customers,payments,invoices,quotes,orders}` (liste dans `vorpal/plateforme/data/change_entities.json`), **dans la
  transaction métier** : rollback ⇒ rien ; panne du journal ⇒ écriture métier refusée. Aucun fichier Ventes, Core ou domaine modifié ;
  la Plateforme n'importe pas `vorpal.modules`.
- **Ordre** : `seq` = compteur sous verrou de la ligne `plateforme_changes_tete` (pas de séquence PostgreSQL). PostgreSQL : trigger de
  contrainte **différé** (ordre de `seq` = ordre de validation, pas d'interblocage avec les lignes métier) ; SQLite : trigger immédiat.
- **Route** : `GET /api/v1/changes?since=&limit=` (`vorpal/plateforme/api/changes.py`, montée par `create_secured_app`). Entrées =
  pointeurs (`seq, entity_type, id, op, version, updated_at, deleted_at, href`). Curseur `CursorCodec` lié à l'entreprise, aux types
  visibles et à la génération de purge. Droits par type (`ventes.view`) et module actif. Erreurs : 400 `invalid_cursor`, 403
  `permission_denied`, **410 `cursor_expired`** (`reason` : `horizon`, `scope_changed`, `ahead` ; `action: full_resync`), 503
  `changes_not_ready`.
- **Compactage** : `compact_changes` / `scripts/d7_compact_changes.py`. Dernière entrée de chaque entité conservée ; marqueurs de
  suppression gardés `VORPAL_CHANGES_TOMBSTONE_DAYS` jours (90 par défaut) puis purgés ; horizon + compteur de purges (un curseur n'est
  refusé que si une purge a eu lieu depuis son émission ET s'il est antérieur à l'horizon : une resynchronisation complète n'expire pas).
- **Schéma Plateforme version 2** (`audit/changes.py`, `audit/schema.py`). `TenantRuntime` **refuse** une base en retard
  (`tenant_schema_outdated`), **aucune migration implicite**. Bases existantes : `scripts/d7_migrate_tenants.py` (idempotent, reprenable,
  rapport par entreprise, code de sortie 1 si échec) ; le provisionnement pose le suivi des nouvelles entreprises.
- **Tests existants adaptés (4 lignes)** : `test_persistent_audit.py` et `test_provisioner.py` (version du schéma Plateforme = dernière
  version) ; `test_api_ventes.py` (`ventes_rows` exclut `/changes`). Aucun test supprimé ni affaibli.

### Résultats mesurés (Josh, 10/12/2026, `verify_d7.sh`)
- `ruff check .` propre ; `mypy vorpal` 0 erreur (242 fichiers) ; contrôle additif du Core OK ; `openapi.json` à jour (inchangé).
- Tests D7 : **189 réussis** (SQLite + PostgreSQL). Suite complète : **2697 réussis, 8 ignorés, 0 échec** (D6 : 2508).
- Premier passage (révision 1) : 12 échecs, traités — dont un défaut de conception du curseur après purge (corrigé, test de régression).

### À faire / limites
- **Exécuter `d7_migrate_tenants.py` de bout en bout sur de vraies bases** : sur la base de développement de Josh (`vorpal_dev` vide, aucune
  entreprise provisionnée) seule la chaîne clé maître → connexion → lecture de la table de contrôle a pu être exercée ; l'ouverture d'une base
  d'entreprise et la migration réelle ne l'ont pas été. Procédure : `--dry-run` d'abord, avec la clé `VORPAL_MASTER_KEY` d'origine.
- **Module activé après le provisionnement** ⇒ relancer `d7_migrate_tenants.py` (sinon 503 `changes_not_ready`).
- Planifier `d7_compact_changes.py` (rétention configurable).
- Le solde d'une facture (dérivé des allocations) ne fait pas apparaître la facture dans le flux : le paiement, lui, y figure.
- Couplage par noms de tables Ventes (contrôlé à l'installation) ; coût en écriture PostgreSQL (verrou de tête tenu le temps du commit) ;
  `TRUNCATE` non capté ; l'entrée du journal est écrite sous PostgreSQL à la validation (une panne du journal se voit au `COMMIT`).
- ADR-021 ajouté au registre `docs/adr/README.md`.
<!-- D7-END -->

<!-- E1-BEGIN -->
## E1 — Socle front (11/12/2026, à valider par Josh)

**État : livré ; code présent dans le dépôt (vérifié le 16/12/2026) ; validation écrite de Josh à consigner.** Décision : `docs/adr/ADR-022.md`. Rapport : `RAPPORT_E1.md` (dans la livraison).

- **`web/`** : Vite, React, TypeScript strict, Tailwind v4 (thème généré depuis `tokens.json`), React Router, TanStack
  Query, i18n FR/EN, client généré (`openapi-typescript` + `openapi-fetch`), page de vérification (aucun écran métier).
- **Commandes** (dans `web/`) : `npm ci` ; `npm run dev` (http://127.0.0.1:5173, API sur 8000 ou `VORPAL_API_URL`) ;
  `npm run typecheck|lint|test|build|repro` ; `npm run theme` ; `npm run api`.
- **Après un changement d'API** : `python web/tools/export_openapi_front.py` puis `cd web && npm run api`.
- **API en développement** : `uvicorn --factory vorpal.plateforme.api.app:create_app` (sondes seulement).
- **Dépendances épinglées** : react / react-dom 19.3.1, react-router 7.18.7, @tanstack/react-query 5.108.4,
  i18next 27.2.9, react-i18next 18.0.3, openapi-fetch 0.17.0, class-variance-authority 0.7.1, clsx 2.1.1,
  tailwind-merge 3.7.1, @radix-ui/react-slot 1.5.0 ; typescript 5.9.3, vite 8.3.8, @vitejs/plugin-react 6.3.0,
  tailwindcss et @tailwindcss/vite 4.3.5, openapi-typescript 7.13.0, vitest 5.1.2, jsdom 29.1.1,
  @testing-library/react 16.3.3 et dom 10.4.2, eslint 10.15.0, typescript-eslint 8.74.0 (liste complète :
  `web/package.json`). Node >= 22.13.
- **Avant E2** : un point d'entrée qui compose `create_secured_app` (base de contrôle, `TenantRuntime`, secrets).
- **Avant E4** : modèles de réponse OpenAPI côté Python (5 opérations sur 56 ont une réponse typée).
- **Restent** : logo SVG ; job CI front (`apply_e1.sh --with-ci`) ; `web/packages/offline-core` (P3b).
<!-- E1-END -->

<!-- E2-BEGIN -->
## E2 — Écrans d'authentification (12/12/2026, à valider par Josh)

**État : livré ; code présent dans le dépôt (vérifié le 16/12/2026) ; validation écrite de Josh à consigner.** Décisions : `docs/adr/ADR-023.md` (composition de l'API protégée, données de
développement) et `docs/adr/ADR-024.md` (session côté navigateur). Rapport : `RAPPORT_E2.md` (dans la livraison).

- **API protégée exécutable** : `uvicorn --factory vorpal.plateforme.api.bootstrap:create_app_from_environ`.
  Variables : `VORPAL_CONTROL_DATABASE_URL`, `VORPAL_ADMIN_DATABASE_URL`, `VORPAL_MASTER_KEY` (ou `_FILE`).
  Sans clé maître, refus de démarrer. G6 reprend cette fabrique.
- **Données de développement** : `python scripts/dev_seed.py --init-dev-database` (une fois, sur une base `*_dev` ou
  `*_e2e`), puis `python scripts/dev_seed.py` pour tout remettre à zéro. Mot de passe commun : voir le script ;
  comptes `<cas>@dev.vorpal.test`. Le script refuse une base sans le marqueur `vorpal:development`.
- **Écrans** (`web/src/features/auth/`) : `/connexion` (avec second facteur), `/mot-de-passe`, `/entreprise`, `/`
  (page provisoire, remplacée par la coquille E3). `/design` (page d'E1) n'existe qu'en développement.
- **Pour E3** : toute route authentifiée passe par `<RequireSession page="app" />` ; l'état de session est lu par
  `useSession()` ; `signOut`, `signOutLocally` et `completeSignIn` sont dans `session/actions.ts`.
- **Parcours navigateur** : `bash verify_e2.sh <dépôt>` (Docker, PostgreSQL 16 sur le port 55432). Hors Docker :
  `VORPAL_E2E_DATABASE_URL=postgresql://…/une_base_e2e`. Navigateur : `npx playwright install chromium` (dans `web/`).
- **Dépendance ajoutée** : `@playwright/test` 1.65.1 (développement seulement).
- **Reste** : enrôlement 2FA (P4), avertissement avant expiration (E3), pastille « hors ligne » (E5), job CI
  `e2e` (`apply_e2.sh --with-ci`), logo SVG.
<!-- E2-END -->
- **Lancer en développement** : voir `docs/DEVELOPPEMENT.md`.

<!-- E3-BEGIN -->
## E3 — Coquille applicative (14/12/2026, à valider par Josh)

**État : livré ; code présent dans le dépôt (vérifié le 16/12/2026) ; validation écrite de Josh à consigner.** Décisions : `docs/adr/ADR-025.md`. Rapport : `RAPPORT_E3.md` (dans la livraison).

- **Route serveur** : `GET /api/v1/navigation` (`vorpal/plateforme/api/routes/navigation.py`, calcul dans
  `vorpal/plateforme/navigation.py`). Modules qui tournent pour l'entreprise de la session ET dont l'utilisateur détient la
  permission `*.view` déclarée par le catalogue ; réponse `{entreprise, modules:[{id,label{fr,en},maturity,items[{route,label}]}]}`.
- **Coquille** (`web/src/app/shell/`) : barre latérale (tiroir sous 1024 px), barre supérieure (titre, entreprise,
  connexion, profil), contenu remonté à chaque changement d'entreprise.
- **Ajouter un écran** : une ligne dans `web/src/app/screens.tsx` (chemin, clé de titre `….title`, élément). La route et
  l'entrée de menu (si le catalogue la propose et que le rôle y a droit) apparaissent ensemble. Aucune autre déclaration.
- **Session** : `selectCompany` (changement d'entreprise) et `revalidateSession` (retour d'onglet) sont dans
  `web/src/features/auth/session/actions.ts`. Pas de sondage. `api.abortInFlight()` coupe les requêtes en vol.
- **Données de développement** : entreprise `gamma` (SANS Ventes) et comptes `coq-*` (un par parcours). Mêmes mots de passe.
- **Parcours navigateur** : `bash verify_e3.sh <dépôt>`. Tout fichier `e2e/*.spec.ts` doit se trier AVANT `zz-blocage.spec.ts`.
- **Dépendances ajoutées** : `@radix-ui/react-dropdown-menu` 2.2.1, `@radix-ui/react-dialog` 1.3.1 (exactes ; installées avec
  `--before` pour que les dépendances transitives aient aussi plus de 14 jours).
- **Reste** : tableau de bord (F3), écrans Ventes (E4), tableau de données (E7), PWA et hors ligne (E5), abonnement (C7),
  enrôlement 2FA (P4), avertissement avant expiration, découpage du bundle.
<!-- E3-END -->

<!-- AVANCEMENT-2026-12-16-BEGIN -->
<!-- G2-BEGIN -->
## G2 — File de tâches PostgreSQL sans Redis (16/12/2026, à valider par Josh)

Branche `feature/g2-file-de-taches`. ADR-027. Aucune route HTTP, aucun changement du Core, des modules, de `web/` ni d'une dépendance.

| Fichiers | Rôle |
|---|---|
| `control/migrations/versions/0006_file_de_taches.py`, `control/models.py` (ajouts) | Migration additive : colonnes de `taches` (`max_tentatives`, `verrou_par`, `verrou_jusqu_a`, `cle_dedoublonnage`, `termine_le`), index partiel unique des tâches actives, table `planifications`. `ck_taches_statut_valide` inchangée (`echouee` = définitif). Réversible SQLite et PostgreSQL. Tests de révision : `"0006"` |
| `jobs/queue.py` | `TaskQueue` : dépôt avec dédoublonnage, réservation portable (lecture + `UPDATE` conditionnel, `FOR UPDATE SKIP LOCKED` sur PostgreSQL), bail, fin, échec, relance, restitution, relance manuelle, statistiques, purge. Au moins une fois, jamais deux en parallèle |
| `jobs/scheduler.py` | Échéances (intervalle ou heure quotidienne UTC) : une tâche par échéance quel que soit le retard, pas de rafale, pas de doublon à deux planificateurs, retard et absorption tracés |
| `jobs/worker.py`, `jobs/context.py` | Boucle, pulsation du bail, arrêt propre, contrat des gestionnaires (`JobContext`, `HandlerRegistry`) |
| `jobs/handlers.py` | `idempotency.purge` (globale), `changes.compact` (par entreprise), `jobs.purge` (tâches terminées) ; planifications par défaut |
| `jobs/compose.py`, `jobs/__main__.py` | Composition propre (`bootstrap.py` intact) et CLI : `python -m vorpal.plateforme.jobs {run [--once], status, retry, enqueue}` |
| `settings.py` (ajout `JobsSettings`) | `VORPAL_JOBS_*` : bail 60 s, pulsation 20 s, 5 essais, relance 30 s à 1 h, rétention 7 j / 30 j, purge d'idempotence horaire, compactage 02:00 UTC |

**À retenir.** Le worker n'a pas de `TenantRuntime` : il ouvre un moteur d'entreprise à la fois, sans pool, pour rester sous le plafond de 40 connexions et la limite de 6 du rôle. Donc pas de tâche `reap_idle`. `idempotency.purge` agit sur la base de contrôle (une seule tâche) ; `changes.compact` appelle `compact_changes` sur la base de l'entreprise de la LIGNE de tâche (jamais du `payload`). Gestionnaires idempotents. Lancer : `python -m vorpal.plateforme.jobs run` (variables de `bootstrap` : `VORPAL_CONTROL_DATABASE_URL`, `VORPAL_ADMIN_DATABASE_URL`, clé maître).

**Tests** : `tests/plateforme/test_g2_*.py` (migration, file, planificateur, worker, gestionnaires, réglages ; SQLite et PostgreSQL), `test_g2_postgres.py` (concurrence réelle 8 workers x 80 tâches, course de 16 réservations, processus tué par `kill -9` puis reprise, planificateurs concurrents), `g2_helpers.py`, `g2_crash_worker.py`.

**Limites** : sérialisation des tâches d'une même entreprise entre plusieurs workers non garantie (un worker par défaut) ; pas de route d'administration ; un gestionnaire non coopératif va au bout de son exécution à l'arrêt ; `enqueue` en CLI ne dédoublonne pas.
<!-- G2-END -->

## Avancement au 16/12/2026 (vérifié sur le dépôt)

### Vérifications exécutées (Claude, Python 3.12.3, Node 22.23, **sans PostgreSQL**)
| Contrôle | Résultat |
|---|---|
| `ruff check .` | All checks passed |
| `mypy vorpal` | Success, 0 erreur, 245 fichiers |
| pytest `tests/core ventes dgi achats comptabilite integration` | 892 réussis, 127 ignorés |
| pytest `tests/plateforme` | 1184 réussis, 483 ignorés |
| **Total pytest** | **2076 réussis, 610 ignorés** (les ignorés sont les tests PostgreSQL) |
| `npx tsc -p tsconfig.app.json`, `eslint . --max-warnings 0`, `npm run build` | propres (bundle principal 589 kB, 186 kB gzip) |
| `npx vitest run` | 189 réussis, 13 fichiers |

Non exécutés : tests PostgreSQL, Playwright (`web/e2e`). **À remesurer par Josh** avec `VORPAL_TEST_DATABASE_URL` (dernière mesure
complète : 2697 réussis, 8 ignorés, le 10/12/2026, après D7 ; les tests E2/E3 ont été ajoutés depuis).

### État des briques (cahier v1.1)
- **Faites** (code et tests présents) : A2, A3, A4, B1 à B6, C1, C2, C3, D1 à D7, E0, E1, E2, E3, G1.
  - C1 est dans `vorpal/plateforme/catalog.py` (et non `tenancy/catalog.py`) ; E0 : le contrôle des contrastes est
    `test_contraste_de_chaque_paire` dans `tests/plateforme/test_design_tokens.py`.
- **Validation écrite de Josh à consigner** : D3, D5, D6, E1, E2, E3 (ADR-018 « à valider » ; ADR-023, 024, 025 « proposé »).
- **Partielle** : A1 (Odoo archivé, Ruff nettoyé ; les 17 fichiers `*.backup*` / `*.bak` restent en place : décision de Josh en attente).
- **En cours** : E7 (tableau de données façon Excel) ; rien dans le dépôt tant que la brique n'est pas livrée.
- **À faire** : B7 ; C4 à C7 ; E4 (attend E7), E5, E6 ; F1 à F4 ; G2 à G6 ; H1 à H4 ; I1 à I4 ; J1 à J6 ; I5 (P9, prérequis externes).

### Points ouverts consignés le 16/12/2026
- Poser le tag `core-v1.1` (A3) et activer la protection de branche `main` (A2).
- Valider ADR-001 à 013, 018 et 023 à 025.
- **Avant E4** : typer les réponses OpenAPI (`web/openapi/openapi.full.json` : 57 opérations ; 5 typées au 11/12 selon E1). `docs/api/openapi.json`
  ne contient que les sondes : à régénérer (`python scripts/export_openapi.py`) quand le routeur protégé y est composé.
- **2FA du propriétaire** : l'enrôlement n'est pas imposé (`must_enroll_2fa` seulement signalé) ; écran et limitation de session à prévoir avant tout pilote.
- **C4 absente** : `scripts/d7_migrate_tenants.py` n'a jamais été exécuté sur de vraies bases d'entreprise ; module activé après le provisionnement ⇒ le relancer.
- **Planifications en attente de G2** : purge de `cles_idempotence`, `scripts/d7_compact_changes.py`, `runtime.reap_idle()`.
- Front : découpage du bundle (E3), logo SVG (E1), avertissement avant expiration de session (E3), pastille « hors ligne » (E5).
- E7 : `@tanstack/react-table` et `@tanstack/react-virtual` ne sont pas dans `web/package.json` ; à ajouter en versions exactes, de plus de 14 jours, et à noter ici.
<!-- AVANCEMENT-2026-12-16-END -->

<!-- E7A-BEGIN -->
## E7a — Noyau de données du tableau (16/12/2026, à valider par Josh)

**État : livré et commité (99f8037, poussé sur origin).** Branche `feature/e7a-noyau-tableau`. Décision : `docs/adr/ADR-028.md`. Rapport : `RAPPORT_E7A.md`.

- **Découpage d'E7** (décision de Josh) : E7a noyau, E7b grille, E7c édition et collage, E7d colonnes, vues, export.
- **Code** : `web/src/components/data-table/` (`types.ts`, `core/`), TypeScript pur, aucune dépendance. Importer depuis
  `core/index.ts`. Aucun écran ne l'utilise encore.
- **Pour E7b** : ajouter `@tanstack/react-table` et `@tanstack/react-virtual` (versions exactes, plus de 14 jours) ;
  traduire les codes d'erreur ; `columnId` = nom du champ serveur ; envoyer les paramètres par `URLSearchParams` ;
  décider du tri par montant quand les devises sont mêlées ; le `ne` local retient les vides, pas le serveur.
- **Pour E7c** : `planPaste` ne modifie rien ; la règle sur les lignes invalides reste à décider.
<!-- E7A-END -->

<!-- E7A-COMPLEMENT-BEGIN -->
## E7a, complément du 18/12/2026 (à valider par Josh)

**État : livré et commité (d14087d, non poussé).** Même branche que E7a (`feature/e7a-noyau-tableau`). Décision : addendum « Complément du
18/12/2026 » dans `docs/adr/ADR-028.md`. Rapport : `RAPPORT_E7A_COMPLEMENT.md`.

- **Vecteurs partagés** : `docs/contrats/neutralisation_formules.json` (`{ nature, entree, attendu }`). Source unique
  pour la neutralisation des formules : E7d le lit, D8 lot B y branche son test Python (jamais de copie locale).
- **Règle unique = celle du serveur** : `neutralizeFormula` suit `neutralize_cell` (espaces de tête ignorés, `\n`
  déclencheur, idempotente). **Limite** : un texte réel `'=x` perd son apostrophe au collage (voir A-03).
- **Séparateur décimal en paramètre** : `amountForLanguage(canonical, language, separator?)`,
  `cellText(column, row, language, decimalSeparator?)`, `toTsv(rows, columns, language, { headers?, decimalSeparator? })`.
  La lecture (`parseAmount`) reste liée à la langue.
- **Plafonds de collage** : `MAX_PASTE_CELLS`, `MAX_PASTE_BYTES` (exportés par `core/index.ts`).
- **À décider par Josh** : 3 anciens tests encodent l'ancienne règle (`tsv-copy.test.ts`, `paste-plan.test.ts`) ;
  mise à jour proposée dans `patch/optional`, appliquée par `--avec-tests-a-jour`.
<!-- E7A-COMPLEMENT-END -->

<!-- E7B-BEGIN -->
## E7b — Grille du tableau (17/12/2026, à valider par Josh)

**État : livré et commité (44e85c8, non poussé).** Branche `feature/e7b-grille`. Décision : addendum à `docs/adr/ADR-028.md`. Rapport : `RAPPORT_E7B.md` (API publique de `DataTable` en section 4).

- **Code** : `web/src/components/data-table/` — `DataTable.tsx`, `index.ts`, `grid/` (en-tête, ligne, filtre, pied, aide, icônes, fonctions pures). Importer `DataTable` depuis `@/components/data-table`. Lecture seule ; le calcul (tri, filtre, totaux, requête) vient du noyau `core/` d'E7a, inchangé. Aucun écran ne l'utilise encore.
- **Dépendance ajoutée** : `@tanstack/react-virtual` 3.14.32 (publiée le 03/12/2026), avec `@tanstack/virtual-core` 3.19.17 (03/12/2026). Pas de `react-table`.
- **Modes** : `local` (la grille trie, filtre et totalise) ; `server` (rien n'est appliqué localement ; `onQueryChange` émet les paramètres D3 de `toListQuery`). En serveur, `serverFields` décide des colonnes triables et filtrables ; totaux marqués « lignes chargées » tant que `hasMore`.
- **Pour E4** : accumuler les pages, passer `cursor`/`hasMore`/`loading`/`onLoadMore`, recharger à la page 1 sur `onQueryChange`, fournir `serverFields` conforme à D3 ; donner une hauteur au composant ; `cell` pour les rendus propres (pilules d'état).
- **Pour E7c** : cellule active publique (`onActiveCellChange`, `data-cell="ligne:colonne"`, ligne −1 = en-tête, colonne −1 = case de sélection) ; la ligne active reste montée sous virtualisation. L'édition et le collage restent à faire.
- **Pour E7d** : la grille ne lit que le tableau `columns` des colonnes **affichées**, calculé en amont (masquer ou figer = passer un autre tableau, la navigation clavier, l'ARIA et les totaux suivent) ; colonnes à largeur fixe ou souple seulement ; aucune vue enregistrée ni export.
- **Points à décider** : exemption explicite de `style` dans `tests/design.test.ts` (A-05, la géométrie est posée par référence DOM) ; sens de « moins de 40 nœuds » (A-08) ; plage de filtre en mode serveur (A-14).
- **Mesures** : Vitest 35 fichiers / 460 tests, 0 échec (base E7a : 25 / 343). Bundle JS 596,96 kB (base 589,28), sans le virtualiseur tant qu'aucun écran n'importe le composant. Navigateur réel : non prouvé.
<!-- E7B-END -->

<!-- E7C-BEGIN -->
## E7c — Édition, plage, copier-coller (19/12/2026, à valider par Josh)

**État : livré dans `vorpal_e7c_delivery.zip`, non commité.** Branche `feature/e7c-edition-collage`. Décision : addendum `docs/adr/ADR-028-ADDENDUM-E7C.md`. Rapport : `RAPPORT_E7C.md` (API publique, arbitrages A-01…A-23). À fusionner AVANT E7d.

- **Code** : `web/src/components/data-table/edit/` (logique pure : `value`, `range`, `paste`, `commit`, `clipboard` ; état : `use-edit-grid.ts` ; vues : `CellEditor`, `EditStatus`, `PasteConfirm`). Fichiers existants touchés : `DataTable.tsx` (branchement, 10 zones), `grid/GridRow.tsx`, `grid/types.ts`, `grid/ShortcutsDialog.tsx`, `index.ts`, `i18n/locales/fr.ts` et `en.ts`. Noyau d'E7a, `src/api`, `src/app`, `openapi`, dépendances et tests existants : inchangés.
- **API publique ajoutée** : props de `DataTable` `onCommit(changes, signal)`, `editingDisabled`, `getRowVersion`, `confirmPasteAbove` (20 par défaut), `cellSelection` (par défaut : vrai si `onCommit`), `decimalSeparator` ; colonne `clearable` ; types `RowChange`, `RowOutcome`, `CommitOutcome`, `CommitHandler`, `EditCode`.
- **Pour E4 (liste des clients)** : passer `onCommit` qui fait UN PATCH par ligne (`If-Match` depuis `RowChange.version`, via `getRowVersion`), répond `ok` / `stale` (412) / `rejected` (422, message traduit par l'écran) / `network`, et met `rows` à jour AVANT de résoudre. Déclarer `editable: true` par colonne ; `clearable` reste faux (l'API ne sait pas effacer). Brancher `editingDisabled` sur l'état hors ligne. Premier test navigateur à faire ici (Ctrl+C / Ctrl+V).
- **Pour E7d** : colonnes masquées ou figées = un autre tableau `columns` ; la plage, la copie et le collage lisent ce tableau. Le CSV client réutilise `decimalSeparator`. `DataTable.tsx` : les ajouts d'E7c sont groupés (`useEditGrid`, `EditStatus`, `PasteConfirm`, 5 gestionnaires sur la grille, 4 props de `GridRow`) ; rebaser E7d dessus.
- **Points à décider / prouver** : Ctrl+C / Ctrl+V dans Firefox, Edge, Safari, collage depuis Excel, vue web du bureau (P8) ; la frappe directe ne peut pas commencer par `?` (aide).
- **Mesures** : Vitest 40 fichiers / 575 tests, 0 échec (base E7b : 35 / 461). Bundle JS 601,80 kB (base 596,96, soit les seuls textes : aucun écran n'importe encore le composant). Playwright : non exécuté.
<!-- E7C-END -->

<!-- E7D-BEGIN -->
## E7d — Colonnes, vues enregistrées, export (20/12/2026, à valider par Josh)

**État : livré dans `vorpal_e7d_delivery.zip`, non commité.** Branche `feature/e7d-colonnes-vues-export`. Décision : addendum `docs/adr/ADR-028-ADDENDUM-E7D.md`. Rapport : `RAPPORT_E7D.md` (arbitrages A-01…, API publique, ce qui reste à prouver). Clôt E7 (E7a à E7d).

- **Code** : `web/src/components/data-table/columns/` (`state.ts` pur : largeurs, masquage, figement, plan des colonnes affichées ; `remap.ts`, `hidden.ts`, `use-resize.ts`, `ColumnsMenu.tsx`), `views/` (`model.ts` et `validate.ts` purs ; `boot.ts`, `local-store.ts`, `ViewsMenu.tsx`), `export/` (`csv.ts`, `filename.ts` purs ; `download.ts`, `use-export.ts`, `ExportMenu.tsx`), `ManagedDataTable.tsx`. Fichiers existants touchés : `DataTable.tsx` (+77 −5), `grid/GridHeader.tsx`, `grid/GridRow.tsx`, `grid/types.ts`, `grid/ShortcutsDialog.tsx`, `grid/icons.tsx`, `index.ts`, `i18n/locales/fr.ts` et `en.ts` (clés ajoutées seulement).
- **API publique ajoutée** : composant `ManagedDataTable` (props de `DataTable` sauf `defaultSort`/`defaultFilters`/`onQueryChange` redéfinies, plus `columns` (déclarées, tableau STABLE, `hideable: false` pour une colonne non masquable), `tableId`, `scope: { entreprise, utilisateur } | null`, `store`, `onExport`, `exportFormats`, `exportName`, `maxViews`) ; types `ViewStore`, `SavedView`, `ViewsDocument`, `Retention`, `ExportRequest`, `ExportHandler`, `ExportOutcome` ; constantes `MAX_FROZEN_COLUMNS` (3), `MIN_RESIZE_WIDTH` (60), `MAX_RESIZE_WIDTH` (600), `MAX_VIEWS_PER_TABLE` (20) ; `createLocalViewStore`, `sessionViewStore`. `DataTable` : props facultatives `hiddenColumns`, `frozenOffsets`, `onColumnResize`.
- **Pour E4 (liste des clients)** : (1) **attendre le premier `onQueryChange`** avant la première requête (il porte la vue par défaut) ; (2) passer `scope` depuis la session (jamais depuis une saisie) ; (3) fournir `onExport(demande, signal)` qui traduit `colonnes`, `tri`, `filtres` en paramètres de l'endpoint (`GET /invoices/export.csv` n'accepte ni D3 ni tri) et renvoie `{ ok: true, file }` ou `{ ok: false, code }` ; `.xlsx` seulement quand D8 lot B existera ; (4) **à la déconnexion et à l'expiration de session**, appeler `sessionViewStore.clear({ entreprise, utilisateur })` (point ouvert, hors du composant) ; (5) déclarer `columns` en constante ou `useMemo`.
- **Pour D8 lot B** : l'endpoint `.xlsx` reçoit la même demande ; le composant n'a aucune URL.
- **Points à décider / prouver** : ouverture du CSV client dans Excel ; mesure 10 000 lignes et redimensionnement en navigateur réel (Playwright **non exécuté** : aucun écran d'E4 fusionné) ; focus quand le navigateur retire la cellule active ; Ctrl + Maj + flèches dans Firefox, Edge, Safari ; test d'un `sessionStorage` désactivé par stratégie d'entreprise.
- **Mesures** : Vitest 51 fichiers / 781 tests, 0 échec (base E7c : 40 / 575). Bundle JS 608,95 kB (base 601,80 : les seuls textes FR/EN, aucun écran n'importe encore le composant). `tsc`, `eslint --max-warnings 0`, `theme:check`, `api:check`, build reproductible OK. Aucune dépendance ajoutée.
<!-- E7D-END -->

<!-- D8A-BEGIN -->
### D8 lot A — contrats de réponse de l'API (ADR-029)

- **Fait** : 45 opérations JSON typées (modèles stricts dans `vorpal/plateforme/api/schemas/`), 3 opérations sans corps
  et 3 fichiers (2 PDF, 1 CSV) déclarés ; au total les 57 opérations de `openapi.full.json` ont un contrat précis.
  Codes 400, 409, 412, 428 déclarés là où D5/D6/D7 les documentent. `openapi.full.json` et `schema.d.ts` régénérés.
- **Aucun comportement modifié** : seuls les décorateurs de `modules/ventes.py`, `routes/users.py`, `routes/company.py`
  et `changes.py` changent. Parcours de 77 requêtes rejoué avant/après : statuts, en-têtes et corps identiques.
- **Tests** : `tests/plateforme/test_d8_response_contracts.py` (30) et parcours `tests/plateforme/d8_flow.py`.
  Guide : `docs/api/CONTRATS_REPONSE.md`.
- **Résultats chez Josh (19/12/2026, `verify_d8a.log`)** : `VERIFY D8-A : TOUT EST VERT`. pytest complet avec
  PostgreSQL 16 jetable : **2965 réussis, 8 ignorés** (mesures de performance optionnelles et tests PostgreSQL de
  concurrence ciblés, non liés au lot A) ; ruff, mypy strict, tests d'architecture (7), Core protégé additif
  (`--base core-v1`), `export_openapi_front.py --check`, `api:check`, typecheck, lint : verts ; Vitest **575 réussis**
  (40 fichiers) ; build, `theme:check` et build reproductible (11 fichiers identiques) verts ; `web/src` hors
  `schema.d.ts` inchangé.
- **À retenir** : jamais `response_model` ; le chiffre « 5 sur 56 » (11/12) est périmé (6 sur 57 avant D8, 57 sur 57 après).
- **Pour E4 et E7d** : le client généré est précis (`CustomerOut`, `InvoiceViewOut`, `*Page`...) ; `ETag` et `Location`
  sont documentés ; `export.csv` et les PDF sont déclarés comme fichiers.
- **Statut** : lot A prouvé, y compris les tests de contrat sur PostgreSQL. Lot B livré : voir le bloc D8B ci-dessous.
<!-- D8A-END -->

<!-- D8B-BEGIN -->
### D8 lot B — export `.xlsx` des factures (ADR-030)

- **Fait** : `GET /api/v1/invoices/export.xlsx` (58 opérations dans `openapi.full.json`). Mêmes droits, paramètres et
  14 colonnes que `export.csv`. Fabricant sans règle métier : `vorpal/plateforme/exports/xlsx.py` ; colonnes et relecture
  du CSV de la façade Ventes : `exports/invoices.py`. Aucun fichier de `vorpal/core` ni de `vorpal/modules` modifié.
  Guide : `docs/api/D8_EXPORT_XLSX.md`.
- **Règles** : texte au type FORCÉ (jamais de formule, prouvé sur le XML) ; neutralisation du CSV appliquée UNE fois, côté
  module ; montants en nombres si exacts (15 chiffres significatifs), sinon texte exact ; dates typées ; CR -> LF et
  caractères de contrôle retirés ; écriture seule. Erreurs : 503 `xlsx_unavailable` (extra absent), 422 `xlsx_too_large`.
- **Plafond effectif = celui de Ventes** (`EXPORT_MAX_ROWS` = **5000**, partagé avec `export.csv`) ; le fabricant garde
  son propre plafond de 50 000. Monter le plafond demande de toucher un module : décision de Josh.
- **Dépendances** (règle spec 00) : `openpyxl` **3.1.5** (MIT, bornes `>=3.1.5,<3.2`) avec `et-xmlfile` 2.0.0 (MIT) ;
  `types-openpyxl` 3.1.5.20261216 en `dev` (non épinglé, comme `types-reportlab`). Extra `xlsx`, repris dans `plateforme` et
  `dev`. Importée à la demande : l'API démarre sans elle.
- **Tests** : `tests/plateforme/test_d8b_export_xlsx.py` (49 exécutés + 15 variantes PostgreSQL) ; l'opération est ajoutée à
  `FILES` du test de contrat et au parcours `d8_flow.py`. Vecteurs partagés : `docs/contrats/neutralisation_formules.json`.
- **Pas d'audit** : `export.csv` n'audite rien, `export.xlsx` non plus (à traiter avec l'audit de tous les exports).
- **Non vérifié** : l'ouverture dans Excel (aucun Excel disponible côté Claude).
- **Résultats chez Josh (`verify_d8b.log`)** : `VERIFY D8-B : TOUT EST VERT`.
  pytest complet : 3029 passed, 8 skipped in 2028.12s (0:33:48).
  Vitest : 575 réussis.
  Mesure du fabricant : lignes : 5000 ; durée (sans tracemalloc) : 2.02 s ; taille du fichier : 0.33 Mio ; lignes : 50000 ; durée (sans tracemalloc) : 19.28 s ; taille du fichier : 3.21 Mio.
- **Pour E7d** : le bouton « Exporter .xlsx » peut appeler cette route ; le client généré porte `export_invoices_xlsx_*`.
- **Statut** : lot B livré, non commité. D8 est complet après validation de Josh.
<!-- D8B-END -->

<!-- E4A-BEGIN -->
## E4a — routes additives et couche de données front (ADR-031)

- État : livré et validé (verify_e4a.sh vert, PostgreSQL compris). Aucun écran ; `SCREENS` inchangé.
- Chiffres : pytest 3256 réussis et 8 ignorés ; mypy 278 fichiers ; Vitest 806 tests dans 55 fichiers.
- Pour le lot suivant : `web/src/features/ventes/index.ts` ; contrat en section h de `RAPPORT_E4a.md`.
  À faire en E4b : `testTimeout` 15 000 ms ; `sessionViewStore.clear` à la déconnexion (C-12).
<!-- E4A-END -->

<!-- H1-BEGIN -->
## H1 — lecture sécurisée .xlsx, .xlsm, .csv (ADR-036)

- **Fait** : `vorpal/plateforme/imports/` (bibliothèque pure) et `POST /api/v1/imports/inspect`. Aucune écriture,
  aucune migration, aucun fichier de `vorpal/core` ni de `vorpal/modules` touché.
- **Dépendances** : `defusedxml==0.7.1`, `python-multipart==0.0.36` (écart à la règle des 14 jours : voir ADR-036).
- **Pour H2** : `read_file(data, filename, keep_rows=None)` ; contrat dans `RAPPORT_H1.md`.
- **Reste** : écran d'import (H2 et suivants) ; limitation de débit ; essai avec de vrais fichiers Excel.
- **Statut** : à valider par `verify_h1.sh`, non commité.
<!-- H1-END -->

<!-- E4B-BEGIN -->
## E4b : écrans Clients et Paiements

État : livré, à valider par `verify_e4b.sh`. Routes `/ventes/clients` et `/ventes/paiements` ajoutées à `SCREENS`. Aucun changement côté serveur.

Chiffres mesurés (copie reconstituée à partir d'extraits, tableau remplacé par un substitut) : 22 tests E4b réussis dans 3 fichiers ; `tests/ventes` et `i18n.test.ts` : 52 réussis dans 8 fichiers. Suite complète, build et Python : non mesurés.

### Pour le lot suivant (E4c, E4d)
- `features/ventes/paths.ts` : `VENTES_PATHS` (factures et impayés déjà définis).
- `components/CustomerCombobox`, `components/FormDialog`, `components/fields` (`TextField`, `SelectField`), `hooks/useIntent`, `hooks/useDebounced`.
- Modèle d'`onCommit` : `customers/commit.ts` (cache à jour avant la résolution).
- Toute nouvelle branche `ventes.<écran>` doit être ajoutée à l'`Exclude` de `VentesTextKey` (`components/ListStates.tsx`).
- ADR : `docs/adr/ADR-031-ADDENDUM-E4b.md`.
<!-- E4B-END -->

<!-- G5-BEGIN -->
## G5 — Observabilité (à valider par Josh)
Journaux JSON, `/metrics` (jeton `VORPAL_METRICS_TOKEN`), `scripts/g5_status.py`. Dépendance : `prometheus-client==0.22.1`. Voir `docs/OBSERVABILITE.md`, ADR-035.
<!-- G5-END -->

<!-- C4-BEGIN -->
## C4 — Migrations multi-entreprises (23/12/2026, à valider par Josh)

**État : livré dans `vorpal_c4_delivery.zip`, non commité.** Branche `feature/c4-migrations`. Décision : `docs/adr/ADR-026.md`. Rapport : `RAPPORT_C4.md`.

- Commandes : `python -m vorpal.plateforme.tenancy.migrator status | migrate-tenants --sauvegarde-confirmee | maintenance off --tenant SLUG`.
- Migration de contrôle **0007** (`tenant_migrations`, `entreprises.maintenance`) : à appliquer AVANT de redémarrer l'API.
- Ordre de déploiement : arrêter API et worker, mettre à jour la base de contrôle, `migrate-tenants`, redémarrer.
- Reste : sauvegarde obligatoire avant migration (G3) ; traduction front du code d'erreur `maintenance`.
<!-- C4-END -->

<!-- B7-BEGIN -->
## B7 — Séparation des tâches (23/12/2026, à valider par Josh)

**État : livré dans `vorpal_b7_delivery.zip`, non commité.** Branche `feature/b7-separation-taches`. Décision : `docs/adr/ADR-032.md`. Rapport : `RAPPORT_B7.md`.

- Politiques par entreprise (désactivées par défaut) et demandes à usage unique : `/api/v1/approval-policies`, `/api/v1/approvals`.
- Migration de contrôle **0008** : à appliquer avant de redémarrer l'API.
- **I1 devra entourer son approbation d'achat de `approval_guard` / `ApprovalService.check` (`achats.approve`).**
- Reste : écrans front des politiques et des demandes, traduction des nouveaux codes d'erreur.
<!-- B7-END -->

<!-- C5-BEGIN -->
## C5 — Accès de support (ADR-034)

- **Fait** (serveur et exploitation, aucun écran) : migration `0009`, `security/support.py`, contrôle dans la garde
  commune, `GET /support`, `PUT /support/switch`, `POST` et `DELETE /support/grants`, `scripts/c5_support.py`,
  octroi d'ouverture au provisionnement (`VORPAL_SUPPORT_OPERATOR`).
- **C4 et B7** : la migration de C5 (`0009`) suit la `0007` (C4) et la `0008` (B7). La maintenance s’applique aussi au support.
- **Approbations (B7)** : le support ne peut ni modifier les politiques, ni demander ou approuver.
- **Mise en service** : `python scripts/c5_support.py ajouter <courriel>` AVANT de provisionner, puis définir
  `VORPAL_SUPPORT_OPERATOR`. Les entreprises déjà ouvertes n'ont aucun octroi.
- **À décider** : import pendant les 7 premiers jours (octroi initial en lecture seule) ; révocation par le
  propriétaire pendant la grâce d'abonnement.
- **Reste** : écrans de support.
<!-- C5-END -->

<!-- E4C-BEGIN -->
## E4c : écrans Factures et Impayés

État : livré et vérifié le 24/12/2026 (front relancé après correctif de lint). Routes `/ventes/factures` et `/ventes/impayes` ajoutées à `SCREENS`. Aucun changement serveur, aucune dépendance.

Exécuté par Claude : syntaxe TypeScript, détecteur de chaînes en dur, parité i18n Ventes, fonction d'export. Non exécuté : tsc complet, ESLint, Vitest, build, Python.

### Pour E4d
- `invoices/InvoiceDetail` : `{ invoiceId, onClose, onChanged, onDeleted }`.
- Réutilisables : `invoices/InvoiceLines` (`lines`), `invoices/InvoiceTotals` (`view`), `invoices/refresh.ts` (`invalidateInvoiceData`, `invoiceDetailKey`), `invoices/useSummaryState`.
- Formulaire : bouton dans `ScreenHeader actions` d'`InvoicesScreen` ; après création, `reload()` puis `setOpenId(id)`.
- ADR : `docs/adr/ADR-031-ADDENDUM-E4c.md`.
### À FAIRE avant la clôture d'E4 (limites connues d'E4c)
- [ ] **Totaux des factures non comptables** (`/ventes/factures`). Le pied additionne les lignes chargées : avoirs (montant positif), brouillons et annulées compris. Ce n'est ni un chiffre d'affaires ni un encours.
  - Décision de Josh attendue : quelles factures compter, et les avoirs sont-ils déduits ?
  - Ensuite : le serveur calcule les totaux par devise sur toute la liste filtrée (route additive), le front les affiche sans calcul (R4). Retirer alors la note `ventes.invoices.totalsNote`.
- [ ] Autres limites : `RAPPORT_E4c.md`, section g (tests manquants, vues enregistrées, retard à la date du jour dans le détail).
<!-- E4C-END -->

<!-- E4D-BEGIN -->
## E4d : formulaire de facture et parcours J1

État : livré, **jalon J1 prêt à valider** par `verify_e4d.sh`. Brique E4 : a, b, c, d livrés. ADR-031 et addendums : proposés.

Mesuré par Claude (copie du dépôt) : Vitest 864 tests ; Playwright 39 parcours (dont 7 J1) ; pytest ciblé 143 ; paquet principal 832 kB avant, 634 kB après.

- [ ] Avant de clore E4 : décider des totaux de factures (voir le bloc E4C).
- [ ] Le paquet principal dépasse encore le seuil Vite par défaut (500 kB) ; `chunkSizeWarningLimit` reste à 650.
- Le bloc C7 est absent de ce fichier (signalé, non réécrit).
- Rapport : `RAPPORT_E4d.md`.
<!-- E4D-END -->

<!-- E5-BEGIN -->
## E5 : PWA installable (statut : à valider)

- Code : web/pwa/ (worker), web/src/pwa/ (installation, bandeaux). ADR-037, docs/deploiement-pwa.md.
- Aucune dépendance ajoutée. Aucun changement serveur.
- [ ] Exécuter verify_e5.sh (Vitest, lint, build, Playwright non exécutés par Claude).
- [ ] Essai manuel d'installation (RAPPORT_E5.md).
- [x] Icône : monogramme « VA » fourni.
<!-- E5-END -->

<!-- E6-BEGIN -->
## E6 : design system et accessibilité (statut : à valider)

- Composants : web/src/components/ui/. Galerie : /design (développement). ADR-038.
- [ ] verify_e6.sh vert, captures de web/e2e/design/__captures__/ regardées puis commitées.
- Sans traduction (signalé) : approval_required, self_approval_forbidden, maintenance.
<!-- E6-END -->

<!-- G3-BEGIN -->
## G3 : sauvegardes chiffrées (statut : à valider)

- Code : `vorpal/plateforme/backup/`, `scripts/g3_backup.py`. Tâche G2 `backup.company` (01:00 UTC). ADR-040.
- Aucune migration de contrôle, aucune dépendance Python. Prérequis hôte : `pg_dump` 16 ou plus.
- G4 : lire par `BackupService.open_backup(id)`, verrouiller par `BackupService.lock(entreprise_id)`. Les comptages sont dans le manifeste.
- C6 : « sauvegarde vérifiée » = statut `verifiee`, posé par G4 seulement.
- [ ] Choisir le stockage hors serveur, le monter sur `VORPAL_BACKUP_OFFSITE_DIR`, y créer une fois `.vorpal-hors-serveur`. Conserver la clé maître hors du serveur.
- [ ] Non livré : export téléchargeable par l'entreprise (route et écran), stockage objet natif.
<!-- G3-END -->

<!-- G4-BEGIN -->
## G4 : restauration vérifiée (statut : à valider)

- Code : `vorpal/plateforme/backup/{restore,checks,verification}.py`, `scripts/g4_restore.py`, `scripts/pg16_docker/`. ADR-041. Procédure : `docs/RESTAURATION.md`.
- Aucune migration de contrôle, aucune dépendance Python. Job CI `restauration`.
- Tâche G2 `backup.verify` (03:00 UTC) : redémarrer le worker après déploiement.
- C6 : `verifiee` est posé par `RestoreService.verify` seulement.
- [ ] Faire une restauration d'essai sur le vrai serveur avec la vraie clé maître.
- [ ] Sauvegarder la base de contrôle (non couverte par G3 ni G4).
- [ ] Route et écran de restauration : volontairement absents.
<!-- G4-END -->

<!-- J1-BEGIN -->
## J1 : lecture hors ligne (statut : à valider)

- Code : `web/packages/offline-core` (pur, R8), `web/src/offline`. ADR-039, `docs/RAPPORT_J1.md`.
- Listes Clients, Factures, Paiements, Impayés déjà consultées : 500 lignes, 12 h, lecture seule. Aucun changement d'API.
- Parcours : `npm run build && npm run e2e:j1` (API simulée).
- J2 (écriture hors ligne) : réutiliser `LocalStore` ; un changement de schéma vide le cache.
- [ ] Essai manuel contre le vrai serveur (voir le rapport). [ ] Fusionner les deux bandeaux hors ligne.
<!-- J1-END -->

<!-- G6-BEGIN -->
## G6 : packaging et déploiement VPS (statut : à valider)

- Code : `deploy/`, `scripts/g6_{entreprise,migrer,mesure}.py`, `docs/INSTALLATION.md`, ADR-042. Job CI `deploiement`.
- Deux corrections hors `deploy/` : `tenancy/strategy.py` (`ensure_role`) et `backup/restore.py` (processus terminés).
- L'administrateur de production n'est plus superutilisateur (remplace le prérequis noté dans ADR-041).
- Aucune migration de contrôle. Toute nouvelle dépendance Python : régénérer `deploy/requirements.lock`.
- [ ] Installer sur le vrai VPS (certificat public, redémarrage de la machine, copie hors serveur réelle).
- [ ] Mesurer la mémoire (`deploy/mesure.sh`) et confirmer ou revoir le choix de Docker Compose.
- [ ] Répéter à blanc la reprise sur serveur neuf (INSTALLATION.md, §7).
- [ ] P4 : écran d'activation de la 2FA (aujourd'hui en ligne de commande).
<!-- G6-END -->

<!-- F1-BEGIN -->
## F1 — Cadre de projection (à valider par Josh)
Branche `feature/f1-cadre-projection`. `docs/adr/ADR-044.md`, `RAPPORT_F1.md`. Source : journal D7 ; schéma Plateforme **3**, migration de contrôle **0010** (à appliquer avant de redémarrer, puis `migrate-tenants`).
`default_projectors()` est vide : F2 y injecte le projecteur Ventes (paiement : `links` vers les factures imputées ; créances agrégées par échéance).
<!-- F1-END -->

<!-- H2-BEGIN -->
## H2 — modèles et correspondance (ADR-045)

- **Fait** : modèles `.xlsx` FR/EN clients, fournisseurs, articles ; correspondance des colonnes proposée et
  modifiable ; trois routes sous `/api/v1/imports`. Aucune écriture.
- **Pour H3** : `imports/mapping.propose` ; lire la première feuille seulement. **Pour H4** : exiger le droit de
  création du module en plus de `plateforme.import`.
- **Reste** : écran d'import ; essai des modèles dans Excel ou LibreOffice.
- **Statut** : à valider par `verify_h2.sh`, non commité. Détail : `RAPPORT_H2.md`.
<!-- H2-END -->

<!-- J2-BEGIN -->
## J2 : file d'écriture hors ligne (statut : à valider)

- Code : `web/packages/offline-core/src/queue.ts`, `web/src/offline/queue`. ADR-043, `docs/RAPPORT_J2.md`.
- Trois opérations (client, paiement, brouillon). Aucun changement serveur.
- [ ] `verify_j2.sh` : typage, lint, Vitest, build, pytest et Playwright NON exécutés par Claude.
- [ ] Essai manuel ; avis d'un comptable sur la numérotation ; J3 : écran des opérations « à revoir ».
<!-- J2-END -->

<!-- I3-BEGIN -->
## I3 — Comptabilité native connectée (26/12/2026, à valider par Josh)

**État : livré dans `vorpal_i3_delivery.zip`, non commité.** Branche `feature/i3-comptabilite`. Décision : `docs/adr/ADR-046.md`. Rapport : `RAPPORT_I3.md`.

- Routes `/api/v1/accounting/*` ; écrans `/comptabilite/{ecritures,etats,parametrage}`.
- **Avant le 1er janvier : créer l'exercice suivant** (Paramétrage comptable), sinon toute écriture datée de la nouvelle année est refusée.
- Reste : validation OHADA par un comptable ; séparation des tâches (B7) sur les écritures ; Achats et Paie ; clôture non protégée contre une saisie simultanée.
<!-- I3-END -->
<!-- C6-BEGIN -->
## C6 : cycle de vie d'une entreprise (statut : à valider)
- Code : `tenancy/{lifecycle,lifecycle_rules}.py`, `scripts/c6_lifecycle.py`, ADR-048. Aucune migration.
- Écrit mais NON exécuté par Claude (SQLAlchemy et PostgreSQL absents), sauf les règles pures.
- [ ] pytest tests/plateforme/test_c6_lifecycle.py, ruff, mypy. [ ] Essai réel sur une entreprise jetable (PostgreSQL 16).
<!-- C6-END -->

<!-- J3-BEGIN -->
## J3 : conflits et historique (statut : à valider)
- Journal dans la file J2, écran `/synchronisation`, correction et renvoi (ADR-047). Reste : voir `RAPPORT_J3.md`.
- [ ] Essai manuel avec conflit réel ; parcours Playwright J3 et ADR non écrits.
<!-- J3-END -->

<!-- F2-BEGIN -->
## F2 : agrégats Ventes (statut : à valider)

- Code : `vorpal/plateforme/dashboard/aggregates.py`, `vorpal/modules/ventes/{ports,adapters/persistence}/aggregates.py`. ADR-049, `RAPPORT_F2.md`.
- Pour F3 : `daily_totals`, `receivables_aging` ; CA net = CA − avoirs ; jamais d'addition entre devises.
- Pour F4 : comparer à `InvoiceQueryService` (voir `test_f2_aggregates.py`).
- [ ] Reconstruction lente (101 s pour 10 000 factures sur la machine de test).
- [ ] Écriture comptable CDF en échec sans taux de change (hors F2).
<!-- F2-END -->
<!-- H3-BEGIN -->
## H3 — validation et aperçu d'un import (ADR-052, à valider par Josh)

- **Fait** : zone d'attente par entreprise, validation, doublons, modes « ajouter seulement » / « mettre à jour »,
  différences, rapport CSV, annulation, expiration, purge G2. Six routes sous `/api/v1/imports/batches`. Aucune
  écriture métier, aucun écran.
- **Déploiement** : version 4 du schéma `plateforme` dans les bases d'entreprise. Arrêter API et worker,
  `python -m vorpal.plateforme.tenancy.migrator migrate-tenants --sauvegarde-confirmee`, puis redémarrer.
  Sans cela, les entreprises existantes sont refusées.
- **Pour H4** : contrat dans ADR-052 ; `donnees` de chaque ligne, empreinte à revérifier, droit de création.
- **Reste** : écran ; essai avec de vrais fichiers Excel.
- **Statut** : à valider par `verify_h3.sh`, non commité. Détail : `RAPPORT_H3.md`.
<!-- H3-END -->

<!-- F3-BEGIN -->
## F3 : API et widgets du tableau de bord (statut : à valider)

- Route `GET /api/v1/dashboard` (`api/routes/dashboard.py`, `dashboard/summary.py`), écran : `web/src/features/dashboard/` sur l'Accueil. ADR-050, `RAPPORT_F3.md`.
- Pour F4 : comparer la réponse de la route à `InvoiceQueryService` ; aucune mention « réconcilié » à l'écran avant cela.
- [ ] `ventes-j1` « J1 nominal » (PDF vide) échoue sur la machine de développement, avec et sans F3 : à vérifier en CI.
<!-- F3-END -->

<!-- F4-BEGIN -->
## F4 — réconciliation des agrégats (ADR-051, à valider par Josh)

- **Fait** : tâche nocturne `dashboard.reconcile` (04:00 UTC) : tout l'historique comparé à un recalcul
  indépendant (`ventes/adapters/persistence/control_totals.py`), reconstruction, vérification, alerte.
- **Déploiement** : migration de contrôle **0011** (`alembic upgrade head` habituel), puis redémarrer API et worker.
  Jusqu'au premier contrôle, les entreprises de plus de 36 h sont signalées « sans contrôle ».
- **Alertes** : `g5_status.py --watch` (ligne `reconciliation`) ; métriques `vorpal_reconcile_*`.
- **Si la définition d'un indicateur change** (F2), changer aussi `control_totals.py`, sinon alerte.
- Détail : `RAPPORT_F4.md`.
<!-- F4-END -->
<!-- J3b-BEGIN -->
## J3b : conflits et historique, complément (statut : partiel, à valider)
- `/synchronisation` : saisie à côté de l'état du serveur, correction sûre, libellés lisibles (ADR-047 amendé). Voir `RAPPORT_J3b.md`.
- [ ] Définir J1b et ajouter son parcours hors ligne complet ; essai manuel avec conflit réel.
- [ ] Décider : le serveur doit-il refuser un brouillon ou un paiement pour un client désactivé ?
<!-- J3b-END -->

<!-- J4-BEGIN -->
## J4 : coque bureau (statut : partielle, à valider)

- Code : `desktop/`, `web/src/desktop/`. ADR-057, `RAPPORT_J4.md`, `desktop/README.md`.
- [ ] `verify_j4.sh`. [ ] Workflow `desktop` : installeur Windows à essayer. [ ] Suite Playwright avec API réelle.
- J5 : la base est dans `desktop/src-tauri/src/db.rs`. J6 : signature et mises à jour.
<!-- J4-END -->

<!-- H4-BEGIN -->
## H4 : partie 3 (écran d'import), à valider par Josh

**État : écran livré dans `vorpal_h4_partie3.zip`, non commité.** Branche `feature/h4-ecran`, base `origin/main` (`1580887`). Détails : `RAPPORT_H4.md`, `docs/adr/ADR-053.md`.

- Après fusion : reconstruire le web ; l'API et le worker ne changent pas. Le worker doit tourner pour qu'un import s'exécute.
- Si la migration de la partie 2 n'a pas été faite : `python scripts/d7_migrate_tenants.py`, puis redémarrer l'API et le worker.
- A_VALIDER : suivi automatique d'un import (exception à l'ADR-025) ; durée de conservation des lots exécutés.
<!-- H4-END -->

<!-- I4-BEGIN -->
## I4 — Statut DGI en simulateur (29/12/2026, à valider par Josh)

**État : livré dans `vorpal_i4_delivery.zip`, non commité.** Branche `feature/i4-statut-dgi`. Décision : `docs/adr/ADR-056.md`. Rapport : `RAPPORT_I4.md`.

- Routes `/api/v1/dgi/*` ; écran `/dgi/certification`. Aucun événement publié, rien n'est envoyé à la DGI.
- I4 se fusionne avant H4. Activation manuelle, entreprise par entreprise : `python scripts/i4_activer_dgi.py <slug>`, puis redémarrer l'API.
- Reste : DGI réelle (I5), reprise automatique, correspondance des taxes A_VALIDER.
<!-- I4-END -->

 main
 main
<!-- I1-BEGIN -->
## I1 : Achats (statut : partielle, à valider)

- API `/api/v1/purchases/*`, écrans `/achats/*`, facture fournisseur, agrégat `achats.dettes`. ADR-054, `RAPPORT_I1.md`.
- **Au déploiement** : lancer la migration des bases d'entreprise (table `achats_supplier_invoices`, flux de changements).
- Stock : créer l'article et l'entrepôt `MAIN` avant la réception, sinon aucun mouvement (non affiché). [ ] Frais d'approche et import de facture non exposés. [ ] Tableaux E7.
<!-- I1-END -->

<!-- J6-BEGIN -->
## J6 : licence et mises à jour du bureau (statut : partielle, à valider)

- Code : `vorpal/plateforme/{tenancy,api/routes}/licence.py`, `desktop/src-tauri/src/{licence,update}.rs`, `web/src/desktop/`. ADR-059, `RAPPORT_J6.md`.
- [ ] `verify_j6.sh`. [ ] Créer les clés (`desktop/README.md`). [ ] Installeur Windows et mise à jour réelle.
- J5 : appeler `licence::sync` avant et après la synchronisation.
<!-- J6-END -->

<!-- J5-BEGIN -->
## J5 : moteur de synchronisation (statut : partielle, à valider)

- Code : `web/packages/offline-core/src/{sync,cache,integrity}.ts`, `web/src/offline/service.ts`. ADR-058, `RAPPORT_J5.md`.
- [ ] Stock par mouvements : attend I2. [ ] `verify_j5.sh`, PostgreSQL, Playwright, essai réel à deux postes.
<!-- J5-END -->

<!-- I2-BEGIN -->
## I2 — Stock : mouvements, inventaire, alertes (à valider par Josh)

- Branche `feature/i2-stock`. ADR-055, `RAPPORT_I2.md`. Routes `/api/v1/stock/*`, écrans `/stock/*`.
- [ ] `verify_i2.sh`. [ ] CI de la branche (dont `ventes-j1`, en échec dans l'environnement de livraison).
- Reste : stock hors ligne (J5), réceptions d'achats (I1), valorisation comptable, widget du tableau de bord.
<!-- I2-END -->

<!-- J6B-BEGIN -->
## J6b : complément licence et mises à jour (statut : partielle)

- Révocation d'un poste par l'administrateur, essai de licence contre un vrai serveur, clippy. ADR-059, `RAPPORT_J6B.md`.
- [ ] Workflow `desktop` au vert et installeur. [ ] Mise à jour réelle 0.1.0 → 0.2.0 sous Windows. [ ] Clés.
<!-- J6B-END -->

<!-- S1-BEGIN -->
## Corrections, session 1 sur 3 (statut : à valider)

- Poste révoqué refusé par le serveur (ADR-059 amendé) ; réception d'achat bloquée sans article, devise ou entrepôt, services non stockés, TVA au choix (ADR-054 amendé) ; client désactivé refusé dès le brouillon.
- Migrations : contrôle `0012` (`python scripts/g6_migrer.py`) ; Achats schéma 3 (à l'ouverture de l'entreprise). Bureau à reconstruire.
- [ ] `verify_session1.sh`. [ ] CI et workflow `desktop`. [ ] Playwright. [ ] Essai réel d'un poste révoqué. [ ] Comptable : choix de TVA.
<!-- S1-END -->

## Session 2 — Trésorerie (02/01/2027, à valider par Josh)

Module `vorpal/modules/tresorerie`, routes `/api/v1/treasury`, écrans `web/src/features/tresorerie`, ADR-060,
`RAPPORT_SESSION2.md`. Entreprise existante : `python scripts/t1_activer_tresorerie.py <slug>` puis redémarrer.
Tests : `tests/plateforme/test_t1_tresorerie.py`, `web/tests/tresorerie.test.tsx`. `VORPAL_TEST_DATABASE_URL`
s'écrit `postgresql://…` (sans `+psycopg`).

## Session 3 : relevés, Linux, téléphone
Voir `RAPPORT_SESSION3.md` et ADR-061. À prouver : paquets Linux par la CI `desktop`, essai avec de vrais relevés,
installation sur un téléphone réel.
