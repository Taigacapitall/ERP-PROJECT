# Direction visuelle — Vorpal Business Management (brique E0)

> **Statut : proposé, à valider par écrit par Josh.** Une fois validé avec les maquettes et `tokens.json`, ce document devient l'annexe B du cahier de conception Plateforme v1.1. Source : cahier v1.1, §6 (pages 11 à 15), charte Vorpal.

## 1. Principe

Les maquettes « Direction A » du cahier v1.1 (pages 13, 14 et 15) sont **la référence visuelle**. Josh les a jugées parfaites : E0 les **reproduit à l'identique**, sans réinterpréter. Les deux références externes d'origine ne sont plus nécessaires ; ce qu'on en a retenu est déjà tranché au §6.1 du cahier et rappelé ici.

| Observé dans les références | Décision |
|---|---|
| Fond gris, cartes blanches arrondies, carte noire d'accent, barres sombres avec une barre grise mise en avant, filtres en pilules, barre latérale à icônes | **Retenu** pour les écrans de travail ; la carte noire devient la carte Abonnement |
| Cartes translucides sur fond noir, grand titre, boutons pilule, interrupteur | **Retenu** pour les écrans sombres : connexion, abonnement et accès, accueil d'installation |
| Densité aérée de web grand public | **Adapté** : usage PC et saisie quotidienne, donc tableaux denses et chiffres tabulaires alignés à droite |
| Flou élevé, dégradés, reflets partout | **Limité** aux écrans sombres (PC modestes). **Aucun effet sur le logo** (interdit par la charte) |

## 2. Les cinq écrans (confirmé par Josh)

| N° | Écran | Gabarit | Maquette du cahier |
|---|---|---|---|
| 1 | Coquille (barre latérale pilotée par le catalogue, barre supérieure) | clair | Maquette 1 (p. 13) |
| 2 | Tableau de bord | clair | Maquette 1 (p. 13) |
| 3 | Liste de factures façon Excel | clair | Maquette 2 (p. 14) |
| 4 | Connexion (FR / EN) | sombre, carte translucide | Maquette 3, gauche (p. 15) |
| 5 | Abonnement et accès | sombre, cartes translucides | Maquette 3, droite (p. 15) |

Le formulaire de facture vient **après** validation de cette direction : il n'est pas dans E0.

## 3. Jetons (source : `docs/design/tokens.json`)

**Palette : exactement les 7 couleurs de la charte, aucune ajoutée.** Noir Vorpal `#111111`, Graphite `#2B2B2B`, Noir 75 % `#4A4A4A`, Gris acier `#6E6E6E`, Gris perle `#BFBFBF`, Gris brume `#F1F1F1`, Blanc `#FFFFFF`. Pas de rouge : décision de Josh (point ouvert n° 4 du cahier), les erreurs et montants négatifs se distinguent par le libellé, le signe « − » et le style.

**Formes et effets.** Rayons : cartes 14 px, champs 10 px, boutons et filtres en pilule. Espacement de base 4 px. Une seule ombre très légère sur les cartes claires. Verre (écrans sombres seulement) : flou 20 px, remplissage blanc 7 %, bordure blanche 18 %. Transitions 150 ms, aucune animation décorative.

**Typographie.** Saira : H1 Bold 28/32, H2 SemiBold 20/26, sous-titre SemiBold 11 capitales +10 %. Inter : corps 14/20 (13/18 en tableau), chiffres tabulaires alignés à droite, légende 12 en gris acier. Polices **hébergées localement** (`web/src/design/fonts/`, woff2 sous-ensemble latin, licence OFL fournie), aucun CDN.

**États par libellé et par style, pas par la couleur seule.** Payée : pilule noire pleine. Émise : contour noir. En retard : pilule gris acier avec « ! ». Brouillon ou hors ligne : contour en pointillé.

## 4. Contrastes (contrôlés par `tests/plateforme/test_design_tokens.py`, 30 paires)

| Usage | Paire | Ratio | Seuil |
|---|---|---|---|
| Titre, bouton plein, pilule Payée | blanc / noir | 18,88 | 4,5 |
| Corps | graphite / blanc | 14,16 | 4,5 |
| Texte secondaire | noir 75 % / blanc | 8,86 | 4,5 |
| Légende 12 px | gris acier / blanc ; / gris brume | 5,10 ; 4,51 | 4,5 |
| Élément sélectionné, pilule En retard | blanc / gris acier | 5,10 | 4,5 (12 px minimum) |
| Texte sur carte translucide | blanc ; gris perle / verre sur noir | 15,98 ; 8,69 | 4,5 |
| Bordure de champ (clair) | gris acier / blanc | 5,10 | 3 |
| Filets décoratifs | gris perle / blanc | 1,84 | aucun (jamais seuls porteurs d'information) |

Le gris acier ne sert qu'à des fonds avec texte blanc de 12 px minimum ou à des légendes, **jamais à du texte courant**. Le test refuse tout jeton de texte en gris acier sans taille minimale de 12 px.

## 5. Points proposés à valider (écarts mineurs avec les maquettes du cahier)

1. **Bordure des champs** : gris acier sur les écrans clairs (5,1:1) et gris perle sur les écrans sombres (8,7:1), au lieu d'une bordure plus pâle, pour respecter WCAG 1.4.11 (3:1 pour les composants d'interface). Les filets, séparateurs et bordures de cartes restent en gris perle comme dans les maquettes. Refuser ce point suffit pour revenir à la bordure pâle ; le contrôle automatique devra alors classer les champs comme « décoratifs ».
2. **Texte secondaire sur écran sombre** en gris perle (10,3:1), pas en gris acier (3,7:1 : insuffisant pour du texte).
3. **Anneau de focus** : 2 px, noir sur fond clair, blanc sur fond sombre (clavier complet exigé par le cahier).
4. **Logo** : fournis en PNG ; recadrés et rendus transparents sans aucune retouche de forme (`docs/design/assets/`). Un **SVG vectoriel** sera nécessaire pour E1 (écrans haute densité et impression) ; il reste à fournir.

## 6. Règles de cohérence

Tous les écrans sont assemblés **uniquement** avec les composants et les jetons : aucun style improvisé. Un seul composant de liste (E7) pour tous les modules. Interface en français et en anglais (i18n). Aucune règle métier dans le front (R4).
