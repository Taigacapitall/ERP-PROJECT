export const frAchats = {
  suppliers: { title: "Fournisseurs" },
  orders: { title: "Commandes d’achat" },
  invoices: { title: "Factures fournisseurs" },
  debts: { title: "Dettes fournisseurs" },
  name: "Nom", nif: "NIF", currency: "Devise", status: "Statut", action: "Action", supplier: "Fournisseur",
  addSupplier: "Ajouter le fournisseur", addOrder: "Créer la commande", addInvoice: "Enregistrer la facture",
  addLine: "Ajouter une ligne", line: "Ligne {{number}}", item: "Code article", designation: "Désignation",
  quantity: "Quantité", price: "Prix unitaire HT", number: "Numéro", date: "Date", due: "Échéance",
  total: "Total TTC", order: "Commande reçue", reference: "Référence fournisseur", choose: "Choisir…",
  active: "Actif", inactive: "Désactivé", activate: "Réactiver {{name}}", deactivate: "Désactiver {{name}}",
  confirm: "Confirmer {{number}}", cancel: "Annuler {{number}}", receive: "Réceptionner {{number}}",
  receipt: "Réception de marchandises", saveReceipt: "Valider la réception", close: "Fermer",
  receivedQuantity: "{{item}} : quantité reçue maintenant (déjà {{received}} sur {{ordered}})",
  invoicedQuantity: "{{item}} : quantité facturée (reçu : {{received}})",
  debtsNote: "Total des factures enregistrées et non annulées. Les paiements fournisseurs ne sont pas gérés.",
  loading: "Chargement…", empty: "Rien à afficher.", more: "Charger plus",
  statuses: {
    DRAFT: "Brouillon", CONFIRMED: "Confirmée", PARTIALLY_RECEIVED: "Partiellement reçue", RECEIVED: "Reçue",
    CANCELLED: "Annulée", RECORDED: "Enregistrée",
  },
};
export const frAchatsErrors = {
  purchase_validation: "Saisie d’achat refusée : vérifiez les champs.",
  purchase_conflict: "Opération impossible : quantité, prix, référence ou statut incompatible.",
  purchase_not_found: "Élément d’achat introuvable.",
};
