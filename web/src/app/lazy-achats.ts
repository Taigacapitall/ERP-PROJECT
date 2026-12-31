// Les écrans Achats sont chargés à la première visite.
import { lazy } from "react";

export const SuppliersScreen = lazy(async () => ({ default: (await import("@/features/achats/SuppliersScreen")).SuppliersScreen }));
export const PurchaseOrdersScreen = lazy(async () => ({ default: (await import("@/features/achats/OrdersScreen")).OrdersScreen }));
export const SupplierInvoicesScreen = lazy(async () => ({ default: (await import("@/features/achats/InvoicesScreen")).SupplierInvoicesScreen }));
export const DebtsScreen = lazy(async () => ({ default: (await import("@/features/achats/DebtsScreen")).DebtsScreen }));
