import { frVentesCustomers } from "./ventes.customers.fr";
import { frVentesPayments } from "./ventes.payments.fr";
import { frVentesInvoices } from "./ventes.invoices.fr";
import { frVentesInvoiceForm } from "./ventes.invoice-form.fr";
import { frVentesUnpaid } from "./ventes.unpaid.fr";

export const frVentes = {
  state: {
    draft: "Brouillon",
    issued: "Émise",
    paid: "Payée",
    overdue: "En retard",
    cancelled: "Annulée",
    credit_note: "Avoir",
    rejected: "Rejetée",
    active: "Actif",
    inactive: "Inactif",
    alertMark: "!",
  },
  readOnly: {
    banner: "Abonnement en lecture seule : la consultation reste possible, les modifications sont bloquées.",
    reason: "Indisponible : abonnement en lecture seule.",
    noPermission: "Vous n’avez pas le droit d’effectuer cette action.",
  },
  list: {
    loading: "Chargement…",
    empty: "Aucun élément à afficher.",
    error: "La liste n’a pas pu être chargée.",
    retry: "Réessayer",
    loadMore: "Charger plus",
  },
  confirm: {
    cancel: "Annuler",
    confirm: "Confirmer",
  },
  customers: frVentesCustomers,
  payments: frVentesPayments,
  invoices: frVentesInvoices,
  invoiceForm: frVentesInvoiceForm,
  unpaid: frVentesUnpaid,
} as const;

export const frVentesErrors = {
  customer_inactive: "Ce client est désactivé : aucune nouvelle facture. Ses factures émises restent payables.",
  subscription_read_only: "Abonnement en lecture seule : modification impossible.",
  version_conflict: "Cet élément a été modifié entre-temps. Rechargez-le puis recommencez.",
  precondition_required: "La version de l’élément est requise. Rechargez la page.",
  invalid_if_match: "La version envoyée est invalide. Rechargez la page.",
  if_match_unsupported: "Cette opération ne gère pas le contrôle de version.",
  idempotency_in_progress: "La même demande est déjà en cours. Patientez puis réessayez.",
  idempotency_key_required: "La demande est incomplète. Recommencez.",
  idempotency_key_reuse: "Cette demande a déjà été envoyée avec d’autres données. Recommencez.",
  invalid_idempotency_key: "La demande est invalide. Recommencez.",
  duplicate_id: "Cet élément existe déjà.",
  invalid_filter: "Ce filtre n’est pas accepté.",
  invalid_sort: "Ce tri n’est pas accepté.",
  invalid_query: "Cette recherche n’est pas valide.",
  invalid_limit: "Le nombre de lignes demandé n’est pas valide.",
  invalid_cursor: "La liste a changé. Rechargez-la.",
  cursor_expired: "La liste a expiré. Rechargez-la.",
  xlsx_too_large: "Export Excel trop volumineux : affinez les filtres.",
  xlsx_unavailable: "L’export Excel n’est pas disponible sur ce serveur.",
  pdf_unavailable: "Le PDF n’est pas disponible sur ce serveur.",
  module_unavailable: "Le module Ventes n’est pas disponible pour cette entreprise.",
  sales_not_found_error: "Élément introuvable.",
  sales_validation_error: "Les données ne respectent pas les règles de vente.",
  sales_conflict_error: "L’opération est impossible dans l’état actuel.",
  sales_compliance_error: "L’opération n’est pas conforme.",
} as const;
