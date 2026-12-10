# D7 — Flux de changements (`GET /api/v1/changes`)

Pour un client hors ligne (cahier §5.7, modèle B) : « qu'est-ce qui a changé depuis ma dernière synchronisation ? ».
Le flux donne des **pointeurs** (quelle entité, quelle opération, quelle version) ; le client relit l'entité par sa route
de lecture D5. Décision et preuves : `docs/adr/ADR-021.md`.

## Requête

`GET /api/v1/changes?since=<curseur>&limit=<n>`

| Paramètre | Rôle |
|---|---|
| `since` | Curseur opaque reçu dans `next_cursor`. **Absent = depuis le début** : rejeu complet de l'état courant. |
| `limit` | 1 à 200, 50 par défaut (même plafond que les listes D3). Hors bornes : 422 `validation_error`. |

Session valide (cookie, comme toute route D2). L'entreprise est celle **de la session** ; aucun paramètre ne la choisit.

## Réponse (200)

```json
{
  "items": [
    {"seq": 41, "entity_type": "customer", "id": "C-001", "op": "upsert", "version": 3,
     "updated_at": "2026-12-09T08:15:00.123456Z", "deleted_at": null, "href": "/api/v1/customers/C-001"},
    {"seq": 42, "entity_type": "invoice", "id": "F-009", "op": "delete", "version": 2,
     "updated_at": "2026-12-09T08:16:10.000000Z", "deleted_at": "2026-12-09T08:16:10.000000Z",
     "href": "/api/v1/invoices/F-009"}
  ],
  "next_cursor": "…",
  "has_more": false
}
```

| Champ d'une entrée | Sens |
|---|---|
| `seq` | Position dans le journal de l'entreprise. Strictement croissante, **pas nécessairement consécutive** (des transactions annulées ou des entrées compactées laissent des trous). Ne jamais compter sur `seq+1`. |
| `entity_type` | `customer`, `payment`, `invoice` (brouillons compris), `quote`, `order`. |
| `id` | Identifiant de l'entité (celui des routes D5). |
| `op` | `upsert` (créée ou modifiée) ou `delete` (suppression logique, ou physique). |
| `version` | Version de l'entité à l'écriture. Même compteur que l'en-tête `ETag` D3/D5. |
| `updated_at`, `deleted_at` | UTC. `deleted_at` n'est non nul que pour `delete`. |
| `href` | Route de lecture D5 de l'entité (`GET`, permission `ventes.view`). |

Une entrée ne contient **pas** les champs de l'entité. Après `delete`, la route de lecture répond 404 : le client retire
l'entité de son stockage local.

## Protocole de synchronisation

1. **Première synchronisation** : appeler sans `since`, suivre `next_cursor` tant que `has_more` vaut `true`.
2. **Pour chaque entrée, dans l'ordre** : `delete` → supprimer localement ; `upsert` → relire `href` et remplacer
   l'entité locale si sa version est ≥ à celle déjà connue. Si la lecture répond 404, l'entité a été supprimée depuis :
   l'entrée `delete` suivante le confirmera.
3. **Enregistrer le curseur seulement après avoir appliqué la page entière.**
4. **Client à jour** (`has_more: false`) : `next_cursor` est la position actuelle ; le rendre plus tard à `since` donne
   exactement ce qui est arrivé entre-temps (page vide si rien).
5. **Interruption** : repartir du dernier curseur enregistré. Aucune entrée n'est perdue.

### Garanties et déduplication

- Livraison **au moins une fois**, **ordonnée par `seq`**. Pas « exactement une fois » : une page déjà reçue peut l'être de
  nouveau (réponse perdue). Rejouer une page est sans effet si le client applique les entrées comme ci-dessus
  (idempotent : remplacer par l'état relu, ignorer une version plus ancienne). Dédoublonner par `seq`, ou par
  (`entity_type`, `id`, `version`).
- Une même entité peut apparaître plusieurs fois dans une même page (PostgreSQL : une fois par transaction ; SQLite : une
  fois par écriture). Seule la **dernière** entrée d'une entité compte ; elle porte son état final.
- L'ordre est celui de la **validation** des transactions : si une entrée de `seq` N est visible, toutes celles de `seq`
  inférieur le sont aussi. Un client qui a avancé son curseur ne verra jamais apparaître après coup une entrée plus
  ancienne.
- Relire la même page redonne le même contenu tant qu'aucun compactage n'a eu lieu entre-temps (le compactage retire des
  entrées remplacées ; la dernière entrée de chaque entité reste).

## Curseur expiré : 410 `cursor_expired`

```json
{"status": 410, "code": "cursor_expired", "reason": "horizon", "action": "full_resync", "detail": "…"}
```

Le client doit **repartir d'une synchronisation complète** (sans `since`, en vidant d'abord son stockage local pour ces
types). `reason` :

