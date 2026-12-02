# Inventaire des composants — brique E0

> **Statut : proposé, à valider par écrit par Josh** (avec la direction visuelle, `tokens.json` et les cinq maquettes). Il alimente la brique E6 (design system et accessibilité).
> Source de vérité du style : `docs/design/maquettes/composants.css` (uniquement des `var(--…)` de `web/src/design/tokens.css`). Aucun composant n'introduit de couleur : la palette reste celle des 7 couleurs de la charte.
> Écrans : 1 coquille, 2 tableau de bord, 3 liste de factures, 4 connexion, 5 abonnement et accès.

Conventions communes à tous les composants :
- transitions de `--motion-duree` (150 ms), aucune animation décorative ;
- anneau de focus clavier `--focus-epaisseur` / `--focus-decalage`, couleur `--t-focus` (noir sur clair, blanc sur sombre) ;
- un état n'est jamais porté par la couleur seule : style de bordure, libellé ou symbole l'accompagne ;
- le gris acier n'est jamais une couleur de texte courant (fond avec texte blanc de 12 px minimum, ou légende).

## 1. Boutons — `.btn`, `.btn-plein`, `.btn-selection`, `.btn-sombre`, `.btn-doux`, `.btn-lien`, `.btn-grand`
- **Rôle** : actions. Plein (`.btn-plein`) = action principale ; contour (`.btn`) = secondaire ; `.btn-selection` = action sur fond noir (Gérer) ; `.btn-sombre` = contour clair sur écran sombre ; `.btn-grand` = bouton blanc pleine largeur de la connexion ; `.btn-lien` = action textuelle soulignée (Révoquer maintenant).
- **États** : repos ; survol (fond `--t-entete-tableau`, ou `--color-graphite` pour le plein) ; focus (anneau) ; désactivé (texte `--t-legende`, bordure `--t-filet`, curseur interdit) ; actif/pressé = survol.
- **Jetons** : `--radius-pilule`, `--t-titre`, `--t-accent-*`, `--t-selection-*`, `--t-bordure-champ`, `--text-tableau-*`, `--motion-duree`.
- **Accessibilité** : vrais `<button>` ou `<a>` ; nom accessible obligatoire (texte ou `aria-label`) ; cible de 36 px de haut.
- **Écrans** : 1, 2, 3, 4, 5.

## 2. Champs — `.champ`, `.champ-large`, `.champ-verre`
- **Rôle** : saisie (recherche, identifiant, mot de passe). Pilule pour la recherche, rayon de champ (10 px) pour les formulaires.
- **États** : repos ; focus (anneau sur le conteneur, `:focus-within`) ; rempli ; désactivé et erreur à définir en E6 (erreur = message texte + icône, pas de rouge).
- **Jetons** : `--t-bordure-champ` (gris acier sur clair, gris perle sur sombre, WCAG 1.4.11), `--t-surface`, `--t-verre`, `--radius-champ`, `--radius-pilule`.
- **Accessibilité** : `<label>` associé (`for`/`id`) ou `aria-label` ; `autocomplete` renseigné ; collage autorisé.
- **Écrans** : 1, 2, 3, 4.

## 3. Filtres et pilules de période — `.filtre`
- **Rôle** : choix de période (Jour, Semaine, Mois, Année), filtres de liste (Statut, Devise, Période, Colonnes, Vues).
- **États** : repos ; survol ; sélectionné (`aria-pressed="true"` : fond `--t-selection-fond`, texte blanc 13 px) ; focus ; menu ouvert à définir en E6.
- **Jetons** : `--t-selection-*`, `--t-bordure-champ`, `--radius-pilule`.
- **Accessibilité** : `aria-pressed` pour les bascules ; groupe `role="group"` avec libellé ; chevron décoratif `aria-hidden`.
- **Écrans** : 2, 3.

