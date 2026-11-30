/** Protocol Builder API types — mirror backend/app/schemas/protocol_builder.py */

export type ProtocolDocKind = "framework" | "resource_plan";

export type ProtocolDocStatus =
  | "queued"
  | "generating"
  | "revising"
  | "ready"
  | "incomplete"
  | "failed"
  | "approved"
  | "superseded";

export type ProtocolDocState = {
  document_id: string;
  kind: ProtocolDocKind;
  version: number;
  status: ProtocolDocStatus;
  progress_done: number;
  progress_total: number;
  missing_count: number;
  cost_usd: number;
  updated_at: string;
  approved_at: string | null;
};

export type ProtocolAddictionSummary = {
  id: string;
  name: string;
  notes: string | null;
  is_example: boolean;
  position: number;
  created_at: string;
  framework: ProtocolDocState | null;
  resource_plan: ProtocolDocState | null;
  /** Newest approved framework (the plan is built on it); older than `framework` while a
   *  newer draft waits for review. */
  approved_framework: ProtocolDocState | null;
};

export type ProtocolPartStatus = "pending" | "done" | "incomplete";

export type ProtocolDocumentPart = {
  key: string;
  title: string;
  status: ProtocolPartStatus;
  missing_ids: string[];
  markdown: string;
};

export type ProtocolDocument = {
  id: string;
  addiction_id: string;
  kind: ProtocolDocKind;
  version: number;
  status: ProtocolDocStatus;
  prompt_version: number | null;
  model_id: string;
  content_markdown: string;
  parts: ProtocolDocumentPart[];
  progress_done: number;
  progress_total: number;
  error: string | null;
  cost_usd: number;
  parent_document_id: string | null;
  created_at: string;
  approved_at: string | null;
  approved_by_name: string | null;
};

export type ProtocolDocumentVersion = {
  document_id: string;
  version: number;
  status: ProtocolDocStatus;
  created_at: string;
  approved_at: string | null;
};

export type ProtocolCorrectionSource = "text" | "voice";

export type ProtocolCorrectionStatus = "queued" | "applying" | "applied" | "failed";

export type ProtocolRuleDecision = "pending" | "global" | "addiction" | "dismissed";

export type ProtocolCorrection = {
  id: string;
  document_id: string;
  text: string;
  source: ProtocolCorrectionSource;
  status: ProtocolCorrectionStatus;
  result_document_id: string | null;
  rule_suggestion: string | null;
  rule_decision: ProtocolRuleDecision;
  error: string | null;
  created_at: string;
  created_by_name: string | null;
};

export type ProtocolRuleScope = "global" | "addiction";

export type ProtocolRule = {
  id: string;
  text: string;
  scope: ProtocolRuleScope;
  addiction_id: string | null;
  addiction_name: string | null;
  source_correction_id: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  created_by_name: string | null;
};

export type ProtocolFileRole =
  | "causes"
  | "conditions"
  | "example_framework"
  | "example_resource_plan"
  | "extra";

export type ProtocolFileMeta = {
  id: string;
  role: ProtocolFileRole;
  title: string;
  size_chars: number;
  addiction_id: string | null;
  created_at: string;
};

export type ProtocolFile = ProtocolFileMeta & { content_text: string };

export type ProtocolPrompt = {
  kind: ProtocolDocKind;
  version: number;
  text: string;
  created_at: string;
  created_by_name: string | null;
};

export type ProtocolPrompts = {
  framework: ProtocolPrompt;
  resource_plan: ProtocolPrompt;
};

export type ProtocolAddictionDetail = ProtocolAddictionSummary & {
  documents: ProtocolDocument[];
  corrections: ProtocolCorrection[];
  extra_files: ProtocolFileMeta[];
};

export type ProtocolAccess = { allowed: boolean };
