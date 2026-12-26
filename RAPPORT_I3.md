# Rapport I3 — Comptabilité native connectée

## Livré
- Serveur : plan comptable, journaux, exercices, écritures (saisie, extourne), balance, grand livre, bilan, compte de résultat, verrouillage, clôture, 5 exports `.xlsx`. Permissions `compta.view`, `compta.post`, `compta.admin`.
- Front : trois écrans en français et anglais ; client TypeScript régénéré.

## Résultats exécutés (environnement de Claude, Python 3.12, Node 22, PostgreSQL 16 UTF-8)
- pytest ciblé : 758 réussis, 6 échecs au premier passage ; 5 venaient de la nouvelle navigation (tests adaptés, 108 réussis ensuite), 1 (`test_e2_dev_seed`, base PostgreSQL locale déjà commentée) échoue aussi sans la brique.
- Vitest complet : 920 réussis. Typecheck, lint, build : sans erreur.
- Playwright : 1 parcours réussi (saisie d'écriture), **API simulée**.
- ruff et mypy sur les fichiers de la brique : sans erreur.

## Non prouvé
- Aucun parcours navigateur contre l'API réelle.
- Chaîne Ventes → écriture automatique non rejouée de bout en bout.
- Activation du module pour une entreprise déjà créée sans lui : la création des tables `compta_*` n'a pas été vérifiée.
- Validation OHADA par un comptable : **à faire**.

## À savoir
- **Créer l'exercice 2027 avant le 1er janvier** : seul l'exercice courant est créé à l'installation.
- Q-5 : la séparation des tâches ne couvre pas les écritures manuelles (voir ADR-046).
- La clôture calcule, comptabilise puis ferme en trois transactions : ne pas saisir pendant une clôture (service existant, non modifié).
- La liste des écritures relit chaque écriture une à une ; à optimiser si le volume grandit.
- Les rôles « comptable » saisissent mais ne clôturent pas ; « lecteur » consulte.

## Décisions
Voir `docs/adr/ADR-046.md`.

## Répétition sur une copie vierge du dépôt
`apply_i3.sh` passé deux fois (idempotent). Contrôles de `verify_i3.sh` rejoués en trois fois (limite de 5 minutes par commande chez Claude) : pytest ciblé 230 réussis, ruff, mypy, typecheck, lint, Vitest 920, client à jour, build, Playwright 1 réussi : tous OK. La dernière ligne `VERIFY I3 : …` n'a **pas** été produite par le script d'un seul tenant : c'est ton exécution qui fait foi.
