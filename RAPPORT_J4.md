# RAPPORT J4 : coque bureau et base locale (brique PARTIELLE)

Base : `origin/main` = 3a66c73. ADR : 057.

## Exécuté par Claude (Linux, Ubuntu 24.04)
- typecheck et lint : sans erreur. `build` (avec `sw.js`) et `build:desktop` (sans) : réussis.
- Vitest : 956 tests existants verts, puis 5 tests bureau verts.
- Playwright : 2 parcours bureau (pont et API simulés) et 8 parcours `e2e:j1` existants verts.
- `cargo test` : 6 tests verts (persistance, illisible sans la clé, révisions, clé perdue, adresses, relais et cookie).
- Application réelle sous écran virtuel avec `gnome-keyring` et API simulée : démarrage, puis redémarrage serveur arrêté,
  session rouverte hors ligne ; fichier `vorpal.db` chiffré.

## NON fait ou non testé
- Installeur Windows : workflow écrit, **jamais exécuté** ; rien n'est testé sous Windows.
- « Même suite Playwright que la PWA » : **non atteint**. La suite avec API réelle et `e2e:pwa` n'ont pas été lancées
  (PostgreSQL et dépendances Python absents). Playwright ne pilote pas la fenêtre native.
- Exports et PDF dans la fenêtre native : non essayés.
- Installeurs Linux et macOS : hors de cette livraison (à valider).
- `ruff`, `mypy`, `pytest` : non lancés, aucun fichier Python du dépôt n'est modifié.

## À savoir
- « Utilisable sans réseau » suit J1 et J2 : 12 h après le dernier contrôle en ligne, quatre listes de ventes déjà
  consultées, et la file d'écriture. La comptabilité et le tableau de bord ne sont pas disponibles hors ligne.
- Sans coffre système déverrouillé, l'application refuse de démarrer (voulu).

## Essai manuel
1. Lancer (`desktop/README.md`), se connecter, ouvrir les quatre listes.
2. Fermer, couper le réseau, relancer : les listes s'affichent.
3. Saisir un client, fermer, relancer, rétablir le réseau : il part une seule fois.
4. Exporter des factures et ouvrir un PDF.
