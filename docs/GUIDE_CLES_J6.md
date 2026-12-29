# Guide des clés J6 : licence et mises à jour (Vorpal)

Créé le 29/12/2026. Ce fichier peut être publié : il ne contient **que des clés publiques**.
N'y ajoute jamais le contenu de `licence.pem` ou de `maj.key`, ni le mot de passe.

## 1. L'idée en deux minutes

Une signature numérique utilise deux clés qui vont ensemble :

| Clé | Qui l'a | Ce qu'elle fait |
|---|---|---|
| **Privée** | Toi seul (et le serveur pour la licence) | Signer : « ceci vient bien de Vorpal » |
| **Publique** | Tout le monde, incluse dans l'application | Vérifier la signature, sans pouvoir signer |

Comme un cachet officiel : tout le monde peut le reconnaître, mais toi seul peux l'apposer.

Il y a **deux paires séparées** : une pour la licence, une pour les mises à jour. Si l'une est volée, l'autre reste saine.

## 2. Les fichiers de `~/cles-vorpal`

| Fichier | Secret ? | À quoi il sert | Si je le perds |
|---|---|---|---|
| `licence.pem` | **OUI** | Clé privée de licence. Le serveur l'utilise pour signer l'autorisation de chaque poste. **Elle n'est pas protégée par un mot de passe.** | Créer une nouvelle paire, changer la variable GitHub, recompiler et réinstaller tous les postes |
| `maj.key` | **OUI** | Clé privée des mises à jour, protégée par mon mot de passe. Signe les nouvelles versions. | Les postes installés n'accepteront plus mes mises à jour : réinstallation à la main |
| `maj.key.pub` | Non | Clé publique des mises à jour. L'application vérifie avec elle. | Je peux la recopier depuis ce guide |

La clé publique de licence n'a pas de fichier : elle s'est affichée dans le terminal (voir plus bas).

## 3. Les commandes que j'ai lancées

### Préparer le dossier

    cd "$HOME/Downloads/vorpal erp"
    mkdir -p "$HOME/cles-vorpal" && chmod 700 "$HOME/cles-vorpal"

- `cd` : aller dans le dépôt. Les guillemets sont nécessaires à cause de l'espace.
- `mkdir -p` : créer le dossier, sans erreur s'il existe déjà.
- `chmod 700` : moi seul (et l'administrateur `root`) peux entrer dans ce dossier.
- Le dossier est **hors du dépôt**, pour qu'un `git add` ne puisse pas publier les clés.

### Clé de licence

    python scripts/j6_licence.py keygen --sortie "$HOME/cles-vorpal/licence.pem"

- `scripts/j6_licence.py` : outil écrit pour la brique J6.
- `keygen` : générer une paire de clés Ed25519 (un type de signature moderne, avec des clés courtes).
- `--sortie` : où écrire la clé privée. Le script refuse un emplacement dans le dépôt et n'écrase pas un fichier existant.

Réponse du terminal :

    Clé privée (serveur seulement, à sauvegarder hors ligne) : /home/sirjosh/cles-vorpal/licence.pem
    VORPAL_LICENCE_PUBLIC_KEY=bjdpTQMcaGGfV5r0aD+aywmV6ci5PxRBtobpRpmZMfI=

### Clé des mises à jour

    npx @tauri-apps/cli@2.13.1 signer generate -w "$HOME/cles-vorpal/maj.key"
    cat "$HOME/cles-vorpal/maj.key.pub"

- `npx` : télécharger si besoin puis lancer un outil de l'écosystème Node.js.
- `@tauri-apps/cli@2.13.1` : l'outil de Tauri, à la même version que dans le workflow.
- `signer generate` : créer une paire de clés de signature.
- `-w` : écrire la clé privée dans ce fichier (la publique va dans `maj.key.pub`).
- `cat` : afficher le contenu d'un fichier. **Ne jamais le faire sur `maj.key` ou `licence.pem` devant quelqu'un.**

Clé publique obtenue :

    dW50cnVzdGVkIGNvbW1lbnQ6IG1pbmlzaWduIHB1YmxpYyBrZXk6IEJBNzE4NjlBMDNFMTc0RjkKUldUNWRPRURtb1p4dWwwL1lrMFlHVGw0R2NYQmFSdDJwSnl0WHpadllwK1dzS0E0M3dEOFhBRloK

## 4. Pourquoi Tauri ?

Tauri est ce qui transforme l'interface web de Vorpal en **application de bureau** (brique J4). Il utilise la fenêtre web
du système et du code **Rust** pour les parties sensibles. J6 s'en sert pour deux raisons :

- La lecture seule est appliquée **dans Rust**, pas seulement dans l'interface.
- Tauri a un module de mise à jour qui **vérifie la signature avant d'installer**. Sa clé doit être créée avec son outil, d'où la commande `npx` ci-dessus.

## 5. Les variables

| Nom | Où | Contenu | Rôle |
|---|---|---|---|
| `VORPAL_LICENCE_PUBLIC_KEY` | GitHub, **Variable** | Clé publique de licence | Mise dans l'application à la compilation. Absente : lecture seule |
| `VORPAL_LICENCE_PRIVATE_KEY_FILE` | **Serveur** | Chemin vers `licence.pem` | Permet au serveur de signer |
| `VORPAL_LICENCE_JOURS_HORS_LIGNE` | Serveur, facultatif | 7 par défaut (1 à 31) | Durée de travail sans connexion |
| `VORPAL_UPDATE_PUBLIC_KEY` | GitHub, Variable | Contenu de `maj.key.pub` | Vérifier les mises à jour |
| `VORPAL_UPDATE_URL` | GitHub, Variable | Adresse HTTPS de `latest.json` | Où chercher les mises à jour |
| `TAURI_SIGNING_PRIVATE_KEY` | GitHub, **Secret** | Contenu de `maj.key` | Signer l'installeur |
| `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` | GitHub, **Secret** | Mon mot de passe | Déverrouiller `maj.key` |

Emplacement GitHub : **Settings > Secrets and variables > Actions**. Une *variable* reste lisible ; un *secret* est masqué.

Les quatre dernières attendront que j'aie une adresse HTTPS pour publier les mises à jour.

## 6. Ce qu'il me reste à faire

- [ ] Copier `licence.pem`, `maj.key` et le mot de passe sur deux supports hors ligne.
- [ ] Ajouter la variable `VORPAL_LICENCE_PUBLIC_KEY` sur GitHub.
- [ ] Commiter, pousser, ouvrir la pull request ; fusionner seulement si la CI est verte.
- [ ] Au déploiement : installer `licence.pem` sur le serveur et définir `VORPAL_LICENCE_PRIVATE_KEY_FILE`.
- [ ] Essayer l'installeur Windows (Actions > desktop > Run workflow).
- [ ] Plus tard : configurer et essayer une vraie mise à jour.

## 7. En cas de problème

- **Poste en lecture seule :** lire le bandeau (licence absente, expirée, horloge reculée, abonnement, poste révoqué).
- **Révoquer un poste** (avec `VORPAL_CONTROL_DATABASE_URL` défini) : `python scripts/j6_licence.py list`, puis `python scripts/j6_licence.py revoke --appareil bureau-...`
- **Clé volée :** en créer une nouvelle, changer la variable, recompiler et réinstaller.
