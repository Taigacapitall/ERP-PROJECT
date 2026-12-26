# Installer Vorpal sur un serveur

Ce guide se suit dans l'ordre. Les commandes marquées **Kali** se tapent sur votre ordinateur, celles
marquées **Serveur** après vous être connecté au serveur (`ssh utilisateur@IP`).

## 1. Ce qu'il faut avant de commencer

- Un VPS **Ubuntu 24.04** neuf. 1 Go de mémoire est conseillé (voir « Mémoire » plus bas), 20 Go de disque.
- Un accès SSH avec `sudo`.
- Un nom de domaine dont l'enregistrement **A** pointe vers l'adresse IP du serveur. Sans domaine,
  `IP-AVEC-DES-TIRETS.sslip.io` fonctionne (exemple : `203-0-113-10.sslip.io`).
- Un endroit **hors du serveur** pour la copie des sauvegardes (un autre serveur accessible en SSH,
  ou un espace de stockage monté comme un dossier).

## 2. Installer (Kali)

```bash
cd "$HOME/Downloads/vorpal erp" && git checkout main && git pull && bash deploy/envoyer.sh utilisateur@IP app.votredomaine.cd
```

Si la connexion coupe pendant l'envoi, relancez la même commande : il reprend où il s'était arrêté.
La première installation construit les images sur le serveur (10 à 20 minutes selon le serveur).

Pour obtenir seulement l'archive zip : `bash deploy/envoyer.sh --archive-seule`.

## 3. Après l'installation

### 3.1 Copier les secrets hors du serveur (obligatoire)

Sans le fichier `/etc/vorpal/vorpal.env` (clé maître comprise), **les sauvegardes sont illisibles**.

**Kali :**

```bash
ssh -t utilisateur@IP 'sudo install -m 600 -o $USER /etc/vorpal/vorpal.env ~/vorpal.env' && scp utilisateur@IP:vorpal.env ~/vorpal-secrets.env && ssh utilisateur@IP 'rm ~/vorpal.env' && chmod 600 ~/vorpal-secrets.env
```

Gardez ensuite ce fichier sur une clé USB ou dans un gestionnaire de mots de passe.

### 3.2 Brancher la copie hors serveur

Tant que ce n'est pas fait, **toutes les sauvegardes sont marquées en échec** et les mises à jour sont refusées.
Exemple avec un second serveur accessible en SSH (**Serveur**) :

```bash
sudo apt-get install -y sshfs && sudo ssh-keygen -t ed25519 -N '' -f /root/.ssh/vorpal-copie && sudo cat /root/.ssh/vorpal-copie.pub
```

Ajoutez la ligne affichée dans `~/.ssh/authorized_keys` de l'autre serveur, puis ajoutez cette ligne
(en une seule fois) à `/etc/fstab` :

```
autre@AUTRE_IP:/home/autre/vorpal /mnt/vorpal-hors-serveur fuse.sshfs _netdev,reconnect,allow_other,uid=10001,gid=10001,IdentityFile=/root/.ssh/vorpal-copie,StrictHostKeyChecking=accept-new 0 0
```

Puis :

```bash
sudo mount /mnt/vorpal-hors-serveur && sudo touch /mnt/vorpal-hors-serveur/.vorpal-hors-serveur && sudo vorpal compose restart api worker
```

Le fichier `.vorpal-hors-serveur` se crée **sur le stockage monté** : s'il se démonte, les sauvegardes
échouent au lieu d'être écrites sur le disque du serveur.

### 3.3 Créer la première entreprise

