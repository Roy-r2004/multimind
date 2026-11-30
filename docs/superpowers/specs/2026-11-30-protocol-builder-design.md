# Protocol Builder — design

Date: 2026-11-30 · Owner: Roy · Main user: Chafic (Acme org)

## 1. Why

Chafic builds, one addiction at a time, the documents a private residential rehab
center needs: a treatment **framework** and a **resource plan**. For alcohol he did
it by hand in chats over ~3 months (Aug–Nov 2026). The output lives in `Filings/`:

| # | File | What it is | Depends on |
|---|---|---|---|
| 1 | `Pathways_into_Addiction_A3.docx` | Causes of addiction (19 domains + combinations) | — |
| 2 | `Actionable_Rehabilitation_Framework_A3.docx` | 125 treatable conditions in 13 categories (condition · why · intervention+aim · follow-up) | 1 |
| 3 | `AUD_Rehabilitation_Framework_A3-filtered.docx` | Doc 2 adapted to alcohol: every item labelled Unchanged / Modified for AUD / Added for AUD (A1–A10), removed items, summary | 1, 2 |
| 4 | `AUD_Resource_Plan_A3.docx` | For the 135 AUD items: resource inventory (P01–P18, F, E, C/O/T/G, X01–X30), baseline / add-on / modifier classification, item-by-item coverage | 3 |

Docs 1 and 2 are **fixed** (same for every addiction). Docs 3 and 4 are made **per
addiction**. Chafic's own chat (turn 3 of "An extensive inventory of pathways into
addiction") concluded: one shared framework + addiction-specific adaptations, not
separate lists — which is what this page automates.

The page lets Chafic produce docs 3 and 4 for each new addiction he studies, using
his own two prompts, the fixed docs and the alcohol documents as the example of
how the output must look. It learns from his corrections (typed or voice) so each
new addiction needs fewer corrections than the last.

## 2. Goals

- A new sidebar page, **Protocol Builder**, where Chafic sees every addiction he
  has added and what is done, being written, or waiting for his review.
- He adds addictions himself, one at a time ("+ Add addiction"). **No fixed list.**
  Alcohol is pre-loaded as done (docs 3 and 4 from `Filings/`).
- Per addiction, strictly in order:
  **fixed docs → Framework (Prompt 1) → approval → Resource plan (Prompt 2) → approval.**
  The resource plan cannot start before the framework is approved; nothing runs in
  parallel within one addiction.
- His two prompts are shown on the page and editable, directly or with the
  existing **Prompt Builder**.
- He can open and read the fixed documents (docs 1, 2) and the alcohol example
  (docs 3, 4) from the page.
- He reviews each generated document and corrects it by **text or voice note**.
  Each correction fixes the current document and can be saved as a **rule**.
- Rules are visible as a list he can read, edit and delete, and are applied to
  every later generation.
- Approved documents are saved into the app with his other documents and can be
  downloaded as Word.
- **Polished frontend** (Roy: "make it perfect"): the page must look and feel like
  a finished part of the app, not a wireframe. Use the app's existing shell and
  components (AppShell, GlassCard, Modal, the chat's voice recorder and Prompt
  Builder), consistent spacing, clear status colours, loading/empty/error states,
  and a usable phone layout. The walkthrough mockup
  (`.superpowers/brainstorm/…/ux-walkthrough.html`) fixes the flow and content,
  not the visual style.

## 3. Non-goals

- No "step 0" (generating a baseline protocol per addiction before the framework).
  Roy decided against it. The model uses its own knowledge + the alcohol example;
  Chafic's corrections fill gaps. He may attach his own files to an addiction.
- No fixed or pre-filled list of addiction families.
- No center-specific inputs (country, beds, staff…). The resource plan stays a
  requirements inventory, like the AUD one.
- Not a replacement for chat.

## 4. Anti-goals (failure even if it "works")

- A generated framework that **silently drops** any of the base items.
- Rules learned from a voice note that Chafic never saw or confirmed.
- An approved document that changes without Chafic re-approving it.
- Output that does not look like the AUD documents (same structure, labels, tables).

## 5. Approaches considered

| Approach | Trade-off | Decision |
|---|---|---|
| **A. Prompt runner (chosen).** Chafic's two prompts are templates; the page fills in the addiction, attaches the fixed docs + the alcohol example (+ the approved framework for Prompt 2) + active rules, runs them, then review/correct/approve. | Keeps Chafic in control of the prompts he already wrote; simple mental model. Long outputs must be generated in parts and checked for completeness. | **Picked by Roy.** |
| B. Structured item pipeline: parse docs into data (125 items, AUD diff per item), the AI fills a form item by item, code verifies. | Most checkable, cheapest, best learning per item; but hides Chafic's prompts and was hard for Roy to follow. | Rejected. |
| C. Just a saved chat workflow (copy prompts into chat). | No build cost; no progress view, no rules, no completeness checks — the current pain. | Rejected. |

Cost is **not a constraint** (Roy): attach the full fixed documents on every call.

## 6. Decided design

### 6.1 Main screen (layout A: cards — Roy's pick)

- One card per addiction, with status: *Approved ✔ · Needs your review · Writing… (progress) · Not started*. Alcohol is first and approved.
- **+ Add addiction**: name (e.g. "Opioids"), optional notes, optional extra files.
- **Fixed documents** panel: open/read docs 1 and 2 and the alcohol example (docs 3 and 4).
- **Prompts** panel: Prompt 1 (framework) and Prompt 2 (resource plan), editable inline or via Prompt Builder.
- **Rules learned** panel: every saved rule with its source (who, when, text/voice, which addiction), editable and deletable.

