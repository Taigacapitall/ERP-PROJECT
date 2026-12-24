export const frVentesUnpaid = {
  title: "Impayés",
  listTitle: "Factures impayées",
  exportName: "impayés",
  overdueOnly: "Échéance dépassée",
  asOf: "À la date du",
  empty: { title: "Aucun impayé", body: "Toutes les factures émises sont réglées." },
  columns: {
    number: "N°",
    customer: "Client",
    due: "Échéance",
    days: "Jours de retard",
    total: "Total",
    paid: "Payé",
    balance: "Solde",
  },
} as const;
