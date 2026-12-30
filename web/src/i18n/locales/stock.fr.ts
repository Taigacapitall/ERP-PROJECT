// Textes du module Stock (fr).
export const frStock = {
  "code": "Code",
  "name": "Désignation",
  "unit": "Unité",
  "currency": "Devise",
  "onHand": "En stock",
  "threshold": "Seuil d’alerte",
  "state": "État",
  "actions": "Actions",
  "active": "Actif",
  "inactive": "Désactivé",
  "edit": "Modifier",
  "deactivate": "Désactiver",
  "reactivate": "Réactiver",
  "more": "Afficher la suite",
  "save": "Enregistrer",
  "choose": "Choisir",
  "confirm": "Confirmer",
  "number": "Numéro",
  "date": "Date",
  "type": "Type",
  "item": "Article",
  "warehouse": "Entrepôt",
  "target": "Entrepôt de destination",
  "quantity": "Quantité",
  "unitCost": "Coût unitaire",
  "change": "Variation",
  "after": "Solde",
  "reason": "Motif",
  "items": {
    "title": "Articles et entrepôts",
    "heading": "Articles",
    "new": "Nouvel article",
    "edit": "Modifier l’article",
    "help": "Le seuil déclenche une alerte quand le total en stock l’atteint.",
    "empty": "Aucun article.",
    "level": "{{warehouse}} : {{quantity}}"
  },
  "warehouses": {
    "heading": "Entrepôts",
    "code": "Code du nouvel entrepôt",
    "name": "Nom du nouvel entrepôt",
    "add": "Ajouter l’entrepôt"
  },
  "movements": {
    "title": "Mouvements de stock",
    "heading": "Journal des mouvements",
    "new": "Nouveau mouvement",
    "help": "Un mouvement enregistré ne se modifie pas : corrigez par un mouvement inverse.",
    "empty": "Aucun mouvement.",
    "record": "Enregistrer le mouvement"
  },
  "kinds": {
    "receipt": "Entrée",
    "issue": "Sortie",
    "transfer": "Transfert"
  },
  "types": {
    "RECEIPT": "Entrée",
    "ISSUE": "Sortie",
    "TRANSFER_IN": "Transfert reçu",
    "TRANSFER_OUT": "Transfert envoyé",
    "ADJUSTMENT": "Ajustement",
    "REVALUATION": "Revalorisation"
  },
  "statuses": {
    "DRAFT": "En cours",
    "VALIDATED": "Validé",
    "CANCELLED": "Annulé"
  },
  "counts": {
    "title": "Inventaires",
    "heading": "Fiches d’inventaire",
    "empty": "Aucun inventaire.",
    "open": "Ouvrir un inventaire",
    "show": "Voir la fiche",
    "sheet": "Fiche de l’entrepôt {{warehouse}}",
    "atOpening": "À l’ouverture",
    "current": "Solde actuel",
    "counted": "Quantité comptée",
    "countedFor": "Compté pour {{code}}",
    "saved": "Enregistré : {{quantity}}",
    "otherItem": "Autre article trouvé",
    "add": "Ajouter à la fiche",
    "validate": "Valider l’inventaire",
    "cancel": "Annuler l’inventaire",
    "validateHelp": "Chaque ligne comptée remplacera le solde actuel par un mouvement d’ajustement. Action définitive.",
    "cancelHelp": "La fiche sera abandonnée sans toucher au stock.",
    "moved": "Le stock a bougé depuis l’ouverture : vérifiez que les quantités comptées tiennent compte de ces mouvements."
  },
  "alerts": {
    "title": "Alertes de stock",
    "heading": "Articles à réapprovisionner",
    "help": "Articles actifs dont le total est au seuil ou en dessous.",
    "empty": "Aucune alerte."
  }
} as const;

export const frStockErrors = {
  "insufficient_stock": "Stock insuffisant pour cette sortie.",
  "stock_inactive": "Cet article ou cet entrepôt est désactivé.",
  "stock_conflict_error": "Opération impossible dans l’état actuel du stock : doublon, stock restant ou fiche déjà close.",
  "stock_not_found_error": "Article, entrepôt ou fiche introuvable.",
  "stock_validation_error": "Certaines informations de stock sont invalides. Vérifiez les quantités, les décimales et le coût."
} as const;
