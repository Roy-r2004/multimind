import {
  apiFormRequest,
  apiRequest,
  getApiBase,
  resolveFailedResponseMessage,
} from "@/lib/api/client";
import type {
  ProtocolAccess,
  ProtocolAddictionDetail,
  ProtocolAddictionSummary,
  ProtocolCorrection,
  ProtocolCorrectionSource,
  ProtocolDocKind,
  ProtocolDocument,
  ProtocolDocumentVersion,
  ProtocolFile,
  ProtocolFileMeta,
  ProtocolPrompt,
  ProtocolPrompts,
  ProtocolRule,
} from "@/lib/protocols/types";

export type ProtocolAuth = { token: string; orgId: string };

const BASE = "/protocol-builder";

/** Library .docx extraction can take a while on large files. */
const FILE_UPLOAD_TIMEOUT_MS = 120_000;

function get<T>(auth: ProtocolAuth, path: string) {
  return apiRequest<T>(`${BASE}${path}`, { token: auth.token, orgId: auth.orgId });
}

function send<T>(auth: ProtocolAuth, method: string, path: string, body?: unknown) {
  return apiRequest<T>(`${BASE}${path}`, {
    method,
    body,
    token: auth.token,
    orgId: auth.orgId,
  });
}

function generatePath(kind: ProtocolDocKind): string {
  return kind === "framework" ? "framework" : "resource-plan";
}

export function getProtocolAccess(auth: ProtocolAuth) {
  return get<ProtocolAccess>(auth, "/access");
}

export function listAddictions(auth: ProtocolAuth) {
  return get<ProtocolAddictionSummary[]>(auth, "/addictions");
}

export function createAddiction(auth: ProtocolAuth, data: { name: string; notes?: string | null }) {
  return send<ProtocolAddictionSummary>(auth, "POST", "/addictions", data);
}

export function getAddiction(auth: ProtocolAuth, addictionId: string) {
  return get<ProtocolAddictionDetail>(auth, `/addictions/${addictionId}`);
}

export function updateAddiction(
  auth: ProtocolAuth,
  addictionId: string,
  data: { notes: string | null },
) {
  return send<ProtocolAddictionSummary>(auth, "PATCH", `/addictions/${addictionId}`, data);
}

export function deleteAddiction(auth: ProtocolAuth, addictionId: string) {
  return send<void>(auth, "DELETE", `/addictions/${addictionId}`);
}

export function uploadAddictionFile(auth: ProtocolAuth, addictionId: string, file: File) {
  const formData = new FormData();
  formData.append("file", file, file.name);
  return apiFormRequest<ProtocolFileMeta>(`${BASE}/addictions/${addictionId}/files`, {
    formData,
    token: auth.token,
    orgId: auth.orgId,
    timeoutMs: FILE_UPLOAD_TIMEOUT_MS,
  });
}

export function deleteProtocolFile(auth: ProtocolAuth, fileId: string) {
  return send<void>(auth, "DELETE", `/files/${fileId}`);
}

export function listProtocolFiles(auth: ProtocolAuth) {
  return get<ProtocolFileMeta[]>(auth, "/files");
}

export function getProtocolFile(auth: ProtocolAuth, fileId: string) {
  return get<ProtocolFile>(auth, `/files/${fileId}`);
}

export function getPrompts(auth: ProtocolAuth) {
  return get<ProtocolPrompts>(auth, "/prompts");
}

export function updatePrompt(auth: ProtocolAuth, kind: ProtocolDocKind, text: string) {
  return send<ProtocolPrompt>(auth, "PUT", `/prompts/${kind}`, { text });
}

export function listPromptVersions(auth: ProtocolAuth, kind: ProtocolDocKind) {
  return get<ProtocolPrompt[]>(auth, `/prompts/${kind}/versions`);
}

export function generateDocument(
  auth: ProtocolAuth,
  addictionId: string,
  kind: ProtocolDocKind,
  modelId?: string | null,
) {
  return send<ProtocolDocument>(
    auth,
    "POST",
    `/addictions/${addictionId}/${generatePath(kind)}/generate`,
    modelId ? { model_id: modelId } : {},
  );
}

export function generateFramework(auth: ProtocolAuth, addictionId: string, modelId?: string) {
  return generateDocument(auth, addictionId, "framework", modelId);
}

export function generateResourcePlan(auth: ProtocolAuth, addictionId: string, modelId?: string) {
  return generateDocument(auth, addictionId, "resource_plan", modelId);
}

export function listDocumentVersions(
  auth: ProtocolAuth,
  addictionId: string,
  kind: ProtocolDocKind,
) {
  return get<ProtocolDocumentVersion[]>(
    auth,
    `/addictions/${addictionId}/documents?kind=${encodeURIComponent(kind)}`,
  );
}

export function getProtocolDocument(auth: ProtocolAuth, documentId: string) {
  return get<ProtocolDocument>(auth, `/documents/${documentId}`);
}

/** The download name from Content-Disposition: RFC 5987 `filename*` first, then `filename`. */
export function attachmentFilename(disposition: string | null): string | null {
  const encoded = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(disposition ?? "")?.[1];
  if (encoded) {
    try {
      return decodeURIComponent(encoded.trim());
    } catch {
      // Malformed encoding: fall back to the plain filename.
    }
  }
  return /filename\s*=\s*"([^"]+)"/i.exec(disposition ?? "")?.[1] ?? null;
}

/** Downloads any version of a document as an A3 Word file, named as the server names it. */
export async function downloadDocumentWord(
  auth: ProtocolAuth,
  documentId: string,
  fallbackName: string,
): Promise<void> {
  const response = await fetch(`${getApiBase()}${BASE}/documents/${documentId}/export.docx`, {
    headers: { Authorization: `Bearer ${auth.token}`, "X-Org-Id": auth.orgId },
    credentials: "include",
  });
  if (!response.ok) {
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      // Not JSON: keep the generic message.
    }
    throw new Error(resolveFailedResponseMessage(body, "The Word file couldn't be prepared."));
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = attachmentFilename(response.headers.get("Content-Disposition")) ?? fallbackName;
  anchor.rel = "noopener";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(objectUrl);
}

export function retryDocument(auth: ProtocolAuth, documentId: string) {
  return send<ProtocolDocument>(auth, "POST", `/documents/${documentId}/retry`);
}

export function approveDocument(auth: ProtocolAuth, documentId: string) {
  return send<ProtocolDocument>(auth, "POST", `/documents/${documentId}/approve`);
}

export function createCorrection(
  auth: ProtocolAuth,
  documentId: string,
  data: { text: string; source: ProtocolCorrectionSource },
) {
  return send<ProtocolCorrection>(auth, "POST", `/documents/${documentId}/corrections`, data);
}

export function decideRule(
  auth: ProtocolAuth,
  correctionId: string,
  data: { decision: "global" | "addiction" | "dismissed"; text?: string },
) {
  return send<ProtocolCorrection>(auth, "POST", `/corrections/${correctionId}/rule`, data);
}

export function listRules(auth: ProtocolAuth) {
  return get<ProtocolRule[]>(auth, "/rules");
}

export function updateRule(
  auth: ProtocolAuth,
  ruleId: string,
  data: { text?: string; is_active?: boolean },
) {
  return send<ProtocolRule>(auth, "PATCH", `/rules/${ruleId}`, data);
}

export function deleteRule(auth: ProtocolAuth, ruleId: string) {
  return send<void>(auth, "DELETE", `/rules/${ruleId}`);
}
