# Restaurer une entreprise en cas de panne

Prérequis : variables de G3 (dont la **clé maître**), `VORPAL_CONTROL_DATABASE_URL`,
`VORPAL_ADMIN_DATABASE_URL`, base de contrôle disponible.

Client PostgreSQL : si les outils de l'hôte posent problème, utiliser ceux du conteneur :

    export VORPAL_PG_DUMP="$PWD/scripts/pg16_docker/pg_dump"
    export VORPAL_PG_RESTORE="$PWD/scripts/pg16_docker/pg_restore"

1. Trouver la sauvegarde : `python scripts/g3_backup.py lister SLUG`
2. Simuler (rien ne change) : `python scripts/g4_restore.py restaurer ID --dry-run`
3. Basculer : `python scripts/g4_restore.py restaurer ID --confirmer SLUG`
4. Si « MAINTENANCE CONSERVÉE » : lancer la commande `migrate-tenants` affichée.
5. Contrôler dans l'application. Pour annuler : `python scripts/g4_restore.py revenir SLUG --confirmer SLUG`

## Si la commande a été tuée (coupure de courant, `kill -9`)

    python scripts/g4_restore.py reprendre SLUG

Elle rouvre la base servie, détruit les bases temporaires et lève la maintenance si le schéma est à jour.
Après une coupure brutale, effacer aussi les dossiers `vorpal-backup-*` du dossier temporaire
(`/tmp`) : ils peuvent contenir un dump **en clair**.

## Anciennes bases

`python scripts/g4_restore.py bases SLUG` les liste. Elles occupent du disque et ne sont jamais
supprimées automatiquement. Après validation : `DROP DATABASE "nom";` en administrateur.
Pour en consulter une : `ALTER DATABASE "nom" ALLOW_CONNECTIONS true;`

## Attention

- Tout ce qui a été saisi après la sauvegarde est absent de la base restaurée (il reste dans l'ancienne).
- Faire resynchroniser les appareils hors ligne après une restauration.
- La base de contrôle n'est pas sauvegardée par G3 ni G4.
