import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import type { AuthState, Catalog, ConnectorMeta, Integration, StatusSnapshot } from "./types";

export const qk = {
  auth: ["auth"] as const,
  catalog: ["catalog"] as const,
  integrations: ["integrations"] as const,
  status: ["integrations", "status"] as const,
};

export function useAuth() {
  return useQuery({ queryKey: qk.auth, queryFn: () => api<AuthState>("/api/auth/state"), staleTime: 60_000 });
}

export function useCatalog() {
  return useQuery({ queryKey: qk.catalog, queryFn: () => api<Catalog>("/api/integrations/catalog"), staleTime: Infinity });
}

export function useConnectorMap(): Record<string, ConnectorMeta> {
  const { data } = useCatalog();
  return Object.fromEntries((data?.connectors ?? []).map((c) => [c.type, c]));
}

export function useIntegrations() {
  return useQuery({ queryKey: qk.integrations, queryFn: () => api<Integration[]>("/api/integrations") });
}

/** Live status from the backend poller cache (cheap; never hits the apps directly). */
export function useStatuses(refetchMs = 10_000) {
  return useQuery({
    queryKey: qk.status,
    queryFn: () => api<Record<string, StatusSnapshot>>("/api/integrations/status"),
    refetchInterval: refetchMs,
  });
}

/** Integrations merged with their freshest status. */
export function useLiveIntegrations() {
  const integrations = useIntegrations();
  const statuses = useStatuses();
  const data = integrations.data?.map((i) => ({ ...i, status: statuses.data?.[i.id] ?? i.status }));
  return { ...integrations, data };
}

export function useRecheck() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api<StatusSnapshot>(`/api/integrations/${id}/check`, { method: "POST" }),
    onSuccess: (snap) => {
      qc.setQueryData<Record<string, StatusSnapshot>>(qk.status, (old) => ({ ...(old ?? {}), [snap.id]: snap }));
    },
  });
}