**Serveur** (l'identifiant court ne contient que des minuscules et des chiffres) :

```bash
sudo vorpal entreprise creer monentreprise "Mon Entreprise" --courriel patron@exemple.cd --admin "Prénom Nom"
```

Notez le mot de passe temporaire affiché. Puis activez la double authentification, **obligatoire** pour
le propriétaire (aucun écran ne permet encore de le faire) :

```bash
sudo vorpal entreprise 2fa patron@exemple.cd
```

Saisissez la clé affichée dans une application d'authentification, tapez le code à 6 chiffres, gardez les
codes de secours sur papier. Faites-le avec la personne : ces secrets sont les siens.
Ouvrez ensuite `https://app.votredomaine.cd`.

### 3.4 Vérifier que tout est sauvegardé

```bash
sudo vorpal compose exec worker python scripts/g3_backup.py sauvegarder --toutes && sudo vorpal compose exec worker python scripts/g4_restore.py verifier --toutes && sudo vorpal sauvegarde-controle
```

## 4. Au quotidien

| Besoin | Commande (Serveur) |
|---|---|
| Voir l'état | `sudo vorpal etat` |
| Voir les messages d'erreur | `sudo vorpal journaux api` (ou `worker`, `proxy`, `db`) |
| Mot de passe oublié | `sudo vorpal entreprise motdepasse courriel` |
| Téléphone perdu | `sudo vorpal entreprise 2fa courriel --remplacer` |
| Suspendre, réactiver un abonnement | `sudo vorpal abonnement --help` |
| Accès de support temporaire | `sudo vorpal support --help` (nécessite `VORPAL_SUPPORT_OPERATOR` dans la configuration) |

Chaque nuit, le serveur applique les abonnements échus, sauvegarde la base de contrôle et, si vous les
avez configurées, envoie les alertes (`docs/OBSERVABILITE.md`). Les messages : `journalctl -t vorpal`.

## 5. Mettre à jour

**Kali** : la même commande qu'à l'installation (le domaine n'est plus nécessaire).

```bash
cd "$HOME/Downloads/vorpal erp" && git checkout main && git pull && bash deploy/envoyer.sh utilisateur@IP
```

Le serveur construit la nouvelle version, sauvegarde **et vérifie**, arrête l'API et le worker, migre,
redémarre puis contrôle. Si la sauvegarde échoue, rien n'est arrêté.

## 6. Revenir en arrière

1. **Serveur** : `sudo vorpal revenir` relance la version précédente du code.
2. Si la base de contrôle doit aussi revenir en arrière, choisissez le fichier fait **juste avant** la mise
   à jour (`sudo ls -t /var/lib/vorpal/controle`), puis
   `sudo vorpal restaurer-controle /var/lib/vorpal/controle/NOM`. La base remplacée est conservée.
   Attention : ce qui a été fait depuis (comptes, abonnements) n'est plus visible.
3. Base d'une entreprise : `docs/RESTAURATION.md`, avec `sudo vorpal compose exec worker python scripts/g4_restore.py ...`.

## 7. Serveur perdu

1. Installez un serveur neuf, mais **avant** l'installation replacez votre copie des secrets :
   `sudo install -D -m 600 vorpal-secrets.env /etc/vorpal/vorpal.env`.
2. Installez (étape 2), rebranchez la copie hors serveur (étape 3.2).
3. Restaurez la base de contrôle : copiez le dernier fichier de `controle/` du stockage, puis
   `sudo vorpal restaurer-controle FICHIER`.
4. Recopiez les dossiers des entreprises du stockage vers les sauvegardes locales, puis suivez
   `docs/RESTAURATION.md`. **Cette procédure de reprise complète n'a pas encore été essayée : à répéter à blanc.**

## 8. Disque plein

`df -h /` montre la place libre. `sudo docker builder prune -f` libère le cache de construction. Les
journaux des conteneurs sont limités à 30 Mo par service.

## 9. Mémoire

Mesurée le 26/12/2026 dans des conteneurs d'essai sur une machine de développement (4 Go), avec des images
de substitution : **ce ne sont pas les chiffres de votre serveur**. Sur le serveur, lancez
`sudo bash /opt/vorpal-current/deploy/mesure.sh` avec au moins une entreprise et remplissez la dernière colonne.

| Mesure (Mio) | Essai de développement | Votre VPS |
|---|---|---|
| PostgreSQL au repos | 47 | |
| API au repos | 78 | |
| Worker au repos | 69 | |
| Proxy au repos | 12 | |
| Total des services au repos | 206 | |
| Par connexion PostgreSQL | 1,6 | |
| Première entreprise ouverte, API (chargement des modules compris) | 14 | |
| Première entreprise ouverte, PostgreSQL | 4 | |

Ces chiffres ne comptent ni le système ni Docker lui-même. Si la mémoire manque, baissez
`VORPAL_TENANT_MAX_CONTEXTS` dans `/etc/vorpal/vorpal.env`, puis `sudo vorpal compose up -d`.
