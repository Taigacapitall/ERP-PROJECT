# ADR-028 — Addendum E7d : colonnes, vues enregistrées, export

- **Statut** : proposé (à valider par Josh)
- **Date** : 20/12/2026
- **Complète** : ADR-028 et ses addendums E7b et E7c. Décisions de départ : `DECISIONS_ARRETEES.md` §5 (E7d-1 à E7d-12).

## Décision

1. **Une couche au-dessus de la grille, pas dans la grille.** `ManagedDataTable` compose `DataTable` avec trois menus (Colonnes, Vues, Exporter). `DataTable` ne reçoit que trois propriétés facultatives (`hiddenColumns`, `frozenOffsets`, `onColumnResize`) et suit sa cellule active par identifiant de colonne. Sans ces propriétés, son comportement est celui d'E7c.
2. **La grille ne lit toujours que les colonnes AFFICHÉES** (E7b). Les colonnes masquées sont retirées du tableau `columns` ; leur tri et leurs filtres restent appliqués parce que `hiddenColumns` les rend disponibles au calcul local et à l'affichage des filtres actifs. Les totaux ne portent que sur les colonnes affichées. En mode serveur, masquer une colonne ne change pas la requête (testé).
3. **Un seul état pur des colonnes** (`columns/state.ts`) : largeur bornée (60 à 600 px), colonne non masquable, au moins une colonne visible, au plus 3 colonnes figées (`MAX_FROZEN_COLUMNS`), figées d'abord puis les autres dans l'ordre de déclaration, décalages cumulés. L'interface et le stockage ne font qu'appeler ces fonctions.
4. **Deux niveaux de stockage derrière une interface asynchrone `ViewStore`** : (a) mise en page (largeurs, masquées, figées) persistante par (entreprise, utilisateur, table), mémorisée automatiquement, sans aucune valeur métier ; (b) vues nommées (mise en page, tri, filtres) à rétention `"session"` par défaut (`sessionStorage`), effacées par `clear({ entreprise, utilisateur })`. La rétention `"persistante"` existe comme paramètre. Le câblage de la déconnexion appartient à l'application (E4 / coquille) : **point ouvert**.
5. **Tout ce qui vient du stockage est une donnée non fiable.** `views/validate.ts` vérifie la forme champ par champ, écarte colonne disparue, filtre invalide (validateurs d'E7a, et D3 en mode serveur), choix de liste disparu, valeur énorme, version inconnue ; un élément fautif est écarté et compté, le reste reste utilisable. Stockage absent, plein ou illisible : état dégradé annoncé, jamais bloquant.
6. **La vue par défaut précède la première requête.** `ManagedDataTable` ne monte la grille qu'après lecture du stockage et émet `onQueryChange` une première fois au démarrage avec la vue par défaut (ou les réglages de l'écran). L'écran attend cet appel : une seule requête.
7. **Export** : le composant ne connaît aucune URL. Le CSV des **lignes chargées** est fabriqué côté client (`;`, UTF-8 avec BOM, `\r\n`, nombres au format de la langue avec le même paramètre que la copie d'E7a, dates ISO, texte neutralisé par `neutralizeFormula`, vecteurs lus dans `docs/contrats/neutralisation_formules.json`). L'export complet passe par `onExport(demande, signal)` fourni par l'écran ; `.xlsx` n'est proposé que si l'écran le déclare. Aucun `.xlsx` n'est fabriqué côté web.
8. **Clavier et lecteurs d'écran** : redimensionnement par Ctrl + Maj + flèches sur un en-tête (pas de 16 px) en plus de la poignée ; largeur, masquage, figement, vues et export annoncés par une zone `aria-live` ; menus et dialogues Radix, focus rendu au bouton d'origine.
9. **Aucune dépendance ajoutée.** `package.json` et le verrou sont inchangés.

## Options écartées

- **Tout mettre dans `DataTable`** : la requête vit dans la grille (état non contrôlé) ; y ajouter vues, export et stockage doublerait son poids et ferait de chaque brique un conflit de fusion avec E7c.
- **Alt + flèches ou Ctrl + Alt + flèches pour redimensionner** : « précédent » du navigateur d'un côté, changement d'espace de travail sous Linux de l'autre.
- **Poignée de redimensionnement focalisable** : un second arrêt de tabulation par en-tête casse le modèle à un seul arrêt de la grille.
- **Ne retirer des vues que les valeurs de filtre** : une vue sans ses filtres n'est plus la vue.
- **`.xlsx` fabriqué dans le navigateur** : une bibliothèque de plus, deux fabricants de classeurs ; D8 lot B le produit côté serveur.

## Conséquences et limites

- **`sessionStorage` est propre à un onglet** : les vues nommées ne passent pas d'un onglet à l'autre et disparaissent à sa fermeture. C'est le prix de la prudence en l'absence de notion d'appareil de confiance.
- **Appliquer une vue remonte la grille** (nouvelle clé) : défilement, sélection non contrôlée et édition en cours sont perdus, la requête repart de la première page.
- **La plage de cellules d'E7c est gardée par rang** : si les colonnes changent pendant qu'une plage existe, elle peut couvrir d'autres colonnes (visible à l'écran, jamais silencieux).
- **La devise n'est pas exportée dans le CSV client** (comme la copie d'E7a) : un écran multi-devises déclare une colonne texte de devise.
- **À prouver hors de cet environnement** : ouverture du CSV dans Excel (accents, nombres, dates), fluidité à 10 000 lignes et redimensionnement dans un vrai navigateur, comportement du focus quand le navigateur retire une cellule active.

## Conséquences pour les autres briques

- **E4** : passer `scope` issu de la session, attendre le premier `onQueryChange`, fournir `onExport`, appeler `clear` à la déconnexion (voir `HANDOFF.md`, bloc E7D).
- **D8 lot B** : l'endpoint `.xlsx` répond à `onExport` ; le format de la demande est dans `export/types.ts`.
