import type { Element, ElementContent, Root, RootContent } from "hast";
import { parseItemLabel } from "@/lib/protocols/status";

const LINE_BREAK = /^<br\s*\/?>$/i;
const ID_CELL = /^\s*A?\d{1,3}\s*(?:[—–-]|\.)/;

type HastNode = Root | RootContent | ElementContent;

function isElement(node: HastNode): node is Element {
  return node.type === "element";
}

function textOf(node: HastNode): string {
  if (node.type === "text") return node.value;
  if (isElement(node)) return node.children.map(textOf).join("");
  return "";
}

function childElements(node: Element, tagName?: string): Element[] {
  return node.children.filter(
    (child): child is Element => isElement(child) && (!tagName || child.tagName === tagName),
  );
}

function tableRows(table: Element): Element[] {
  return childElements(table).flatMap((section) =>
    section.tagName === "tr" ? [section] : childElements(section, "tr"),
  );
}

/**
 * Marks tables whose rows start with an item ID ("13 — Modified for AUD", "A2 — Added…",
 * "7. …") so the reader can pin that column while scrolling sideways and tint it by label.
 */
function markIdTable(table: Element) {
  const rows = tableRows(table);
  const bodyFirstCells = rows
    .map((row) => childElements(row)[0])
    .filter((cell): cell is Element => cell?.tagName === "td");
  if (!bodyFirstCells.some((cell) => ID_CELL.test(textOf(cell)))) return;

  table.properties.dataIdTable = true;
  for (const row of rows) {
    const first = childElements(row)[0];
    if (!first) continue;
    first.properties.dataSticky = true;
    if (first.tagName === "td") {
      const label = parseItemLabel(textOf(first));
      if (label) first.properties.dataLabel = label;
    }
  }
}

function walk(node: Root | Element) {
  node.children.forEach((child, index) => {
    // The Word → Markdown conversion joins cell paragraphs with <br>; render them as breaks.
    const raw = child as { type: string; value?: unknown };
    if (raw.type === "raw" && typeof raw.value === "string" && LINE_BREAK.test(raw.value.trim())) {
      node.children[index] = { type: "element", tagName: "br", properties: {}, children: [] };
      return;
    }
    if (isElement(child)) {
      if (child.tagName === "table") markIdTable(child);
      walk(child);
    }
  });
}

/** Rehype plugin for Protocol Builder documents. */
export function protocolDocumentTables() {
  return (tree: Root) => {
    walk(tree);
  };
}

export function normalizeDocumentMarkdown(markdown: string): string {
  return markdown.replace(/\r\n?/g, "\n").trim();
}
