# Registre des décisions d'architecture (ADR)

Source : cahier de conception Plateforme v1.1. Le cahier ne détaille que les ADR-011 à 013 (ADR-014 : brique C3 ; ADR-015 : brique E0 ; ADR-016 : brique D1) ; ADR-001 à 010 sont dérivés des règles R1 à R8 (§3.1) et de §5.1 et §5.5, et **à valider par Josh**.

| N° | Décision | Origine | Statut |
|---|---|---|---|
| [001](ADR-001.md) | La Plateforme est une couche hôte | R1 | accepté |
| [002](ADR-002.md) | Chargement dynamique des modules par catalogue | R2 | accepté |
| [003](ADR-003.md) | Ajouts seulement sur le Core et les modules existants | R3 | accepté |
| [004](ADR-004.md) | Aucune règle métier dans le front | R4 | accepté |
| [005](ADR-005.md) | L'entreprise active vient de la session | R5 | accepté |
| [006](ADR-006.md) | Isolation des entreprises en profondeur | R6 | accepté |
| [007](ADR-007.md) | Pas de commit ni de push automatique | R7 | accepté |
| [008](ADR-008.md) | Les modules ne s'importent pas entre eux | Règle du Core | accepté |
| [009](ADR-009.md) | Stratégie d'isolation interchangeable | §5.1 | accepté |
| [010](ADR-010.md) | Conventions de l'API v1 | §5.5 | accepté |
| [011](ADR-011.md) | Comptabilité native retenue | Décision v1.1 (§1.1) | accepté |
| [012](ADR-012.md) | Une API, plusieurs clients | R8 | accepté |
| [013](ADR-013.md) | Fonctionnement hors ligne et synchronisation (modèle B) | §5.7 | accepté |
| [014](ADR-014.md) | Contexte d'exécution par entreprise (cache de baux) | §5.1, §8.1 (C3) | accepté |
| [015](ADR-015.md) | Jetons de design à source unique (tokens.json) | §6.2, §6.5 (E0) | accepté |
| [016](ADR-016.md) | Squelette de l'API (erreurs RFC 9457, intergiciels, sondes) | §3.2, §5.2, §5.5, §5.12 (D1) | accepté |
| [017](ADR-017.md) | Session, entreprise et droits de l'API (gardes de routes) | §5.2, R5, R6 (D2) | accepté |
| [018](ADR-018.md) | Pagination par curseur, idempotence et concurrence optimiste | §5.5, §7.2, fiche D3 | accepté (à valider par Josh) |
| [019](ADR-019.md) | Lecture paginée des impayés : parcours borné, sans colonne dénormalisée | §7.2, fiche D4 | accepté |
| [020](ADR-020.md) | Profil de l'entreprise et utilisateurs | §5.2, fiche D6 | accepté |
| [021](ADR-021.md) | Flux de changements : journal transactionnel alimenté par triggers, curseur par `seq` | §5.5, §5.7, fiche D7 | accepté |
| [022](ADR-022.md) | Socle front : pile, client généré, chaînes en dur refusées par défaut | §5.10, §6, §10 (E1) | accepté |
| [023](ADR-023.md) | Composition exécutable de l'API protégée et données de développement | fiche E2 §7 | proposé |
| [024](ADR-024.md) | Session côté navigateur : état en mémoire, garde de route, expiration globale | fiche E2 §5, §6 | proposé |
| [025](ADR-025.md) | Coquille applicative : navigation pilotée par le catalogue, changement d'entreprise sans fuite d'état | fiche E3 | proposé |
| [026](ADR-026.md) | Migrations multi-entreprises : verrou par entreprise, maintenance, suivi et reprise | brique C4 | proposé |
| [027](ADR-027.md) | File de tâches PostgreSQL sans Redis : bail, relance, planificateur, worker sans runtime | §3.2, §5.10, fiche G2 | proposé |
| [028](ADR-028.md) | Tableau de données : noyau TypeScript pur, découpage d'E7 ; grille (addendums E7b, E7c, E7d) | briques E7a, E7b, E7c, E7d | proposé |
| [029](ADR-029.md) | Contrats de réponse de l'API : modèles stricts déclarés par `responses=`, prouvés par des tests de contrat | « Avant E4 », fiche D8 (lot A) | proposé |
| [030](ADR-030.md) | Export `.xlsx` des factures : classeur typé fabriqué à partir du CSV de Ventes, texte jamais interprété | fiche D8 (lot B), D8_EXPORT_XLSX | proposé |
| [031](ADR-031.md) | Écrans Ventes : routes de lecture additives et couche de données front | brique E4 (lot a) | proposé |
| [034](ADR-034.md) | Accès de support de Vorpal : octroi relu à chaque requête, lecture seule, preuve par requête | brique C5, §5.4 | proposé |
| [036](ADR-036.md) | Lecture sécurisée des fichiers à importer : contrôle avant openpyxl, réception bornée après les gardes | brique H1, §5.8 | proposé |

