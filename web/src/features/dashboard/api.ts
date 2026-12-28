import type { ApiClient } from "@/api/client";
import { ApiProblem } from "@/api/problem";
import type { components } from "@/api/schema";

type Schemas = components["schemas"];
export type Dashboard = Schemas["DashboardOut"];
export type Sales = Schemas["SalesOut"];
export type SalesTotals = Schemas["SalesTotalsOut"];
export type Period = Dashboard["periode"]["code"];

export const PERIODS: readonly Period[] = ["jour", "semaine", "mois", "annee"];

export async function getDashboard(api: ApiClient, period: Period, signal: AbortSignal): Promise<Dashboard> {
  const { data } = await api.http.GET("/api/v1/dashboard", { params: { query: { period } }, signal });
  if (data === undefined) throw new ApiProblem(0, "unexpected_response");
  return data;
}
