# RAPPORT J3b : conflits et historique, complément (statut : partiel)

Base : `origin/main` à `3a66c736`.

## Livré
- Écran `/synchronisation` : section « À revoir » avec la saisie à côté de l'état du serveur, lu en direct ; hors ligne, marqué indisponible.
- Libellés lisibles (FR, EN) ; codes de refus traduits par le catalogue existant des erreurs.
- Correction : issue affichée d'après la file (appliquée, en attente, refusée, non enregistrée).
- Tests Vitest par conflit, correction, abandon, purge, cloisonnement ; deux parcours Playwright avec axe et clavier.

## Défauts de J3 corrigés
1. Une correction pouvait être notée « envoyée » sans avoir été appliquée (élément déjà présent sous le même identifiant).
2. Une correction ou un nouvel essai périmé (autre onglet) était journalisé sans effet et sans avertissement.
3. Une opération abandonnée pendant son envoi, puis reçue par le serveur, n'apparaissait pas « envoyée ».
4. Les nombres (délai de paiement) ne pouvaient pas être corrigés.

## Non fait (d'où « partielle »)
- **Parcours « J1b complet »** : J1b n'est défini nulle part dans le dépôt et le cahier n'y est pas. Le parcours Playwright ajouté couvre un nouveau client, pas la facture ni le paiement saisis hors ligne.
- Playwright contre l'API réelle (dont `shell.spec.ts`) et essai manuel : non exécutés. La navigation, le catalogue et les droits ne changent pas.
- pytest, `ruff`, `mypy` : non lancés, aucun fichier Python du dépôt n'est modifié.

## Constats côté serveur (lecture du code, non corrigés)
- **Un client désactivé n'est pas refusé** pour un brouillon de facture ni pour un paiement (seuls les devis et commandes le vérifient). Le conflit est testé avec une réponse simulée ; l'écran montre « Actif : Non » sur une saisie déjà refusée, mais rien ne la fait refuser. À décider.
- Aucune des trois créations n'envoie `If-Match` : le 412 est couvert par simulation seulement.
- La CI (`ci.yml`) ne lance pas `npm run e2e:j1` : les parcours hors ligne ne sont vérifiés que par `verify_j3b.sh`.

## Limite connue
Si la réponse d'une correction est perdue plus de 24 h (clé expirée), elle repasse « à revoir » avec « le serveur détient déjà cet élément » : à comparer, rien n'est perdu.

## Mesures dans l'environnement de Claude
Vitest, typage, lint, build, `repro`, `theme:check`, `api:check` : verts. Playwright `e2e:j1` : 10 sur 10, avec un Chromium de remplacement (téléchargement officiel bloqué).