### 6.2 Prompts

- Seeded from Chafic's real prompts in his chat "An extensive inventory of pathways
  into addiction" (chat id `46f9ac71-cdf6-433d-9e5a-d1418e58f0e1`), already
  retrieved from production with Roy's permission:
  - **Prompt 1** = turn 4 ("Revisit the list titled 'An actionable rehabilitation framework'… focuses exclusively on alcohol use disorder (AUD)…"). Turn 5 is the same text with doc 2 pasted below it, so the page attaches doc 2 instead.
  - **Prompt 2** = turn 6 ("Act as an addiction-treatment program designer…").
  - Both were answered by **GPT-6 Astra Pro alone** (no council/referee in that chat).
- Alcohol-specific words become a placeholder for the chosen addiction. Both prompts
  tell the model to use "attached documents containing my previous work on… AUD";
  the seeded templates change this to "the addiction's extra files, if any". Chafic
  reviews the seeded templates (with Prompt Builder) before the first run.
- Alcohol's three source files from Chafic's chats ("Consolidated AUD rehabilitation
  protocol.txt", "AUD rehabilitation protocol and resources.txt", "PROMT BUILDER:
  ALCOHOL PROTOCOL AND RESOURCES.txt") are imported as Alcohol's extra files, for
  reading and reference. *(Builder call.)*
- The prompts are shared by all addictions. Edits are versioned; each generated
  document records which prompt version produced it.

### 6.3 What each run receives

| Run | Inputs |
|---|---|
| Framework (Prompt 1) | Prompt 1 with the addiction filled in · doc 1 · doc 2 · alcohol framework (doc 3) as the example of the expected output · all active rules · the addiction's notes/extra files |
| Resource plan (Prompt 2) | Prompt 2 with the addiction filled in · doc 1 · doc 2 · **the approved framework of this addiction** · alcohol resource plan (doc 4) as the example · all active rules · notes/extra files |

Runs happen in the background; the card shows progress; Chafic can leave the page.

### 6.4 Completeness

Outputs are too long for one model answer (doc 3 ≈ 135 rows × 5 columns). The
run must produce the **whole** document without truncation and must be verified:
every base item (1–125) appears in the framework with one of the labels
**Unchanged / Modified / Added / Removed (with a reason)**; removed items are listed
in the "Removed items" section (Chafic's prompt already asks for this, and
behavioural addictions may genuinely drop items such as withdrawal); added items
are numbered A1, A2…; and every non-removed framework item appears in the resource
plan's coverage register. Missing items block "ready for review" and are shown to
Chafic. *(Builder call on the labels, from the prompt's own wording.)*

### 6.5 Review, corrections and learning

- The generated document is shown in readable form, section by section.
- Chafic corrects by typing or by voice (reuse the existing recorder + transcription).
- For each correction the AI: (1) revises the affected parts → new draft version,
  with the changes highlighted; (2) proposes a rule written in plain words. Chafic
  chooses **Save as rule for all addictions**, **Only this addiction**, or **Don't save**.
- Saved rules are included in every later run (both prompts).
- When a new rule is saved, addictions already approved **in the builder** are flagged
  "a new rule may affect this — re-check". Nothing is regenerated automatically;
  Chafic may regenerate or dismiss the flag.
- **Alcohol is the fixed example**: its documents are the original `Filings/` files,
  never regenerated and never flagged, so every run compares against the same
  example. *(Builder call: avoids alcohol becoming its own example.)*

### 6.6 Approval and saving

- **Approve framework** → unlocks the resource plan for that addiction.
- **Approve resource plan** → addiction done.
- Approved documents are saved in the app with his other documents (see 7) and are
  downloadable as Word, laid out like the AUD files (landscape A3, same tables and labels).
- Earlier versions remain viewable.

### 6.7 Where it lives

- New sidebar entry "Protocol Builder" in the main app (not the admin area).
- **Access (Roy, 30 Nov):** only Chafic and the org's owners/admins can see and use
  it. Other members (e.g. Fred) do not see it; other organizations do not see it.
  Data belongs to the Acme org; approved files go to the Library of the person who
  approves them.
- **Delivery (Roy, 30 Nov):** goes live on the platform so Chafic can test and change
  it. Version 1 first: cards, add addiction, fixed docs reader, editable prompts
  with Prompt Builder, framework → plan generation with completeness check,
  text/voice corrections with rules, approve, save to Library (Markdown/text).
  Version 2 right after: Word export in the A3 layout, highlighted changes between
  drafts, re-check flags on earlier addictions.
- **One model per run**, not a council, because that is how Chafic's documents were
  made. Default GPT-6 Astra Pro; Chafic can pick another single model. Cost per run
  is shown, as elsewhere in the app. *(Builder call.)*
- Every run sends the full documents; no retrieval/RAG and no chat "large
  document" chunking (everything fits in the model's context; see 6.4 for output
  length).

## 7. Left to the builder

- Data model, API shape, worker/queue choice (existing ARQ workers are the default).
- How long outputs are split and reassembled (e.g. one call per framework category
  plus the closing sections) and how the resource plan is split, as long as 6.4 holds.
- How prompt templates mark the addiction placeholder.
- Where "saved with his other documents" lands: Library (a folder per addiction,
  `.docx` items) is the suggested home; Saved Documents only holds chat-turn snapshots.
- Word generation library and exact styling, matching the A3 originals closely.
- How the alcohol documents in `Filings/` are imported as the seed (they are
  currently untracked in the repo).
- Diff/highlight presentation for revised drafts.
