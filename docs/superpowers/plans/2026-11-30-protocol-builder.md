# Protocol Builder Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new "Protocol Builder" page where Chafic adds an addiction, runs his two prompts (framework → resource plan) against the fixed documents and the alcohol example, corrects drafts by text or voice, saves rules that apply to later runs, approves, and saves the result to his Library.

**Architecture:** A self-contained `backend/app/protocols/` package (models in the shared `models.py`, one migration, a service, a generation engine, an ARQ worker on its own queue, an API router) plus a `src/routes/protocol-builder.*` page with components in `src/components/protocols/`. Generation runs part by part (intro, 13 categories, closing) in a dedicated `protocol-worker`, saving each part so a redeploy resumes instead of restarting. Version 1 ships first; Version 2 (Word export, change highlighting, re-check flags, alcohol source files) follows.

**Tech Stack:** FastAPI, SQLAlchemy async, Alembic, ARQ + Redis, OpenRouter via `app.llm.providers`, pytest (sqlite in-memory `db` fixture); React, TanStack Router + React Query, react-markdown + remark-gfm, existing `PromptBuilderModal` and `VoiceRecorderButton`.

**Spec:** `docs/superpowers/specs/2026-11-30-protocol-builder-design.md`

## Global Constraints

- Branch `feat/protocol-builder` from **`origin/main`** (main now includes PRs #120–#122). Work in `.worktrees/protocol-builder`. Do not touch Roy's local changes, `failed_companies_still_present.json`, `src/routeTree.gen.ts` line endings in the main checkout, or his stashes.
- Alembic: new revision `"069_protocol_builder"`, `down_revision = "068"`.
- Access: only users whose org slug is in `PROTOCOL_BUILDER_ORG_SLUGS` (default `"acme"`) **and** who are owner/admin there or whose email is in `PROTOCOL_BUILDER_MEMBER_EMAILS` (default `"chafic@gmail.com"`). Everyone else gets **404** from every endpoint and no sidebar entry.
- One model per run, no council. Default model id `"or:openai--gpt-6-astra-pro"`, resolved with `app.llm.catalog.model_id_to_slug`.
- Every call sends the full documents (no RAG, no chat large-document chunking). Per-call `max_tokens=32000`, `timeout=900`.
- Placeholder in prompt templates: `{{addiction}}`.
- Item labels accepted by the checker: `Unchanged`, `Modified`, `Added`, `Removed` (case-insensitive). Framework rows must start `| <ID> — <Label>`; resource-plan register rows must start `| <ID>. `. IDs are `1`–`125` and `A1`, `A2`, …
- Order per addiction: framework → approve → resource plan → approve. Never both at once; one active job per addiction.
- Alcohol is the fixed example: seeded approved, `is_example=True`, never regenerated, never flagged, cannot be deleted.
- Frontend must be polished (spec §2): use `AppShell`, `GlassCard`, `Modal`, existing status-colour conventions, loading/empty/error states, phone layout.
- Checks before "done": `cd backend && .venv/Scripts/python -m pytest -q` (all green), `npm run lint`, `npm run build`.

## Review Focus

1. **Truncated model output** (`finish_reason == "length"` or a part missing IDs) must never be accepted as complete: retry once, then mark the part `incomplete` with the missing IDs → Task 4 test `test_truncated_part_is_retried_then_marked_incomplete`.
2. **Redeploy mid-generation** (Coolify restarts workers): finished parts are kept and the job resumes; a document stuck in `generating` is re-queued at worker startup → Task 5 tests `test_generation_resumes_from_completed_parts`, `test_startup_requeues_stale_generating_documents`.
3. **Double click on Generate / Send correction while a job runs**: second request gets 409, no second job → Task 6 test `test_second_generate_while_running_is_409`.
4. **Prompt edited while a run is going**: the run keeps the prompt version captured at start → Task 4 test `test_run_uses_prompt_version_captured_at_start`.
5. **Empty or blank voice transcript / correction text**: rejected with 422, nothing queued → Task 6 test `test_blank_correction_is_rejected`.

---

## VERSION 1

### Task 1: Data model, migration, settings, access dependency

**Files:**
- Modify: `backend/app/db/models.py` (append six models at the end)
- Create: `backend/alembic/versions/069_protocol_builder.py`
- Modify: `backend/app/core/config.py` (settings below)
- Create: `backend/app/protocols/__init__.py`, `backend/app/protocols/access.py`
- Test: `backend/tests/test_protocol_access.py`

**Interfaces:**
- Produces models (all `UUIDPrimaryKeyMixin, TimestampMixin`, `org_id = UuidFK("organizations")`):
  - `ProtocolAddiction`: `name: str(255)`, `notes: Text|None`, `is_example: bool=False`, `position: int=0`, `created_by: UuidFK("users")`.
  - `ProtocolPrompt`: `kind: str(32)` (`"framework"|"resource_plan"`), `version: int`, `text: Text`, `created_by`. Unique `(org_id, kind, version)`.
  - `ProtocolFile`: `role: str(32)` (`"causes"|"conditions"|"example_framework"|"example_resource_plan"|"extra"`), `addiction_id: FK|None` (`ondelete="CASCADE"`), `title: str(255)`, `content_text: Text`.
  - `ProtocolDocument`: `addiction_id` (CASCADE), `kind`, `version: int`, `status: str(32)` (`queued|generating|revising|ready|incomplete|failed|approved|superseded`), `prompt_version: int|None`, `model_id: str(128)`, `content_markdown: Text` (assembled), `parts_json: JSON` (list of `{"key","title","markdown","status","missing_ids","ids_found"}`), `progress_done: int`, `progress_total: int`, `error: Text|None`, `cost_usd: float=0`, `parent_document_id: str|None`, `created_by`, `approved_by: str|None`, `approved_at: datetime|None`. Unique `(addiction_id, kind, version)`.
  - `ProtocolCorrection`: `document_id` (CASCADE), `text: Text`, `source: str(16)` (`"text"|"voice"`), `status` (`queued|applying|applied|failed`), `result_document_id: str|None`, `rule_suggestion: Text|None`, `rule_decision: str(16)` (`pending|global|addiction|dismissed`), `error: Text|None`, `created_by`.
  - `ProtocolRule`: `text: Text`, `scope: str(16)` (`global|addiction`), `addiction_id: str|None`, `source_correction_id: str|None`, `is_active: bool=True`, `created_by`.
- Settings: `protocol_builder_org_slugs: str = "acme"`, `protocol_builder_member_emails: str = "chafic@gmail.com"`, `protocol_builder_default_model: str = "or:openai--gpt-6-astra-pro"`, `protocol_worker_queue_name: str = "protocols"`, `protocol_worker_concurrency: int = 2`, `protocol_worker_job_timeout_seconds: int = 14400`, `protocol_worker_keep_result_seconds: int = 3600`.
- `async def can_use_protocol_builder(db: AsyncSession, auth: AuthContext) -> bool` and FastAPI dependency `async def require_protocol_builder_access(auth=Depends(get_auth_context), db=Depends(get_db)) -> AuthContext` raising `NotFoundError` when not allowed.

- [ ] **Step 1: Write failing tests** in `test_protocol_access.py`: `test_owner_of_acme_allowed`, `test_listed_member_email_allowed` (member role, email `chafic@gmail.com`), `test_other_member_denied` (member `fred2@gmail.com`), `test_owner_of_other_org_denied` (slug `org-two`), `test_comma_separated_settings_trimmed_and_case_insensitive` (`" Acme , other "`, `"CHAFIC@gmail.com"`).
- [ ] **Step 2: Run** `cd backend && .venv/Scripts/python -m pytest tests/test_protocol_access.py -q` → FAIL (import error).
- [ ] **Step 3: Implement** models, settings, `access.py`; migration `069_protocol_builder.py` creating the six tables with the indexes/uniques above (`down_revision = "068"`; downgrade drops them in reverse).
- [ ] **Step 4: Run** the test file → PASS; run `.venv/Scripts/python -m alembic heads` → `069_protocol_builder (head)`.
- [ ] **Step 5: Commit** `feat(protocols): data model, migration and access rule for Protocol Builder`.

### Task 2: Seed content (fixed docs, alcohol example, Chafic's prompts) and idempotent seeder

**Files:**
- Create: `backend/scripts/protocol_docx_to_md.py` (one-off converter, kept for re-runs)
- Create: `backend/app/protocols/seed/causes.md`, `conditions.md`, `alcohol_framework.md`, `alcohol_resource_plan.md`, `prompt_framework.md`, `prompt_resource_plan.md`
- Create: `backend/scripts/seed_protocol_builder.py`
- Modify: `backend/scripts/deploy_bootstrap.py` (run the seeder after `scripts.seed`)
- Test: `backend/tests/test_protocol_seed.py`

**Interfaces:**
- `def docx_to_markdown(path: Path) -> str` — paragraphs with `Heading N` → `#`×N; numbered/bulleted paragraphs → `- `; tables → GitHub markdown tables (first row header + `|---|` separator; cell paragraphs joined with `<br>`). No third-party deps (zipfile + ElementTree), run with `python -I`.
- `async def seed_protocol_builder(db: AsyncSession, org_slug: str) -> bool` — returns `False` (no-op) if the org is missing or already has any `ProtocolPrompt`.

- [ ] **Step 1: Generate seed markdown** from `Filings/` (in the main checkout, `d:/multi-mind-verdict/Filings`): Pathways → `causes.md`, Actionable → `conditions.md`, AUD framework → `alcohol_framework.md`, AUD resource plan → `alcohol_resource_plan.md`. Spot-check: `conditions.md` contains rows `| 1.` … `| 125.`; `alcohol_framework.md` contains `A1 — Added for AUD` … `A10`.
- [ ] **Step 2: Write prompt templates** from Chafic's production chat `46f9ac71-cdf6-433d-9e5a-d1418e58f0e1` (already downloaded to the session scratchpad as `chafic_chats/46f9ac71-….txt`; turn 4 → `prompt_framework.md`, turn 6 → `prompt_resource_plan.md`, user text only). Edits, nothing else: replace "alcohol use disorder (AUD)" / "AUD" (when naming the condition) with `{{addiction}}`; replace the sentences about "attach documents containing my previous work on … AUD" with "Extra files about {{addiction}} may be attached below; if present, use them as references, not as definitive clinical authority."; keep everything else verbatim.
- [ ] **Step 3: Write failing tests**: `test_seed_creates_alcohol_example_and_prompts` (one `ProtocolAddiction` name `"Alcohol"` `is_example=True`; two approved `ProtocolDocument` v1 with non-empty markdown; four `ProtocolFile` roles causes/conditions/example_framework/example_resource_plan; `ProtocolPrompt` framework v1 and resource_plan v1 each containing `{{addiction}}`), `test_seed_is_idempotent` (second call returns `False`, counts unchanged), `test_seed_skips_unknown_org`.
- [ ] **Step 4: Run** → FAIL. **Step 5: Implement** `seed_protocol_builder` (reads files with `Path(__file__).parent / "seed"`, `created_by` = first owner of the org) and call it from `deploy_bootstrap.py` for each slug in `protocol_builder_org_slugs`. **Step 6: Run** → PASS.
- [ ] **Step 7: Commit** `feat(protocols): seed fixed documents, alcohol example and Chafic's prompts`.

### Task 3: Prompt rendering, context assembly and completeness checker

**Files:**
- Create: `backend/app/protocols/constants.py`, `backend/app/protocols/prompts.py`, `backend/app/protocols/completeness.py`
- Test: `backend/tests/test_protocol_prompts.py`, `backend/tests/test_protocol_completeness.py`

**Interfaces:**
- `constants.BASE_CATEGORIES: list[tuple[int, str, int, int]]` — `(number, title, first_id, last_id)`, exactly:
  1 "The addiction itself and its immediate maintaining mechanisms" 1–12 · 2 "Immediate safety, overdose, and protection from harm" 13–19 · 3 "Physical health and addiction-related medical complications" 20–36 · 4 "Sexual, reproductive, and life-stage needs" 37–42 · 5 "Co-occurring mental-health conditions" 43–57 · 6 "Cognitive, neurodevelopmental, disability, and accessibility needs" 58–65 · 7 "Emotional, cognitive, and coping patterns" 66–77 · 8 "Relationships, family, and social belonging" 78–86 · 9 "Housing, finances, legal issues, and basic stability" 87–95 · 10 "Education, employment, roles, and daily functioning" 96–103 · 11 "Environmental, commercial, cultural, and technological exposure" 104–111 · 12 "Meaning, identity, autonomy, and quality of life" 112–116 · 13 "Treatment participation, care coordination, and sustainable discharge" 117–125.
- `constants.framework_parts() -> list[PartSpec]` → keys `intro`, `cat01`…`cat13`, `closing` (15). `constants.resource_plan_parts() -> list[PartSpec]` → `scope_inventory`, `coverage01`…`coverage13`, `closing` (15). `PartSpec` = frozen dataclass `key: str, title: str, category: int | None`.
- `prompts.render_template(template: str, addiction: str) -> str` — replaces every `{{addiction}}` (whitespace-tolerant `{{ addiction }}`), leaves other text untouched.
- `prompts.build_system_context(*, rendered_prompt: str, causes: str, conditions: str, example: str, example_label: str, approved_framework: str | None, rules: list[str], extra_files: list[tuple[str, str]], addiction: str) -> str` — sections in this order with these exact headers: `=== ATTACHED DOCUMENT: Causes (Pathways into Addiction) ===`, `=== ATTACHED DOCUMENT: Conditions (An actionable rehabilitation framework — the original list) ===`, `=== APPROVED {addiction} FRAMEWORK (use its exact problem list, names and numbering) ===` (only when given), `=== EXAMPLE OF THE EXPECTED OUTPUT: {example_label} — follow its structure, labels and level of detail; do not copy alcohol-specific content ===`, `=== RULES FROM CHAFIC (always apply) ===` (numbered; section omitted when empty), `=== EXTRA FILE: {title} ===` per extra file.
- `prompts.part_instruction(kind: str, part: PartSpec, *, expected_ids: list[str], next_added_index: int, addiction: str) -> str` — tells the model to output **only** that part, in the example's format, rows starting `| <ID> — <Label>` (framework) or `| <ID>. ` (plan), covering exactly `expected_ids`, numbering any added items from `A{next_added_index}`.
- `completeness.extract_framework_ids(markdown: str) -> dict[str, str]` (ID → label), regex `^\|\s*(A?\d{1,3})\s*[—–-]\s*(Unchanged|Modified|Added|Removed)\b`, multiline, case-insensitive, label normalised to title case.
- `completeness.extract_register_ids(markdown: str) -> set[str]`, regex `^\|\s*(A?\d{1,3})\.\s`.
- `completeness.missing(expected: Iterable[str], found: Iterable[str]) -> list[str]` sorted numerically, A-items last.

- [ ] **Step 1: Failing tests** — prompts: `test_render_replaces_all_placeholders`, `test_render_tolerates_spaces_in_placeholder`, `test_context_sections_in_order_and_optional_ones_omitted`, `test_part_instruction_lists_expected_ids_and_next_added_index`. Completeness: `test_extracts_ids_and_labels_from_alcohol_framework` (run on `seed/alcohol_framework.md`: finds `"1"`…`"125"` and `"A1"`…`"A10"`), `test_label_variants_dash_and_case`, `test_extracts_register_ids_from_alcohol_plan` (finds `"1"` and `"A10"`), `test_missing_sorted_numeric_then_A`, `test_framework_parts_cover_1_to_125_without_gaps`.
- [ ] **Step 2: Run** both files → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(protocols): prompt rendering, context assembly and completeness checks`.

### Task 4: Generation engine (part-by-part, retry, resume, assembly) and correction engine

**Files:**
- Create: `backend/app/protocols/generation.py`
- Test: `backend/tests/test_protocol_generation.py`

**Interfaces:**
- Consumes Task 3 functions and Task 1 models.
- `CompleteFn = Callable[..., Awaitable[LLMResponse]]` (same keywords as `LLMProvider.complete`). Default: `ProviderRegistry().get_provider("openrouter").complete`.
- `async def run_document_generation(db: AsyncSession, document_id: str, *, complete: CompleteFn | None = None) -> ProtocolDocument` —
  loads the document, its addiction, the prompt **version recorded on the document** (`prompt_version`), fixed files, example (framework example for `framework`, plan example for `resource_plan`), the approved framework (plan only), active rules (global + this addiction's), extra files; sets `status="generating"`; for each part whose stored status is not `done`: call `complete(system=context, user=part_instruction, model=model_id_to_slug(doc.model_id), max_tokens=32000, timeout=900, preserve_whitespace=True)`; check IDs; if `finish_reason == "length"` or missing IDs → one retry whose instruction adds "Your previous answer was cut off or omitted: {ids}. Produce the complete section again, more concisely."; store part (`done` or `incomplete` + `missing_ids` + `ids_found`), add `cost_usd`, bump `progress_done`, **commit after every part**. Expected IDs: framework `catNN` = that category's base IDs; plan `coverageNN` = the approved framework's `ids_found` for `catNN` minus IDs labelled `Removed`; `intro`/`scope_inventory`/`closing` have none. `next_added_index` = 1 + count of `A` IDs found in earlier parts. Finally `content_markdown` = parts joined with blank lines; `status = "ready"` if all parts `done`, else `"incomplete"`; any exception → `status="failed"`, `error` set.
- `async def apply_correction(db: AsyncSession, correction_id: str, *, complete: CompleteFn | None = None) -> ProtocolCorrection` —
  (1) locate call with `response_format={"type": "json_object"}` returning `{"part_keys": [...], "rule": "..."}` (unknown keys ignored; empty list → all category parts); (2) create the next-version `ProtocolDocument` (copy of parts, `parent_document_id`, `status="revising"`, same `prompt_version`/`model_id`), regenerate each affected part with the instruction "Revise this section applying Chafic's correction: «{text}». Change only what the correction requires. Current section:\n{markdown}", re-check IDs as in generation; (3) new doc `ready`/`incomplete`, previous doc `superseded`; correction `applied`, `result_document_id`, `rule_suggestion` = trimmed rule or `None`, `rule_decision="pending"`. Failure → correction `failed`, new doc `failed`, previous doc untouched.

- [ ] **Step 1: Failing tests** with a fake `complete` returning canned markdown per part (helper builds rows `| {id} — Unchanged | … |` for the expected IDs): `test_generates_15_parts_and_assembles_ready_document`, `test_truncated_part_is_retried_then_marked_incomplete` (fake returns `finish_reason="length"` twice for `cat03` → doc `incomplete`, part `missing_ids` = 20…36), `test_missing_ids_trigger_one_retry_that_succeeds`, `test_added_items_numbering_continues_across_parts` (cat01 returns A1–A2 → cat02 instruction contains `A3`), `test_run_uses_prompt_version_captured_at_start` (save prompt v2 after creating the doc with v1 → system context contains v1 text only), `test_plan_coverage_expects_framework_ids_minus_removed`, `test_rules_and_extra_files_reach_the_context`, `test_correction_regenerates_only_located_parts_and_supersedes_previous`, `test_correction_failure_leaves_previous_document_untouched`, `test_generation_resumes_from_completed_parts` (doc with 5 parts `done` → fake called for the remaining 10 only).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(protocols): part-by-part generation with completeness retry and corrections`.

### Task 5: Protocol worker and production compose service

**Files:**
- Create: `backend/app/protocols/worker.py`
- Modify: `docker-compose.prod.yml` (new `protocol-worker` service, copy of the `debate-worker` block with `command: ["arq", "app.protocols.worker.WorkerSettings"]`, `PROTOCOL_WORKER_*` env with the defaults above, `OPENROUTER_*` env, same healthcheck shape), `docker-compose.yml` (same service for local)
- Test: `backend/tests/test_protocol_worker.py`

**Interfaces:**
- Jobs: `async def generate_protocol_document_job(ctx, document_id: str) -> dict`, `async def apply_protocol_correction_job(ctx, correction_id: str) -> dict` (each opens its own session and calls Task 4).
- `async def enqueue_protocol_job(job_name: str, entity_id: str) -> None` — `create_pool` from `settings.redis_url`, `_queue_name=settings.protocol_worker_queue_name`, `_job_id=f"{job_name}:{entity_id}:{uuid4().hex[:12]}"` (same pattern as `debate_service.py:835-851`).
- `async def requeue_stale_protocol_work(db: AsyncSession) -> int` — documents in `queued|generating|revising` and corrections in `queued|applying` are re-enqueued; called from worker `startup`.
- `WorkerSettings`: `functions=[func(generate_protocol_document_job, max_tries=1), func(apply_protocol_correction_job, max_tries=1)]`, queue/concurrency/timeout/keep-result from settings, `startup`/`shutdown` like the debate worker.

- [ ] **Step 1: Failing tests**: `test_startup_requeues_stale_generating_documents` (monkeypatch `enqueue_protocol_job`, assert called for a `generating` doc and a `queued` correction, not for `ready`), `test_worker_settings_use_protocol_queue`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** worker + compose services. **Step 4: Run** → PASS; `docker compose -f docker-compose.prod.yml config --quiet` → exit 0 (skip with a note if Docker is unavailable).
- [ ] **Step 5: Commit** `feat(protocols): dedicated protocol worker queue and compose service`.

### Task 6: Service layer and API router

**Files:**
- Create: `backend/app/protocols/service.py`, `backend/app/schemas/protocol_builder.py`, `backend/app/api/v1/protocol_builder.py`
- Modify: `backend/app/api/v1/router.py` (`api_router.include_router(protocol_builder.router, prefix="/protocol-builder", tags=["protocol-builder"])`)
- Test: `backend/tests/test_protocol_api.py`

**Interfaces (all under `/api/v1/protocol-builder`, all except `/access` use `require_protocol_builder_access`):**
- `GET /access` → `{"allowed": bool}` (plain `get_auth_context`).
- `GET /addictions` → list of `AddictionSummary {id, name, notes, is_example, framework: DocState|None, resource_plan: DocState|None}`; `DocState {document_id, version, status, progress_done, progress_total, missing_count, cost_usd, updated_at}` = latest non-superseded doc of that kind. Example first, then `position`, `created_at`.
- `POST /addictions {name (1–255, trimmed, unique per org case-insensitive → 409), notes?}` → `AddictionSummary`.
- `GET /addictions/{id}` → `AddictionDetail` = summary + `documents: [DocumentOut]` (latest of each kind, incl. `content_markdown`, `parts`) + `corrections: [CorrectionOut]` for those documents + `extra_files: [FileMeta]`.
- `PATCH /addictions/{id} {notes}`; `DELETE /addictions/{id}` (409 for the example).
- `POST /addictions/{id}/files` (multipart, `.txt`/`.md`/`.docx`, text via the existing extractor in `app/services/chat_attachment_text.py`) → `FileMeta`; `DELETE /files/{file_id}` (extra files only).
- `GET /files` → fixed + example `FileMeta[] {id, role, title, size_chars}`; `GET /files/{id}` → `{..., content_text}`.
- `GET /prompts` → `{framework: PromptOut, resource_plan: PromptOut}` (latest); `PUT /prompts/{kind} {text (non-blank)}` → new version; `GET /prompts/{kind}/versions` → newest first.
- `POST /addictions/{id}/framework/generate {model_id?}` and `POST /addictions/{id}/resource-plan/generate {model_id?}` → `DocumentOut` (new version, `queued`, `prompt_version` = current latest, `progress_total=15`), then `enqueue_protocol_job`. 409 when: addiction is the example; any doc of the addiction is `queued|generating|revising`; plan requested without an `approved` framework.
- `GET /addictions/{id}/documents?kind=framework|resource_plan` → version list `[{document_id, version, status, created_at, approved_at}]` newest first; `GET /documents/{id}` → `DocumentOut` for any version (read-only view of older drafts).
- `POST /documents/{id}/retry` → re-queues an `incomplete`/`failed` document (keeps `done` parts).
- `POST /documents/{id}/approve` → only latest version with status `ready` (else 409); sets `approved`, `approved_by/at`; creates a Library document for the approver via `LibraryService.create_document(title=f"{name} — {'Framework' if kind=='framework' else 'Resource plan'} v{version}", content_text=content_markdown, label_names=["Protocol Builder", name])`; approving a new framework when a plan exists marks that plan `superseded`.
- `POST /documents/{id}/corrections {text, source}` → 422 if `text.strip()==""`; 409 if the document is not the latest or a job is running; creates `ProtocolCorrection(queued)` and enqueues.
- `POST /corrections/{id}/rule {decision: "global"|"addiction"|"dismissed", text?}` → creates `ProtocolRule` (text defaults to `rule_suggestion`; 422 if both blank and decision ≠ dismissed); sets `rule_decision`.
- `GET /rules`, `PATCH /rules/{id} {text?, is_active?}`, `DELETE /rules/{id}`.

- [ ] **Step 1: Failing tests** (httpx `AsyncClient` against the app with the `db`/`auth` fixtures and dependency overrides, enqueue monkeypatched): `test_access_endpoint_reports_false_for_other_member_and_404_elsewhere`, `test_create_addiction_and_list_example_first`, `test_duplicate_addiction_name_is_409`, `test_generate_framework_queues_job_with_current_prompt_version`, `test_second_generate_while_running_is_409`, `test_resource_plan_requires_approved_framework`, `test_example_cannot_be_generated_or_deleted`, `test_approve_requires_ready_latest_and_saves_library_item`, `test_blank_correction_is_rejected`, `test_correction_on_superseded_document_is_409`, `test_rule_decision_creates_global_or_addiction_rule`, `test_prompt_update_creates_new_version`, `test_extra_file_upload_txt_and_docx`, `test_document_versions_listed_newest_first`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** service (pure functions taking `db, auth`), schemas, router. **Step 4: Run** → PASS, then the whole backend suite `.venv/Scripts/python -m pytest -q` → all PASS.
- [ ] **Step 5: Commit** `feat(protocols): Protocol Builder API`.

### Task 7: Frontend — API client, sidebar entry, main page (cards, fixed docs, prompts, rules)

**Files:**
- Create: `src/lib/protocols/types.ts`, `src/lib/protocols/api.ts`
- Create: `src/routes/protocol-builder.route.tsx` (layout + `<Outlet/>`), `src/routes/protocol-builder.index.tsx`
- Create: `src/components/protocols/AddictionCard.tsx`, `AddAddictionDialog.tsx`, `FixedDocumentsPanel.tsx`, `DocumentReader.tsx` (react-markdown + remark-gfm, horizontally scrollable tables), `PromptsPanel.tsx`, `RulesPanel.tsx`
- Modify: `src/components/AppShell.tsx` (nav entry `{ to: "/protocol-builder", label: "Protocol Builder", icon: ClipboardList }`, shown only when `GET /protocol-builder/access` → `allowed`)

**Interfaces:**
- `types.ts` mirrors Task 6 schemas: `ProtocolAddictionSummary`, `ProtocolAddictionDetail`, `ProtocolDocState`, `ProtocolDocument`, `ProtocolCorrection`, `ProtocolRule`, `ProtocolPrompt`, `ProtocolFileMeta`, `ProtocolDocStatus` union of the eight statuses.
- `api.ts` exports one function per endpoint (`getProtocolAccess`, `listAddictions`, `createAddiction`, `getAddiction`, `updateAddiction`, `deleteAddiction`, `uploadAddictionFile`, `deleteProtocolFile`, `listProtocolFiles`, `getProtocolFile`, `getPrompts`, `updatePrompt`, `listPromptVersions`, `generateFramework`, `generateResourcePlan`, `retryDocument`, `approveDocument`, `createCorrection`, `decideRule`, `listRules`, `updateRule`, `deleteRule`) using the existing `apiRequest` with `{ token, orgId }`.
- Card status text/colours: approved ✔ green, ready/incomplete "Needs your review" amber, queued/generating/revising "Writing… part {done}/{total}" blue with progress bar, failed red "Failed — retry", none grey "Not started"; resource plan line shows 🔒 "Locked until the framework is approved" when applicable. Example card labelled "Example for all others".
- `PromptsPanel`: shows both prompts (version, edited date), Edit (textarea + Save → `updatePrompt`), ✨ Prompt Builder (`PromptBuilderModal` with `modelSetId` = user's default set, `sessionIdentity="protocol-prompt-{kind}"`, `initialComposerText`=prompt text, `onUse` → save as new version), History (versions list, read-only view). Explain `{{addiction}}` in one line of help text.

- [ ] **Step 1: Implement** types, api, components, route and nav entry, matching the walkthrough screens 1–2 (`.superpowers/brainstorm/238177-1796056637/content/ux-walkthrough.html`) in content, with the app's visual style. React Query keys: `["protocol","access"]`, `["protocol","addictions"]`, `["protocol","files"]`, `["protocol","prompts"]`, `["protocol","rules"]`.
- [ ] **Step 2: Verify** `npm run lint` → no errors; `npm run build` → success (regenerates `routeTree.gen.ts`; commit the regenerated file in the worktree).
- [ ] **Step 3: Commit** `feat(protocols): Protocol Builder page, sidebar entry, prompts and rules panels`.

### Task 8: Frontend — addiction workspace (generate, progress, review, corrections, approve)

**Files:**
- Create: `src/routes/protocol-builder.$addictionId.tsx`
- Create: `src/components/protocols/DocumentWorkspace.tsx`, `PartStatusList.tsx`, `CorrectionsPanel.tsx`, `RuleDecisionCard.tsx`

**Interfaces:**
- Consumes `api.ts`. Polls `getAddiction` every 3 s while any document is `queued|generating|revising` or any correction `queued|applying`; stops otherwise.
- Tabs: "① Framework" / "② Resource plan" (plan tab disabled with the lock message until the framework is approved).
- Header: "Generate framework" / "Generate resource plan" (disabled while running; model picker defaulting to Astra Pro, single models only), "Retry missing parts" when `incomplete`/`failed`, "Approve" only when latest + `ready`, version selector (read-only older versions).
- `PartStatusList`: 15 parts with ✔ / ⚠ missing IDs / spinner.
- `CorrectionsPanel`: textarea + `VoiceRecorderButton` (its `onTranscript` appends `result.text` to the textarea; submitting sends `source: "voice"` if any voice transcript was used), Send disabled for blank text; list of corrections with status; for `applied` + `rule_decision="pending"` show `RuleDecisionCard` (editable rule text, buttons "For all addictions" / "Only {name}" / "Don't save").
- After approve: toast "Saved to your Library" with link `/library`.

- [ ] **Step 1: Implement** route and components (walkthrough screens 3–6 content, app styling, phone layout: panels stack vertically under 768 px).
- [ ] **Step 2: Verify** `npm run lint` and `npm run build` → success.
- [ ] **Step 3: Run the app locally** (skill `run`): backend + worker + frontend against a local DB seeded via `seed_protocol_builder`; with a stub model or a cheap model id, walk: open page → read a fixed doc → edit a prompt → add "Opioids" → generate → see progress → send a typed correction → save rule → approve → Library item exists. Screenshot each screen; fix visual issues.
- [ ] **Step 4: Commit** `feat(protocols): addiction workspace with review, corrections and approval`.

### Task 9: Ship Version 1

- [ ] **Step 1:** Full checks in the worktree: `cd backend && .venv/Scripts/python -m pytest -q`, `npm run lint`, `npm run build` → all pass (paste results).
- [ ] **Step 2:** `superpowers:requesting-code-review` on the branch; fix real findings.
- [ ] **Step 3:** Push and open a PR (gh account `Roy-r2004`: `gh auth switch -h github.com -u Roy-r2004`, switch back after). Roy authorised going live (30 Nov) → merge to `main`, which triggers the Coolify deploy.
- [ ] **Step 4:** Verify live: `https://multiverdict.tech/api/v1/protocol-builder/access` returns 401 without a token; with Roy's approved read-only admin check, `GET /protocol-builder/addictions` lists "Alcohol" (example, both approved). Ask Roy to confirm the `protocol-worker` container is running in Coolify.
- [ ] **Step 5:** Tell Roy and Chafic it is live, with the first test to run (add "Opioids", generate the framework).

---

## VERSION 2 (right after Version 1 is live)

### Task 10: Word export in the A3 layout

**Files:** Create `backend/app/protocols/docx_export.py`; modify `backend/requirements.txt` (add `python-docx`), router (`GET /documents/{id}/export.docx`), approve flow (Library item becomes an uploaded `.docx` file via `LibraryService.upload_file`, keeping the Markdown version too); frontend "⬇ Word" button. Test `backend/tests/test_protocol_docx_export.py`.
- `def markdown_to_docx(markdown: str, *, title: str) -> bytes` — A3 landscape (420 × 297 mm), headings, bullet lists, markdown tables as Word tables with a shaded header row, page-number footer; layout modelled on `Filings/AUD_Rehabilitation_Framework_A3-filtered.docx`.
- [ ] Tests: `test_export_is_a3_landscape`, `test_tables_become_word_tables_with_all_rows` (alcohol framework → table rows include IDs 1 and A10), `test_endpoint_returns_docx_content_type`. Run → FAIL → implement → PASS. Visually check by converting one export to PDF and viewing it. Commit `feat(protocols): Word export in A3 layout`.

### Task 11: Highlight changes between versions

**Files:** Create `src/components/protocols/VersionDiff.tsx`; modify `DocumentWorkspace.tsx`.
- Compare the current and parent document part by part; within a changed part, mark table rows whose ID exists in both but text differs (amber background, "✎ changed by your correction"), rows only in the new version (green "added"), rows only in the old version (struck through). Toggle "Show changes".
- [ ] Implement; `npm run lint` + `npm run build`; check in the running app with a two-version document. Commit `feat(protocols): highlight changes between drafts`.

### Task 12: Re-check flags on earlier addictions

**Files:** Modify `backend/app/db/models.py` (+ `ProtocolRecheckFlag {addiction_id, rule_id, status: open|dismissed|regenerated}`), new migration `070_protocol_recheck_flags` (`down_revision="069_protocol_builder"`), service/router (`GET` flags inside `AddictionSummary.open_flags`, `POST /flags/{id}/dismiss`; regenerate = existing generate endpoint, which closes open flags), card UI (screen 6). Test `backend/tests/test_protocol_recheck.py`.
- On saving a **global** rule: open one flag per non-example addiction with any approved document, except the addiction the rule came from.
- [ ] Tests: `test_global_rule_flags_other_approved_addictions_not_example_or_source`, `test_addiction_rule_flags_nothing`, `test_dismiss_and_regenerate_close_flags`. Run → FAIL → implement → PASS. Commit `feat(protocols): re-check flags when a new rule may affect approved work`.

### Task 13: Alcohol source files and ship Version 2

- [ ] Download the three alcohol source attachments from Chafic's chats ("Consolidated AUD rehabilitation protocol.txt", "AUD rehabilitation protocol and resources.txt", "PROMT BUILDER: ALCOHOL PROTOCOL AND RESOURCES.txt") using the approved read-only admin access; if full text is not retrievable through the API, ask Roy to export them. Add as `seed/alcohol_extra_*.md` and seed them as Alcohol `extra` files (idempotent upgrade path in the seeder: add missing extra files for the example even when prompts already exist; test `test_seed_adds_missing_alcohol_extra_files`).
- [ ] Full checks, review, PR, merge, verify live (as Task 9).
