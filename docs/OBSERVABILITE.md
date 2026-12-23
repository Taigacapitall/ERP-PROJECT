# Observabilité (G5)

## Journaux
JSON, une ligne par événement, sur la sortie standard (API et `python -m vorpal.plateforme.jobs run`).
Niveau : `VORPAL_LOG_LEVEL` (INFO par défaut). Un utilisateur signale une erreur avec sa référence
`request_id` : cherchez-la dans les journaux. Les sondes réussies ne sont pas journalisées.

## Métriques
Désactivées (404) tant que `VORPAL_METRICS_TOKEN` (16 caractères au moins) n'est pas défini.

    curl -H "Authorization: Bearer $VORPAL_METRICS_TOKEN" http://127.0.0.1:8000/metrics

`VORPAL_DISK_PATH` : dossier dont l'espace libre est mesuré (par défaut, le dossier courant).
Les compteurs sont propres à un processus : lancez **un seul** processus API (pas de `--workers`).

## État en une commande
    python scripts/g5_status.py --api-url http://127.0.0.1:8000

Code 0 : sain. Code 1 : anomalie (base, tâches mortes, file de plus de 15 min, disque sous 10 %, sondes).
Code 2 : configuration absente.

## Alertes automatiques
Choisissez un canal ou les deux :

| Variable | Rôle |
|---|---|
| `VORPAL_ALERT_WEBHOOK_URL` | adresse https d'un webhook Slack, Mattermost ou Discord |
| `VORPAL_ALERT_SMTP_HOST`, `_SMTP_PORT` (587 ou 465), `_SMTP_USER`, `_SMTP_PASSWORD` | serveur de courriel |
| `VORPAL_ALERT_FROM`, `VORPAL_ALERT_TO` | expéditeur et destinataires (séparés par des virgules) |

    python scripts/g5_status.py --test-alert
    python scripts/g5_status.py --watch 60 --api-url http://127.0.0.1:8000

Le mode `--watch` doit tourner comme un service à part (redémarré avec le serveur), distinct du worker :
il signale justement un worker arrêté. Une alerte part au changement, un rappel toutes les 6 heures,
puis un message de rétablissement.

**Limite** : si tout le serveur tombe, rien sur ce serveur ne peut prévenir. Ajoutez une surveillance
extérieure de `https://votre-domaine/readyz`.
