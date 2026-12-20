import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { Element, Root, RootContent } from "hast";

import { groupAnswerSections } from "../../src/lib/answerSections.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "../..");
const read = (path: string) => readFileSync(join(root, path), "utf8");

const el = (tagName: string, text: string): Element => ({
  type: "element",
  tagName,
  properties: {},
  children: [{ type: "text", value: text }],
});

function group(children: RootContent[]): Root {
  const tree: Root = { type: "root", children };
  groupAnswerSections()(tree);
  return tree;
}

function textOf(node: Root | RootContent): string {
  if (node.type === "text") return node.value;
  return "children" in node ? node.children.map((child) => textOf(child)).join("") : "";
}

test("each heading starts its own section, so the next heading pushes it away", () => {
  const tree = group([el("h2", "A"), el("p", "a1"), el("h3", "B"), el("p", "b1"), el("p", "b2")]);
  const sections = tree.children as Element[];
  assert.deepEqual(
    sections.map((section) => section.children.map((child) => (child as Element).tagName)),
    [["h2", "p"], ["h3", "p", "p"]],
  );
  assert.deepEqual(
    sections.map((section) => section.properties.dataAnswerSection),
    ["h2", "h3"],
  );
});

test("text before the first heading, and answers without headings, are left alone", () => {
  const intro = el("p", "intro");
  assert.equal(group([intro, el("h2", "A")]).children[0], intro);
  const plain = [el("p", "one"), el("p", "two")];
  assert.deepEqual(group([...plain]).children, plain);
});

test("grouping never changes the rendered text that saved pins point into", () => {
  const children = (): RootContent[] => [
    el("p", "intro"),
    { type: "text", value: "\n" },
    el("h1", "A"),
    { type: "text", value: "\n" },
    el("table", "t"),
    { type: "text", value: "\n" },
    el("h2", "B"),
  ];
  assert.equal(textOf(group(children())), textOf({ type: "root", children: children() }));
});

test("chat and shared answers pin section titles; their cards must not trap the stickiness", () => {
  const chat = read("src/routes/chat.tsx");
  const shared = read("src/routes/shared.$token.tsx");
  assert.equal(chat.match(/<MessageContent stickyHeadings>/g)?.length, 2);
  assert.match(chat, /<MessageContent variant="verdict" stickyHeadings>/);
  assert.equal(shared.match(/<MessageContent stickyHeadings>/g)?.length, 2);
  // overflow-hidden makes the card the scroll container, which disables sticky inside it.
  assert.equal(chat.match(/overflow-clip/g)?.length, 2);
  assert.match(shared, /overflow-clip rounded-2xl/);
});

test("answer tables stay in the conversation flow under an opaque pinned header", () => {
  const source = read("src/components/chat/MessageContent.tsx");
  assert.match(source, /TABLE_FRAME =\s*"[^"]*rounded-lg border/);
  assert.doesNotMatch(source, /TABLE_FRAME =\s*"[^"]*(?:max-h-|overflow-auto)/);
  assert.match(source, /<th className="sticky top-0 [^"]*bg-muted /);
  // Collapsed borders scroll away from a sticky cell.
  assert.doesNotMatch(source, /border-collapse/);
});