- [ADR-031, addendum E4b](ADR-031-ADDENDUM-E4b.md) : écrans Clients et Paiements (statut : proposé).
- [ADR-031, addendum E4c](ADR-031-ADDENDUM-E4c.md) : écrans Factures et Impayés (statut : proposé).
- [ADR-031, addendum E4d](ADR-031-ADDENDUM-E4d.md) : formulaire de facture et parcours J1 (statut : proposé).
| [032](ADR-032.md) | Séparation des tâches : créateur distinct, seuils, approbations à usage unique | brique B7 | proposé |
| [035](ADR-035.md) | Observabilité : journaux JSON, métriques protégées, état en une commande | brique G5 | proposé |
| [037](ADR-037.md) | PWA installable : worker maison, coque seule en cache | brique E5 | proposé |
| [038](ADR-038.md) | Design system et accessibilité : composants, axe, captures | brique E6 | proposé |
| [039](ADR-039.md) | Lecture hors ligne : cache local cloisonné, lecture seule, 12 heures | brique J1 | proposé |
| [040](ADR-040.md) | Sauvegardes chiffrées par entreprise, comptages dans le fichier, conservation sans migration | brique G3, §5.9 | proposé |
| [041](ADR-041.md) | Restauration vérifiée : base neuve, contrôles bloquants, bascule par renommage, ancienne base conservée | brique G4, §5.9 | proposé |
| [042](ADR-042.md) | Packaging et déploiement VPS : compose, HTTPS automatique, administrateur non superutilisateur, base de contrôle sauvegardée | brique G6 | proposé |
| [043](ADR-043.md) | File d'écriture hors ligne : trois opérations, ordre, lecture avant renvoi | brique J2 | proposé |
| [044](ADR-044.md) | Cadre de projection du tableau de bord (brique F1) | brique F1, §5.7 | proposé |
| [045](ADR-045.md) | Modèles d'import et correspondance des colonnes : déterministe, modifiable, sans écriture | brique H2 | proposé |
| [046](ADR-046.md) | Comptabilité native exposée : routes, écrans, exports, clôture confirmée | brique I3 | proposé |
| [047](ADR-047.md) | Conflits et historique hors ligne (amendé par J3b) | briques J3, J3b | proposé |
| [050](ADR-050.md) | API et widgets du tableau de bord | brique F3 | proposé |
| [052](ADR-052.md) | Validation et aperçu d'un import : zone d'attente, aucune écriture métier | brique H3 | proposé |
| [051](ADR-051.md) | Réconciliation nocturne des agrégats : recalcul indépendant, correction, alerte | brique F4 | proposé |
| [057](ADR-057.md) | Coque bureau et base locale chiffrée | brique J4 | proposé |
| [058](ADR-058.md) | Moteur de synchronisation : reprise, contrôle d’intégrité, conflits | brique J5 | proposé |
| [053](ADR-053.md) | Exécution idempotente des imports | brique H4 | proposé |
| [056](ADR-056.md) | Statut DGI exposé en simulateur | brique I4 | proposé |
| [054](ADR-054.md) | Achats : API, facture fournisseur, écrans, dettes | brique I1 | proposé |
| [059](ADR-059.md) | Licence du bureau et mises à jour signées | brique J6 | proposé |
| [055](ADR-055.md) | Stock exposé en API et en écrans | brique I2 | proposé |
| [060](ADR-060.md) | Trésorerie | session 2 | proposé |
| [061](ADR-061.md) | Relevés, Linux, téléphone | session 3 | proposé |
