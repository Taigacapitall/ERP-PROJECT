# Rapport I1 : Achats

**Statut : brique PARTIELLE.** Base : `origin/main` ac3ccb1 (dont H4 écran d’import et J6b).

## Livré
- API `/api/v1/purchases/*` : fournisseurs, commandes, réceptions, factures fournisseurs, dettes.
- Facture fournisseur ajoutée au domaine (ADR-054) : quantité ≤ reçue non facturée, prix ≤ commandé, référence unique.
- Écrans `/achats/*` en français et en anglais ; agrégat des dettes avec réconciliation F4.
- Réception reliée au Stock (I2) par le bus d'événements, idempotente.

## Défauts trouvés par les tests et corrigés
- Module `achats` « experimental » au catalogue : les écrans auraient été invisibles. Passé « beta ».
- Chargeur du projecteur : un module absent faisait échouer le registre.
- Résumé de santé : la réconciliation des dettes n'était pas surveillée.

## Limites (d'où « partielle »)
- Mouvement de stock seulement si l'article (même code, même devise) et l'entrepôt `MAIN` existent ;
  sinon la réception est validée sans mouvement, sans message à l'écran.
- Frais d'approche et import de facture non exposés ; aucun paiement fournisseur (hors périmètre).
- Écrans en tableaux simples (pas la grille E7), pas de mode hors ligne.
- Les dettes ne sont pas affichées sur le tableau de bord.
- Une ligne de commande saisie à l'écran a une TVA fixe de 16 %.

## Au déploiement
Lancer la migration des bases d'entreprise (table `achats_supplier_invoices`, flux de changements).
Les entreprises qui ont le module `achats` actif verront quatre nouveaux écrans.

## Attentes de tests existants modifiées
La navigation contient désormais Achats : `test_catalog`, `test_e3_navigation`, `test_e3_dev_seed`,
`shell.spec.ts`. Une entité suivie et un projecteur de plus : `test_d7_changes`, `test_d7_changes_api`,
`test_f2_aggregates`, `test_f4_reconcile`. `hardcoded.test.ts` accepte `achats.fr/en.ts`.

## Non exécuté
Essai manuel en navigateur, tests Rust et installeur Windows (aucun fichier Rust modifié), déploiement.
La liste exacte des fichiers est dans `FICHIERS_I1.txt` (à la racine du zip).

## Exécuté sur la version livrée (base ac3ccb1)
- Vitest 1038/1038, Playwright 52/52 sur base neuve, PWA 4/4.
- pytest ciblé (I1, navigation, D7, D8, F2, F4, H4, J6, achats) : 492 réussis, 2 ignorés, en 3.11 et 3.12.
- ruff, mypy, typecheck, lint, builds web et bureau, contrats, thème.
- pytest complet : passé avant la fusion de H4 et J6b (3882 réussis en 3.12), **non relancé depuis** ; la CI le fera.
