# ADR-031, addendum E4c : écrans Factures et Impayés

Statut : proposé. Date : 24/12/2026. Complète ADR-031 (C-1 à C-16 inchangées).

| N° | Décision | Raison | Alternative écartée |
|---|---|---|---|
| A-01 | Détail en panneau latéral, sans route | Même choix que la fiche client (E4b A-01) | Page `/ventes/factures/:id` |
| A-02 | N° cliquable hors tabulation + bouton « Ouvrir la facture » | Un seul arrêt de tabulation dans la grille (E4b A-02) | Lien tabulable par ligne |
| A-03 | Filtres dans la barre d'actions ; seul le N° reste filtrable dans la grille | Un seul endroit pose chaque paramètre | Piloter les filtres internes |
| A-04 | Total des soldes affiché seulement quand tous les résumés sont reçus | Un total partiel serait faux sans le dire | Additionner les reçus |
| A-05 | Totaux sur toutes les lignes affichées, avec une note (avoirs, brouillons, annulées compris) | Exclure des lignes dans le front serait une règle métier (R4) | Filtrer les sommes côté front |
| A-06 | L'avancement des résumés est lu dans le cache (`useSummaryState`) | `useInvoiceSummaries` (E4a) ne signale pas les échecs | Modifier le hook partagé |
| A-07 | Écrans remontés au changement d'entreprise (`key`) | C-12 : aucun filtre ni détail conservé | Effets de remise à zéro |
| A-08 | Même clé d'idempotence après coupure, 5xx ou « en cours » ; nouvelle après un refus définitif | C-8 | Toujours la même clé |
| A-09 | Ajouts optionnels : `exportInvoices(..., onProblem)`, `CustomerCombobox.limit` | Message dédié pour l'export ; 20 choix demandés par le cahier | Copier les composants |
| A-10 | Impayés : export CSV des lignes chargées seulement | L'export serveur des factures a d'autres filtres : il serait plus large que l'écran (C-7) | Brancher `export.csv` |
