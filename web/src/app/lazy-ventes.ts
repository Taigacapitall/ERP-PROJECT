// Les écrans Ventes sont chargés à la première visite : ils ne pèsent pas sur la connexion ni sur l'accueil.
import { lazy } from "react";

export const CustomersScreen = lazy(async () => ({
  default: (await import("@/features/ventes/customers/CustomersScreen")).CustomersScreen,
}));
export const InvoicesScreen = lazy(async () => ({
  default: (await import("@/features/ventes/invoices/InvoicesScreen")).InvoicesScreen,
}));
export const PaymentsScreen = lazy(async () => ({
  default: (await import("@/features/ventes/payments/PaymentsScreen")).PaymentsScreen,
}));
export const UnpaidScreen = lazy(async () => ({
  default: (await import("@/features/ventes/unpaid/UnpaidScreen")).UnpaidScreen,
}));
