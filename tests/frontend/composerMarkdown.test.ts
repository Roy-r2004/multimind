import assert from "node:assert/strict";
import test from "node:test";

import {
  decideComposerPaste,
  gfmTableBlockEndingAt,
  looksLikeMarkdown,
  normalizeComposerMarkdown,
} from "../../src/lib/composerMarkdown.ts";

const TABLE = `| Facility | Beds |
| --- | --- |
| North | 12 |`;

test("looksLikeMarkdown detects headings, lists, tables, and inline marks", () => {
  assert.equal(looksLikeMarkdown("Just a normal sentence."), false);
  assert.equal(looksLikeMarkdown("# Heading"), true);
  assert.equal(looksLikeMarkdown("- item"), true);
  assert.equal(looksLikeMarkdown("Use **bold** here"), true);
  assert.equal(looksLikeMarkdown(TABLE), true);
});

test("gfmTableBlockEndingAt finds a complete typed table", () => {
  const lines = ["Notes", "| Facility | Beds |", "| --- | --- |", "| North | 12 |"];
  assert.deepEqual(gfmTableBlockEndingAt(lines, 3), {
    start: 1,
    end: 3,
    markdown: TABLE,
  });
  assert.equal(gfmTableBlockEndingAt(["| Facility | Beds |"], 0), null);
});

test("decideComposerPaste parses Markdown and HTML tables, and leaves rich HTML native", () => {
  assert.deepEqual(decideComposerPaste("", TABLE), { action: "markdown", markdown: TABLE });
  assert.deepEqual(decideComposerPaste("<p>Hello world</p>", "Hello world"), { action: "native" });
  assert.deepEqual(decideComposerPaste("<strong>Hello</strong>", "Hello"), { action: "native" });
  const htmlTable = "<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>";
  const decision = decideComposerPaste(htmlTable, "A\tB\n1\t2");
  assert.equal(decision.action, "markdown");
  if (decision.action === "markdown") {
    assert.match(decision.markdown, /\| A \| B \|/);
  }
});

test("normalizeComposerMarkdown trims trailing blank lines from the editor", () => {
  assert.equal(normalizeComposerMarkdown("Hello\n\n"), "Hello");
  assert.equal(normalizeComposerMarkdown("Hello"), "Hello");
});