| `reason` | Cause |
|---|---|
| `horizon` | Des marqueurs de suppression plus vieux que la rétention (90 jours par défaut) ont été purgés **depuis l'émission du curseur**, et le curseur est antérieur à la position purgée : le client pourrait avoir manqué une suppression. |
| `scope_changed` | Les droits de l'utilisateur ou les modules actifs ont changé : l'ensemble des types visibles n'est plus celui du curseur. |
| `ahead` | Le curseur est en avance sur le journal (base restaurée à un état plus ancien). |

Un compactage qui ne retire que des entrées **remplacées** ne fait **jamais** expirer un curseur. Une synchronisation complète démarrée **après** une purge n'est pas affectée : son curseur reste valable de page en page (le curseur mémorise le nombre de purges au moment de son émission) ; seule une purge survenant **pendant** la synchronisation l'invalide.

## Erreurs

| Statut | `code` | Cas |
|---|---|---|
| 400 | `invalid_cursor` | Curseur illisible, falsifié, ou émis pour une autre entreprise. |
| 401 | `unauthenticated` (code D2) | Pas de session. |
| 403 | `permission_denied` | Aucune permission de lecture sur un type suivi. |
| 410 | `cursor_expired` | Voir ci-dessus. |
| 422 | `validation_error` | `limit` hors bornes. |
| 503 | `changes_not_ready` | Un module actif n'a pas son suivi posé : l'exploitation doit lancer `scripts/d7_migrate_tenants.py`. |
| 503 | `tenant_schema_outdated` | Base d'entreprise antérieure à D7 : même remède (aucune migration implicite à l'ouverture). |

## Droits et isolation

- Chaque type est servi seulement si **son module tourne pour l'entreprise** et si l'utilisateur détient **sa permission de
  lecture** (`ventes.view` pour les cinq types actuels, déclarée dans `data/change_entities.json`).
- Module désactivé : aucune entrée divulguée (200 avec `items: []`).
- Le curseur est signé (HMAC, `CursorCodec` de D3), lié à l'entreprise et à l'empreinte des types visibles.

## Exploitation

- **Nouvelle entreprise** : le provisionnement pose le suivi (schéma Plateforme v2 + triggers sur les tables des modules).
- **Entreprises déjà provisionnées** : `python scripts/d7_migrate_tenants.py [--dry-run] [--tenant SLUG …]`. Idempotent,
  reprenable, rapport par entreprise, code de sortie 1 si une entreprise échoue. Pose les triggers et amorce une entrée par
  ligne existante, dans une transaction par table (la table est verrouillée en écriture quelques instants : à lancer hors
  pic).
- **Module activé après le provisionnement** : relancer `d7_migrate_tenants.py` (sinon 503 `changes_not_ready`).
- **Compactage** : `python scripts/d7_compact_changes.py`. Rétention des marqueurs de suppression :
  `VORPAL_CHANGES_TOMBSTONE_DAYS` (90 par défaut, 1 à 3650).
- **En cas d'échec d'une migration** : la transaction de l'entité en cours est annulée (aucune demi-installation) ; corriger la
  cause (le rapport la nomme) et relancer : les entités déjà faites sont rapportées `already`, les autres reprennent.

## Limites connues

1. **Solde de facture** : une allocation de paiement ne modifie pas la ligne de la facture (le solde est dérivé). La facture
   n'apparaît pas dans le flux ; l'entrée du **paiement** apparaît. Le client doit relire les factures liées s'il affiche un
   solde, ou les relire à la demande.
2. **Entités enfants** : les lignes (facture, commande, devis) et lettrages ne sont pas des entités suivies ; ils voyagent avec
   leur parent, dont la version est toujours incrémentée par les services Ventes (vérifié). Une écriture SQL directe sur une
   table enfant, sans toucher au parent, n'est pas vue.
3. **Couplage par les noms de tables** : le suivi observe `ventes_*` par triggers ; un renommage de table ou de colonne de
   synchronisation par Ventes doit s'accompagner de la mise à jour de `change_entities.json` et d'une relance de la
   migration (l'installation refuse une table sans `id`, `version`, `updated_at`, `deleted_at`).
4. **Coût en écriture** : PostgreSQL sérialise les validations de transactions qui touchent une table suivie (verrou de la ligne
   de tête, tenu le temps du commit). Négligeable pour une PME ; une mise à jour de masse produit autant d'événements différés
   que de lignes.
5. **TRUNCATE** n'est pas capté. La protection contre `UPDATE`/`DELETE` du journal vaut contre les bogues applicatifs, pas
   contre le rôle propriétaire de la base (qui peut supprimer les triggers).
6. **Une suppression physique** (jamais faite par Ventes, qui supprime logiquement) produit une entrée `delete` portant la
   dernière version connue.
7. **Une panne du journal rend les écritures métier impossibles** (choix assumé : jamais de divergence silencieuse). Sous
   PostgreSQL l'erreur se manifeste au `COMMIT`.
8. Les cinq types partagent la permission `ventes.view` : le passage de `scope_changed` par un changement de **permission**
   n'est testé qu'au travers du changement de modules actifs et de l'empreinte (test unitaire).
