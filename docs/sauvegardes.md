# Sauvegardes : mise en service et panne

## Mise en service
1. Client PostgreSQL 16 ou plus sur l'hôte (`pg_dump --version`).
2. `VORPAL_BACKUP_DIR` (local) et `VORPAL_BACKUP_OFFSITE_DIR` (stockage distant monté : sshfs, rclone, NFS).
3. Une seule fois, stockage monté : `touch "$VORPAL_BACKUP_OFFSITE_DIR/.vorpal-hors-serveur"`.
4. Copier la clé maître HORS du serveur. Sans elle, aucune sauvegarde n'est lisible.
5. `python scripts/g3_backup.py sauvegarder --toutes`, puis laisser tourner le worker (01:00 UTC).

## En cas de panne
- `lister SLUG` puis `controler ID` : la sauvegarde est-elle lisible ?
- La restauration vérifiée et la bascule arrivent avec G4. Ne restaurez jamais par-dessus la base en service.
- Une sauvegarde n'est « fiable » qu'après la vérification de G4.
- La base de contrôle n'est PAS couverte par G3 : sauvegardez-la à part.
