// Textes de l'écran d'import (fr).
export const frImports = {
  "title": "Importer des données",
  "loading": "Chargement…",
  "retry": "Réessayer",
  "back": "Retour aux imports",
  "forbidden": "Vous n’avez pas le droit d’importer des données. Demandez-le à un administrateur.",
  "offline": "Connexion perdue : les actions d’import sont désactivées jusqu’au retour du réseau.",
  "readOnly": "Abonnement en lecture seule : aucun import n’est possible.",
  "noTemplate": "Aucun module ouvert à votre compte n’accepte d’import.",
  "new": {
    "title": "Nouvel import",
    "template": "Type de données",
    "mode": "Lignes déjà existantes",
    "download": "Télécharger le modèle Excel",
    "file": "Fichier à importer (Excel ou CSV)"
  },
  "modes": {
    "add_only": "Ne pas les modifier",
    "update": "Les mettre à jour"
  },
  "columns": {
    "title": "Correspondance des colonnes",
    "field": "Champ",
    "column": "Colonne du fichier",
    "for": "Colonne pour {{field}}",
    "required": "(obligatoire)",
    "none": "Ne pas importer",
    "unnamed": "Colonne {{number}}",
    "ambiguous": "À vérifier, plusieurs colonnes possibles : {{fields}}.",
    "ignored": "Colonnes ignorées : {{columns}}.",
    "missing": "Champs obligatoires sans colonne : {{fields}}.",
    "prepare": "Préparer l’aperçu",
    "preparing": "Analyse en cours…"
  },
  "counts": {
    "total": "Lignes lues",
    "warnings": "Avec avertissement",
    "blank": "Lignes vides"
  },
  "actions": {
    "create": "À créer",
    "update": "À mettre à jour",
    "skip": "Ignorée",
    "reject": "En erreur"
  },
  "table": {
    "line": "Ligne",
    "code": "Code",
    "name": "Nom",
    "action": "Action",
    "details": "Détails",
    "result": "Résultat"
  },
  "preview": {
    "lines": "Aperçu des lignes",
    "filter": "Filtrer les lignes",
    "all": "Toutes",
    "empty": "Aucune ligne pour ce filtre.",
    "difference": "{{field}} : « {{before}} » devient « {{after}} »",
    "emptyValue": "vide",
    "fieldProblem": "{{field}} : {{message}}",
    "noRight": "Vous n’avez pas le droit de créer ces données : la confirmation est impossible avec votre compte.",
    "nothing": "Aucune ligne à créer ou à mettre à jour.",
    "confirm": "Importer les lignes ({{count}})",
    "confirmTitle": "Confirmer l’import",
    "confirmBody": "Créations : {{create}}. Mises à jour : {{update}}. Les lignes en erreur ne seront pas importées. Cette action écrit dans vos données.",
    "confirmAction": "Confirmer",
    "report": "Télécharger le rapport CSV",
    "cancel": "Annuler le lot",
    "cancelTitle": "Annuler ce lot ?",
    "cancelBody": "Rien ne sera importé. Il faudra renvoyer le fichier."
  },
  "severity": {
    "error": "Erreur : {{message}}",
    "warning": "Avertissement : {{message}}"
  },
  "batch": {
    "title": "{{name}} — {{state}}",
    "expired": "Cet aperçu a expiré et ne peut plus être confirmé. Renvoyez le fichier.",
    "cancelled": "Ce lot a été annulé. Rien n’a été importé."
  },
  "states": {
    "validating": "Analyse en cours",
    "ready": "À confirmer",
    "cancelled": "Annulé",
    "expired": "Expiré",
    "running": "Import en cours",
    "succeeded": "Terminé",
    "partial": "Partiel",
    "failed": "Échoué"
  },
  "execution": {
    "refresh": "Actualiser l’avancement",
    "progress": "Avancement",
    "ratio": "{{processed}} sur {{total}}",
    "queued": "En attente de démarrage. Actualisez pour suivre ; vous pouvez quitter cette page et revenir plus tard.",
    "running": "Import en cours. Actualisez pour suivre ; vous pouvez quitter cette page et revenir plus tard.",
    "succeeded": "Toutes les lignes prévues ont été importées.",
    "partial": "Une partie des lignes n’a pas été importée.",
    "failed": "Aucune ligne n’a été importée.",
    "restart": "Relancer si l’import n’avance pas",
    "resume": "Reprendre les lignes non importées",
    "report": "Télécharger le résultat CSV",
    "lines": "Résultat par ligne"
  },
  "results": {
    "done": "Importées",
    "conflict": "En conflit",
    "failed": "Refusées",
    "pending": "En attente",
    "not_executed": "Non exécutée",
    "skipped": "Ignorée",
    "rejected": "Écartée à l’aperçu"
  },
  "recent": {
    "title": "Imports récents",
    "empty": "Aucun import récent.",
    "date": "Date",
    "rows": "Lignes",
    "state": "État",
    "actions": "Actions",
    "open": "Ouvrir",
    "openOne": "Ouvrir l’import {{name}} du {{date}}"
  },
  "pager": {
    "label": "Pages",
    "previous": "Page précédente",
    "next": "Page suivante",
    "page": "Page {{page}}"
  },
  "problems": {
    "required": "champ obligatoire vide",
    "too_long": "valeur trop longue",
    "invalid_number": "nombre invalide (exemples : 12 ou 12,5)",
    "invalid_integer": "nombre entier, 0 ou plus, attendu",
    "out_of_range": "valeur hors limites",
    "too_many_decimals": "trop de décimales pour cet article",
    "invalid_currency": "devise non prise en charge (USD ou CDF)",
    "formula_error": "la cellule contient une erreur de calcul",
    "contact_name_required": "le nom du contact est obligatoire",
    "duplicate_in_file": "plusieurs lignes du fichier désignent le même enregistrement",
    "ambiguous_match": "plusieurs enregistrements correspondent : précisez le code",
    "code_deleted": "code réservé par un enregistrement supprimé",
    "already_exists": "existe déjà : non modifié",
    "unchanged": "existe déjà et rien ne change",
    "possible_duplicate": "un enregistrement de même NIF ou nom existe",
    "matched_by_nif": "sans code : rapproché par le NIF",
    "nif_repeated": "ce NIF figure sur plusieurs lignes",
    "invalid_email": "adresse e-mail à vérifier",
    "inactive_record": "l’enregistrement existant est désactivé",
    "field_not_updatable": "champ non modifiable : valeur ignorée",
    "contact_not_updatable": "contacts fournisseur non modifiables : valeur ignorée"
  },
  "reasons": {
    "already_exists": "Un enregistrement de ce code existe déjà.",
    "changed_since_preview": "L’enregistrement a changé depuis l’aperçu.",
    "invalid_value": "Une valeur est refusée.",
    "refused_by_rule": "Refusé par une règle métier.",
    "rejected_by_database": "Refusé par la base de données.",
    "permission_revoked": "Les droits nécessaires ont été retirés.",
    "company_unavailable": "L’entreprise n’accepte plus d’écriture.",
    "module_unavailable": "Le module n’est plus disponible.",
    "execution_error": "Erreur technique : reprenez l’import."
  },
  "fileWarnings": {
    "macros_ignored": "Les macros du fichier ont été ignorées.",
    "formulas_without_value": "Certaines formules n’ont pas de valeur enregistrée.",
    "formula_errors": "Des cellules contiennent une erreur de calcul.",
    "precision_risk": "Des nombres très longs ont pu perdre en précision dans Excel."
  }
};

