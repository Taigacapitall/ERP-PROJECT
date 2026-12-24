# ADR-031, addendum E4d : formulaire de facture et parcours J1

Statut : proposé. Date : 24/12/2026. Complète ADR-031 (C-1 à C-16 inchangées).

| N° | Décision | Raison | Alternative écartée |
|---|---|---|---|
| A-01 | Formulaire en boîte de dialogue large | Cohérent avec E4b et E4c (aucune page) | Page `/ventes/factures/nouvelle` |
| A-02 | Objets immuables `LineSheet` et `InvoiceDraftBuilder`, sans React | Logique testable seule ; composants limités à l'affichage | Logique dans les composants |
| A-03 | Collage analysé par `planEdits` (E7c), montants par `parseEdit` | La structure interdit d'importer le noyau du tableau dans Ventes | Second analyseur TSV |
| A-04 | Sans groupe de taxe reçu, `tax_group` vaut `null` (défaut serveur « A ») | Aucune règle ni code métier dans le front | Constante « A » dans le front |
| A-05 | Échéance suggérée par un bouton | Jamais imposée | Pré-remplissage |
| A-06 | Écrans Ventes chargés à la demande (`lazy-ventes.ts`) | Paquet principal : 832 kB → 634 kB | Relever le seuil |
| A-07 | Lecture seule jouée sur Beta puis rétablie ; `dev_seed` remet les abonnements à « actif » | Un test E3 exige exactement trois entreprises | Quatrième entreprise |
| A-08 | Isolation : adresse d'API en 404 | Le détail n'a pas d'adresse d'écran (E4c A-01) | Créer une route de détail |
| A-09 | Vérification ciblée (moins de 20 minutes), pas de suite Python complète | Demande de Josh ; seul `scripts/dev_seed.py` change côté Python | Chaîne complète |
