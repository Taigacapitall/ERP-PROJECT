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
