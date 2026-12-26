# Rapport G6 : packaging et déploiement VPS

## Prérequis
G3, G5 et G4 sont dans `main` (PR #46 pour G4). Le zip du projet fourni était antérieur à cette fusion :
le travail est basé sur le `main` de GitHub.

## Livré
`deploy/` (Dockerfile, compose de production, Caddyfile, installation VPS, mise à jour, retour arrière,
envoi reprenable, mesure mémoire, essai complet), commandes d'exploitation, `docs/INSTALLATION.md`,
ADR-042, job CI. Le compose de développement existant (`docker-compose.yml`) est inchangé.

## Découvert et corrigé
1. Aucun moyen d'activer la 2FA : le propriétaire créé à l'installation ne pouvait pas travailler.
2. Avec un administrateur non superutilisateur, la reprise d'un provisionnement échouait (`ALTER ROLE`).
3. Dans le même cas, des suppressions et bascules de bases échouaient par intermittence (autovacuum).

## Exécuté par Claude
- `deploy/essai-local.sh` : réussi (37 contrôles), en utilisateur normal et en root, avec un vrai
  `docker compose` mais des **images de base de substitution** (Docker Hub inaccessible) : PostgreSQL 16,
  Node 22.24 et **Caddy 2.6.2**, Python 3.12 au lieu de 3.11. Les images officielles seront essayées par la CI.
- G3 et G4 avec l'administrateur non superutilisateur (après correction) : seul échoue
  `test_corrupted_database_is_refused[_break_audit]`, qui exige un superutilisateur pour falsifier l'audit.
- `apply_g6.sh` deux fois sur un clone propre, puis `verify_g6.sh` (utilisateur normal, terminal, chemin avec
  espace) : `TOUT EST VERT`, mêmes images de substitution.
- `test_g6_deploiement.py`, provisionnement, architecture ; `ruff check .` ; `mypy --strict` (`vorpal`,
  scripts et test G6).

## Non exécuté, à valider
Suite pytest complète, CI GitHub, images officielles, `verify_g6.sh` sur Kali, vrai VPS (certificat public,
`installer-vps.sh` : paquets, pare-feu, swap, cron), redémarrage de la machine (seul l'arrêt puis
démarrage des conteneurs est essayé), `envoyer.sh` vers un serveur, montage sshfs, reprise sur serveur neuf.

## Limites
- La « mise à jour depuis la version précédente » est simulée : même code retagué, puis base de contrôle
  reculée d'une révision et remontée. Aucune version n'a encore été déployée.
- Jalon J2 non atteint tant que le VPS réel n'est pas installé et mesuré.
