# ADR-031, addendum E4b : écrans Clients et Paiements

Statut : proposé. Date : 22/12/2026. Complète ADR-031 (décisions C-1 à C-16 inchangées).

| N° | Décision | Raison | Alternative écartée |
|---|---|---|---|
| A-01 | Fiche client en panneau latéral, sans route `/ventes/clients/:id` | Ne touche ni `routes.tsx` ni le registre des écrans | Route enfant |
| A-02 | Ouvrir, désactiver et réactiver agissent sur la ligne de la cellule active | Pas de colonne de boutons dans la grille | Boutons dans les cellules |
| A-03 | Recherche, état et filtres des paiements dans la barre d'actions (paramètres D3) ; colonnes Nom et Actif non filtrables dans la grille | Un seul endroit pose chaque paramètre | Piloter les filtres internes de la grille |
| A-04 | Saisie des montants lue par `parseEdit` (`data-table/edit/value`) | `structure.test` interdit d'importer `data-table/core` ; pas de second parseur | Nouveau parseur |
| A-05 | Numéros de factures des paiements lus par `listInvoices` (`filter[id][in]`, lots de 12) | Le sens de `label` des résumés n'est pas connu | Résumés de factures |
| A-06 | Colonne Montant non totalisable | Un total additionnerait les paiements annulés | Total de grille |
| A-07 | Les vues enregistrées sont effacées pour chaque entreprise de l'utilisateur à la déconnexion et au changement d'utilisateur | C-12 | Effacer la seule entreprise courante |
| A-08 | `VentesTextKey` restreint : sous-arbres `customers` et `payments` exclus, sauf les clés `*.empty.*` | Avec toutes les clés, `t` ne type plus l'union (TS2345) | Conversion de type à l'appel |
| A-09 | Filtres texte de la grille limités à « contient » | Opérateur utile et déclaré par le serveur | Tous les opérateurs |
