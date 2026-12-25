# Rapport G4 : restauration vérifiée

## Livré
Vérification (base jetable), restauration (bascule avec ancienne base conservée), retour arrière,
reprise après coupure, vérification planifiée, alerte et métrique, job CI, procédure.
Décisions : ADR-041. Ni le Core ni les modules métier ne sont modifiés.

Écart à connaître : la bascule renomme les bases au lieu de changer `nom_base` (ADR-041, point 5).

## Exécuté par Claude (Python 3.12, serveur PostgreSQL 16)
- `test_g4_restore.py` : 25 réussis avec les clients 16, 17 et 18.
- G4, G3, G5, G2, C4 et architecture ensemble : 250 réussis.
- `ruff check .` et `mypy --strict` (`vorpal`, test et script G4) : propres.

## Non exécuté par Claude, à valider
Suite pytest complète, CI GitHub, Docker réel (donc `scripts/pg16_docker` et `verify_g4.sh` avec un
vrai conteneur), Python 3.11, Kali, vrai stockage distant.

## Limites
- Un appareil hors ligne qui se resynchronise longtemps après une restauration peut ne pas détecter
  que son curseur est périmé : prévoir une resynchronisation complète.
- Base de contrôle non sauvegardée.
- `kill -9` peut laisser un dump en clair dans `/tmp/vorpal-backup-*`.
- Le module `dgi`, que la fabrique par défaut ne sait pas instancier, serait refusé s'il figurait
  dans une sauvegarde.
- La restauration d'essai (`--dry-run`) ne change pas le statut.
