import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { ApiClient } from "@/api/client";
import { useApi } from "@/app/api-context";
import { useSession } from "@/features/auth/session/context";

export function useTreasury() {
  const session = useSession();
  const me = session.status === "authenticated" ? session.me : null;
  const readOnly = me?.abonnement?.lecture_seule === true;
  const has = (permission: string) => me?.permissions.includes(`tresorerie.${permission}`) ?? false;
  const can = (permission: string) => !readOnly && has(permission);
  return {
    entrepriseId: me?.entreprise?.id ?? "",
    canReport: has("report"),
    canRecord: can("record"),
    canCount: can("count"),
    canApprove: can("approve"),
    canAdmin: can("admin"),
  };
}

export function useTreasuryQuery<T>(name: readonly unknown[], fetch: (api: ApiClient) => Promise<T>, enabled = true) {
  const api = useApi();
  const { entrepriseId } = useTreasury();
  return useQuery({ queryKey: ["tresorerie", entrepriseId, ...name], queryFn: () => fetch(api), enabled });
}

export function useTreasuryWrite<V>(write: (value: V) => Promise<void>, done?: () => void) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: write,
    onSuccess: () => done?.(),
    onSettled: () => client.invalidateQueries({ queryKey: ["tresorerie"] }),
  });
}

/** Justificatif lu en base64 (PDF, PNG ou JPEG ; le serveur revérifie). */
export function readAttachment(file: File | null): Promise<{ filename: string; content_base64: string } | null> {
  if (file === null) return Promise.resolve(null);
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const url = typeof reader.result === "string" ? reader.result : "";
      resolve({ filename: file.name.slice(-160), content_base64: url.slice(url.indexOf(",") + 1) });
    };
    reader.onerror = () => { reject(new Error("read")); };
    reader.readAsDataURL(file);
  });
}