## 4. Pilules d'état — `.etat`
- **Rôle** : statut d'une facture. Payée = pilule noire pleine ; Émise = contour noir ; En retard = pilule gris acier avec « ! » ; Brouillon = contour en pointillé. Variante `.etat-actif` (blanc sur fond sombre) pour l'abonnement.
- **États** : un style par statut (pas d'interaction) ; le libellé est toujours écrit.
- **Jetons** : `--state-payee-*`, `--state-emise-*`, `--state-en-retard-*` (dont `--state-en-retard-prefixe`), `--state-brouillon-*`.
- **Accessibilité** : texte lisible par lecteur d'écran ; le « ! » est ajouté par CSS et ne remplace pas le libellé ; texte 12 px minimum.
- **Écrans** : 2, 3, 5.

## 5. Bandeau hors ligne et état de synchronisation — `.pilule-etat-sync`, `.bandeau-hors-ligne`
- **Rôle** : dire si le poste est en ligne et à jour, ou hors ligne avec N opérations en attente. `.pilule-etat-sync` est dans la barre supérieure ; `.bandeau-hors-ligne` (bandeau pleine largeur en pointillé) est défini pour E5/J1 et n'apparaît pas encore sur un écran.
- **États** : en ligne (contour plein + point) ; hors ligne (pointillé `--state-hors-ligne-*`) ; synchronisation en cours à dessiner en E6.
- **Jetons** : `--state-hors-ligne-*`, `--t-bordure-champ`.
- **Accessibilité** : `role="status"` ; le pointillé ET le libellé « Hors ligne · 3 en attente » portent l'information.
- **Écrans** : 1, 2, 3 (pilule) ; bandeau : aucun pour l'instant.

## 6. Carte, carte d'accent et carte translucide — `.carte`, `.carte-accent`, `.carte-verre`
- **Rôle** : regroupement. `.carte` = blanche, rayon 14 px, seule ombre `--shadow-carte`. `.carte-accent` = noire (indicateur principal, carte Abonnement) avec reflet diagonal discret autorisé seulement ici. `.carte-verre` = Carte translucide, **écrans sombres uniquement** (flou 20 px, remplissage blanc 7 %, bordure blanche 18 %).
- **États** : statiques. À l'impression PDF, le flou est remplacé par le même remplissage sans flou (repli visuel).
- **Jetons** : `--radius-carte`, `--shadow-carte`, `--t-surface`, `--t-accent-*`, `--t-verre`, `--t-verre-bordure`, `--glass-flou`, `--glass-remplissage`.
- **Accessibilité** : contraste texte/verre vérifié (blanc 15,98:1 ; gris perle 8,69:1) ; chaque carte a un titre (`aria-labelledby`).
- **Écrans** : carte et accent : 1, 2, 3 ; translucide : 4, 5.

## 7. Barre latérale et navigation — `.barre-laterale`, `.nav-item`
- **Rôle** : navigation pilotée par le catalogue (une entrée par module actif ; un module absent n'a pas d'entrée). Sous-menu pour Ventes ; carte Abonnement et pied (Paramètres, Aide, Déconnexion).
- **États** : repos ; survol ; courant (`aria-current="page"` : pilule noire) ; focus ; replié à définir en E3.
- **Jetons** : `--t-surface`, `--t-accent-*`, `--t-icone`, `--radius-pilule`, `--radius-carte`.
- **Accessibilité** : `<nav aria-label>` ; liste ; icônes `aria-hidden` ; ordre de tabulation = ordre visuel.
- **Écrans** : 1, 2, 3.

## 8. Sélecteur d'entreprise — `.selecteur`
- **Rôle** : changer d'entreprise (cabinets, utilisateur multi-entreprises) ; l'identifiant d'entreprise vient toujours de la session (R5).
- **États** : repos ; survol ; ouvert (liste) à définir en E3 ; focus.
- **Jetons** : `--t-bordure-champ`, `--radius-pilule`, `--text-tableau-*`.
- **Accessibilité** : `aria-haspopup="listbox"`, `aria-label` incluant l'entreprise courante.
- **Écrans** : 1, 2, 3.

## 9. Indicateurs, graphique et Barre de progression — `.kpi`, `.barre`, `.infobulle`, `.progres`
- **Rôle** : chiffres clés (`.kpi`, chiffres tabulaires), barres mensuelles (`.barre`, la barre mise en avant en gris acier, `.infobulle` noire), créances par ancienneté (`.progres`, largeur proportionnelle au montant).
- **États** : statiques ; survol d'une barre à définir en E6.
- **Jetons** : `--text-h1-*` (valeur), `--text-legende-*`, `--t-accent-fond`, `--t-selection-fond`, `--t-filet`.
- **Accessibilité** : graphique `role="img"` avec description ; valeurs aussi écrites en texte ; jamais de zéro fictif (« non disponible » si la source manque).
- **Écrans** : 2.

## 10. Tableau de données — `.tableau`, `.case`, `.cellule-edition`, `.page-btn`
- **Rôle** : liste façon Excel (E7) : en-tête, lignes denses 13/18, lignes zébrées, ligne sélectionnée, cellule en édition, totaux par devise, pied et pagination. Chiffres tabulaires alignés à droite.
- **États** : ligne repos / zébrée / sélectionnée ; cellule en édition (bordure 2 px) ; case cochée ; tri ascendant/descendant (triangle) ; filtre actif (entonnoir) ; page courante.
- **Jetons** : `--t-entete-tableau`, `--t-filet`, `--text-tableau-*`, `--text-chiffres-*`, `--radius-champ`.
- **Accessibilité** : `role="table"`/`row` ; cases avec `aria-label` ; édition au clavier et raccourcis (Ctrl + C) à livrer en E7 ; pagination en `<nav>`.
- **Écrans** : 2 (version simple), 3.

## 11. Interrupteur — `.interrupteur`
- **Rôle** : activer ou couper un accès de support, la sauvegarde automatique (effet appliqué côté serveur).
- **États** : activé (pastille à droite) ; désactivé (pastille à gauche, à dessiner en E6 avec contour) ; focus.
- **Jetons** : `--t-accent-fond`, `--t-accent-texte`, `--radius-pilule`, `--motion-duree`.
- **Accessibilité** : `<input type="checkbox" role="switch">` avec `aria-label` ; l'état est aussi écrit dans le texte voisin.
- **Écrans** : 5.

## 12. Modale et notification — `.modale`, `.notification`
- **Rôle** : confirmation d'une action sensible (révocation, désactivation de sauvegarde) et message bref. Définies dans la feuille pour E6 ; **elles n'apparaissent sur aucun des cinq écrans**.
- **États** : ouverte/fermée ; notification : information, succès, erreur, attente (distinguées par icône et libellé, pas par la couleur).
- **Jetons** : `--t-surface`, `--t-filet`, `--shadow-carte`, `--t-accent-*`, `--radius-carte`, `--radius-champ`.
- **Accessibilité** : modale `role="dialog"` `aria-modal`, piège du focus, Échap ; notification `role="status"` ou `alert`.
- **Écrans** : aucun (inventaire E6).

## 13. Avatar, icône-bouton et repères — `.avatar`, `.repere`
- **Rôle** : profil (initiales), notifications, repères numérotés qui annotent les maquettes (ne font pas partie de l'application).
- **États** : repos ; survol ; focus.
- **Jetons** : `--t-selection-*`, `--t-accent-*`, `--text-legende-*`.
- **Accessibilité** : `aria-label` explicite ; les repères sont `aria-hidden`.
- **Écrans** : 1, 2, 3 (avatar) ; 1 et 3 (repères).

## Points à trancher avec Josh
1. Zébrage des lignes : mélange de deux couleurs de la palette (`color-mix` gris brume 45 % / blanc), faute de huitième couleur ; à confirmer.
2. Titre « Bienvenue » : taille dérivée du jeton H1 (`calc(--text-h1-size * 4.1)`) ; un jeton « display » pourra être ajouté si validé.
3. Titres de carte : Saira SemiBold à la taille du corps (14 px) pour coller aux maquettes ; le jeton H2 (20 px) sert aux titres de carte translucide.
