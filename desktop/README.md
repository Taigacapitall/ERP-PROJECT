# Coque bureau (J4)

L'interface est celle de `web/` (mode Vite `desktop`), sans service worker. Décision : `docs/adr/ADR-057.md`.

## Prérequis Linux (Kali, Debian)

    sudo apt install rustc cargo build-essential perl libwebkit2gtk-4.1-dev libdbus-1-dev librsvg2-dev

Un coffre Secret Service déverrouillé est nécessaire (`gnome-keyring` ou KWallet).

## Lancer

    (cd web && npm run build:desktop)
    cd desktop/src-tauri
    VORPAL_SERVER_URL=https://votre-serveur cargo run --features custom-protocol

Sans variable d'environnement, l'adresse est lue dans `serveur.txt` (le message au démarrage donne le chemin exact).
HTTPS est obligatoire, sauf pour `127.0.0.1` et `localhost`.

## Installeur Windows

Produit par GitHub Actions : onglet Actions, workflow `desktop`, « Run workflow » (ou automatiquement sur la PR).
Télécharger l'artefact `vorpal-windows-installeur`. Il n'est pas signé : Windows SmartScreen affichera un avertissement.

## Licence et mises à jour (J6, ADR-059)

Sans clé publique de licence à la compilation, le poste reste **en lecture seule**.

### Clé de licence (une seule fois)

    python scripts/j6_licence.py keygen --sortie ~/cles-vorpal/licence.pem

- Sur le serveur : `VORPAL_LICENCE_PRIVATE_KEY_FILE=/chemin/licence.pem` (et `VORPAL_LICENCE_JOURS_HORS_LIGNE`, 7 par défaut).
- Dans GitHub, Settings > Secrets and variables > Actions > Variables : `VORPAL_LICENCE_PUBLIC_KEY`.
- Révoquer un poste : `python scripts/j6_licence.py list`, puis `revoke --appareil bureau-...`.

### Clé des mises à jour (une seule fois)

    npx @tauri-apps/cli@2.13.1 signer generate -w ~/cles-vorpal/maj.key

- Variables : `VORPAL_UPDATE_PUBLIC_KEY` (contenu de `maj.key.pub`), `VORPAL_UPDATE_URL` (adresse HTTPS de `latest.json`).
- Secrets : `TAURI_SIGNING_PRIVATE_KEY` (contenu de `maj.key`), `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`.
- Publier : déposer l'installeur à une adresse HTTPS et écrire `latest.json` :

      {"version":"0.2.0","platforms":{"windows-x86_64":{"url":"https://…/installeur.exe","signature":"<contenu du .sig>"}}}

  La version doit aussi être augmentée dans `tauri.conf.json`.

### Garde des clés

Deux copies hors ligne (deux supports), jamais dans le dépôt, qui est public, ni par messagerie. Clé perdue : il faut
recompiler et réinstaller tous les postes. Clé volée : en créer une autre et recompiler.

## Révoquer un poste (administrateur)

`GET /api/v1/licence/appareils`, puis `POST /api/v1/licence/appareils/bureau-…/revoke` (session et en-tête CSRF).
Il n'y a pas encore d'écran. Effet à la prochaine vérification du poste.

## Essai contre un vrai serveur (base jetable)

    VORPAL_CONTROL_DATABASE_URL=postgresql://…/vorpal_e2e bash scripts/j6b_essai_serveur.sh