export const frImportsErrors = {
  "ambiguous_separator": "Impossible de reconnaître le séparateur de colonnes du fichier.",
  "analysis_timeout": "L’analyse du fichier est trop longue : fichier refusé.",
  "archive_rejected": "Ce classeur est refusé pour des raisons de sécurité.",
  "batch_already_executed": "Ce lot a déjà été exécuté.",
  "batch_cancelled": "Ce lot est annulé.",
  "batch_expired": "Ce lot a expiré. Renvoyez le fichier.",
  "batch_not_found": "Lot d’import introuvable.",
  "batch_not_ready": "Ce lot n’est pas prêt.",
  "batch_running": "Ce lot est en cours d’import.",
  "cell_too_long": "Une cellule du fichier est trop longue.",
  "file_too_large": "Le fichier est trop volumineux.",
  "file_unreadable": "Le fichier est illisible ou endommagé.",
  "import_storage_failed": "Le lot n’a pas pu être enregistré. Réessayez.",
  "invalid_mapping": "La correspondance des colonnes est invalide.",
  "invalid_upload": "Envoi invalide : choisissez un seul fichier.",
  "no_data_rows": "Le fichier ne contient aucune ligne de données.",
  "nothing_to_import": "Il n’y a rien à importer dans ce lot.",
  "server_busy": "Le serveur analyse déjà d’autres fichiers. Réessayez dans un instant.",
  "support_import_forbidden": "L’accès de support ne permet pas d’importer.",
  "template_not_found": "Ce modèle d’import n’est pas disponible.",
  "too_many_columns": "Le fichier a trop de colonnes.",
  "too_many_open_batches": "Trop de lots en attente. Confirmez-en ou annulez-en un.",
  "too_many_rows": "Le fichier a trop de lignes (50 000 au plus).",
  "upload_timeout": "L’envoi du fichier a été trop long. Réessayez."
};
