/** Markdown helpers for the chat composer's live rich-text editor. */

import { decideLibraryTablePaste } from "./libraryHtmlTable.ts";

const MARKDOWN_HINT =
  /(^|\n)\s{0,3}(#{1,6}\s|[-*+]\s|\d+\.\s|>\s|```|~~~|\|.+\|)|(\*\*|__|~~|`|\[[^\]]+\]\([^)]+\))/;

const GFM_TABLE_SEPARATOR = /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/;

export function looksLikeMarkdown(text: string): boolean {
  const value = text.replace(/\r\n/g, "\n").trim();
  if (!value) return false;
  if (MARKDOWN_HINT.test(value)) return true;
  return value.split("\n").some((line, index, lines) => {
    if (index === 0) return false;
    return GFM_TABLE_SEPARATOR.test(line) && /\|/.test(lines[index - 1] ?? "");
  });
}

export function isGfmTableSeparator(line: string): boolean {
  return GFM_TABLE_SEPARATOR.test(line);
}

export function isGfmTableRow(line: string): boolean {
  const trimmed = line.trim();
  return trimmed.includes("|") && !isGfmTableSeparator(trimmed);
}

/** Collect a contiguous GFM table ending at `endIndex` (inclusive). */
export function gfmTableBlockEndingAt(
  lines: string[],
  endIndex: number,
): { start: number; end: number; markdown: string } | null {
  if (endIndex < 1 || endIndex >= lines.length) return null;
  if (!isGfmTableRow(lines[endIndex] ?? "") && !isGfmTableSeparator(lines[endIndex] ?? "")) {
    return null;
  }

  let start = endIndex;
  while (
    start > 0 &&
    (isGfmTableRow(lines[start - 1] ?? "") || isGfmTableSeparator(lines[start - 1] ?? ""))
  ) {
    start -= 1;
  }

  const block = lines.slice(start, endIndex + 1);
  if (block.length < 2) return null;
  if (!isGfmTableRow(block[0] ?? "") || !isGfmTableSeparator(block[1] ?? "")) return null;
  if (!block.slice(2).every((line) => isGfmTableRow(line))) return null;

  return { start, end: endIndex, markdown: block.join("\n") };
}

export function normalizeComposerMarkdown(markdown: string): string {
  return markdown.replace(/\u00a0/g, " ").replace(/\n+$/g, "");
}

export type ComposerPasteDecision = { action: "native" } | { action: "markdown"; markdown: string };

/**
 * Prefer source Markdown from our rich clipboard, convert HTML tables/lists,
 * otherwise parse pasted Markdown. Remaining HTML stays on the native path so
 * formatted browser content can be edited directly.
 */
export function decideComposerPaste(html: string, plainText: string): ComposerPasteDecision {
  const tableDecision = decideLibraryTablePaste(html, plainText);
  if (tableDecision.action === "insert") {
    return { action: "markdown", markdown: tableDecision.markdown };
  }
  if (plainText && looksLikeMarkdown(plainText) && !htmlHasRichFormatting(html)) {
    return { action: "markdown", markdown: plainText };
  }
  return { action: "native" };
}

function htmlHasRichFormatting(html: string): boolean {
  if (!html.trim()) return false;
  return /<(strong|b|em|i|u|h[1-6]|ul|ol|li|table|pre|code|a|blockquote)\b/i.test(html);
}
