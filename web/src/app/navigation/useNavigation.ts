import { useQuery } from "@tanstack/react-query";

import { ApiProblem } from "@/api/problem";
import type { components } from "@/api/schema";
import { useApi } from "@/app/api-context";
import { useOfflineService } from "@/offline/context";
import { isUnreachable } from "@/offline/service";

export type NavigationData = components["schemas"]["NavigationOut"];
export type NavigationModule = components["schemas"]["NavigationModuleOut"];

/** Clé du cache : une entrée PAR entreprise (slug), jamais partagée d'une entreprise à l'autre. */
export const navigationKey = (companySlug: string) => ["navigation", companySlug] as const;

/**
 * Navigation disponible pour la session, d'après le SERVEUR (modules actifs de l'entreprise, droits de l'utilisateur).
 * Pas de relecture au retour d'onglet ni périodique : la relecture de la session (E3) l'invalide si les droits changent.
 */
export function useNavigation(companySlug: string) {
  const { http } = useApi();
  const offline = useOfflineService();
  return useQuery({
    networkMode: "offlineFirst",
    queryKey: navigationKey(companySlug),
    queryFn: async ({ signal }): Promise<NavigationData> => {
      let data: NavigationData | undefined;
      try {
        ({ data } = await http.GET("/api/v1/navigation", { signal }));
      } catch (error) {
        // J1 : hors ligne, le menu vient de l'instantané de la même entreprise.
        const cached = isUnreachable(error) ? (await offline?.read())?.snapshot.navigation : undefined;
        data = (cached ?? undefined) as NavigationData | undefined;
        if (data === undefined) throw error;
      }
      if (data === undefined) {
        throw new ApiProblem(200, "unexpected_response");
      }
      // Garde-fou : la réponse doit être celle de l'entreprise de cette clé. Une réponse tardive d'une autre
      // entreprise (changement d'entreprise, autre onglet) est écartée, jamais rangée sous la mauvaise clé.
      if (data.entreprise !== companySlug) {
        throw new ApiProblem(200, "navigation_company_mismatch");
      }
      return data;
    },
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  });
}

/**
 * Ce que la barre latérale montre : les modules du serveur, réduits à leurs entrées dont l'écran EXISTE (routes
 * réellement montées, issues du registre des écrans). Un module sans aucun écran implémenté disparaît.
 */
export function displayableModules(
  data: NavigationData,
  implemented: ReadonlySet<string>,
): NavigationModule[] {
  return data.modules
    .map((module) => ({ ...module, items: module.items.filter((item) => implemented.has(item.route)) }))
    .filter((module) => module.items.length > 0);
}
