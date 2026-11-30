import { useQuery } from "@tanstack/react-query";
import { useCallback } from "react";
import { ApiClientError } from "@/lib/api/types";
import { useAuth } from "@/lib/auth";
import {
  getAddiction,
  getPrompts,
  getProtocolAccess,
  getProtocolDocument,
  getProtocolFile,
  listAddictions,
  listDocumentVersions,
  listPromptVersions,
  listProtocolFiles,
  listRules,
  type ProtocolAuth,
} from "@/lib/protocols/api";
import {
  LIST_POLL_MS,
  WORKSPACE_POLL_MS,
  addictionIsBusy,
  summaryIsBusy,
} from "@/lib/protocols/status";
import type { ProtocolDocKind } from "@/lib/protocols/types";

/**
 * Query keys. The trailing scope (org + user) keeps one person's cached answers
 * (access, data) from leaking to the next person who signs in on this browser.
 */
export const protocolKeys = {
  all: ["protocol"] as const,
  access: (scope: string) => ["protocol", "access", scope] as const,
  addictions: (scope: string) => ["protocol", "addictions", scope] as const,
  addiction: (scope: string, id: string) => ["protocol", "addiction", scope, id] as const,
  versions: (scope: string, id: string, kind: ProtocolDocKind) =>
    ["protocol", "versions", scope, id, kind] as const,
  document: (scope: string, id: string) => ["protocol", "document", scope, id] as const,
  files: (scope: string) => ["protocol", "files", scope] as const,
  file: (scope: string, id: string) => ["protocol", "file", scope, id] as const,
  prompts: (scope: string) => ["protocol", "prompts", scope] as const,
  promptVersions: (scope: string, kind: ProtocolDocKind) =>
    ["protocol", "prompt-versions", scope, kind] as const,
  rules: (scope: string) => ["protocol", "rules", scope] as const,
};

export function useProtocolSession() {
  const { authHeaders, isAuthenticated, session } = useAuth();
  const auth = authHeaders();
  const scope = `${auth?.orgId ?? ""}:${session?.user.id ?? ""}`;
  const enabled = isAuthenticated && auth !== null;

  const requireAuth = useCallback((): ProtocolAuth => {
    const current = authHeaders();
    if (!current) throw new Error("Your session has ended. Sign in again to continue.");
    return current;
  }, [authHeaders]);

  return { scope, enabled, requireAuth };
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiClientError && error.status === 404;
}

export function isConflict(error: unknown): boolean {
  return error instanceof ApiClientError && error.status === 409;
}

export function protocolErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message.trim()) return error.message;
  return fallback;
}

function retryUnlessClientError(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiClientError && error.status >= 400 && error.status < 500) return false;
  return failureCount < 2;
}

export function useProtocolAccess() {
  const { scope, enabled, requireAuth } = useProtocolSession();
  return useQuery({
    queryKey: protocolKeys.access(scope),
    queryFn: () => getProtocolAccess(requireAuth()),
    enabled,
    staleTime: 5 * 60_000,
    retry: retryUnlessClientError,
  });
}

export function useAddictions() {
  const { scope, enabled, requireAuth } = useProtocolSession();
  return useQuery({
    queryKey: protocolKeys.addictions(scope),
    queryFn: () => listAddictions(requireAuth()),
    enabled,
    retry: retryUnlessClientError,
    refetchInterval: (query) => (query.state.data?.some(summaryIsBusy) ? LIST_POLL_MS : false),
  });
}

export function useAddiction(addictionId: string) {
  const { scope, enabled, requireAuth } = useProtocolSession();
  return useQuery({
    queryKey: protocolKeys.addiction(scope, addictionId),
    queryFn: () => getAddiction(requireAuth(), addictionId),
    enabled,
    retry: retryUnlessClientError,
    refetchInterval: (query) => (addictionIsBusy(query.state.data) ? WORKSPACE_POLL_MS : false),
  });
}

export function useDocumentVersions(addictionId: string, kind: ProtocolDocKind, active = true) {
  const { scope, enabled, requireAuth } = useProtocolSession();
  return useQuery({
    queryKey: protocolKeys.versions(scope, addictionId, kind),
    queryFn: () => listDocumentVersions(requireAuth(), addictionId, kind),
    enabled: enabled && active,
    retry: retryUnlessClientError,
  });
}

export function useProtocolDocument(documentId: string | null) {
  const { scope, enabled, requireAuth } = useProtocolSession();
  return useQuery({
    queryKey: protocolKeys.document(scope, documentId ?? ""),
    queryFn: () => getProtocolDocument(requireAuth(), documentId ?? ""),
    enabled: enabled && Boolean(documentId),
    retry: retryUnlessClientError,
    staleTime: 60_000,
  });
}

export function useProtocolFiles() {
  const { scope, enabled, requireAuth } = useProtocolSession();
  return useQuery({
    queryKey: protocolKeys.files(scope),
    queryFn: () => listProtocolFiles(requireAuth()),
    enabled,
    retry: retryUnlessClientError,
  });
}

export function useProtocolFile(fileId: string | null) {
  const { scope, enabled, requireAuth } = useProtocolSession();
  return useQuery({
    queryKey: protocolKeys.file(scope, fileId ?? ""),
    queryFn: () => getProtocolFile(requireAuth(), fileId ?? ""),
    enabled: enabled && Boolean(fileId),
    retry: retryUnlessClientError,
    staleTime: 10 * 60_000,
  });
}

export function usePrompts() {
  const { scope, enabled, requireAuth } = useProtocolSession();
  return useQuery({
    queryKey: protocolKeys.prompts(scope),
    queryFn: () => getPrompts(requireAuth()),
    enabled,
    retry: retryUnlessClientError,
  });
}

export function usePromptVersions(kind: ProtocolDocKind, active: boolean) {
  const { scope, enabled, requireAuth } = useProtocolSession();
  return useQuery({
    queryKey: protocolKeys.promptVersions(scope, kind),
    queryFn: () => listPromptVersions(requireAuth(), kind),
    enabled: enabled && active,
    retry: retryUnlessClientError,
  });
}

export function useRules() {
  const { scope, enabled, requireAuth } = useProtocolSession();
  return useQuery({
    queryKey: protocolKeys.rules(scope),
    queryFn: () => listRules(requireAuth()),
    enabled,
    retry: retryUnlessClientError,
  });
}
