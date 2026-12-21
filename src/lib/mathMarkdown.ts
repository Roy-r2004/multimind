/**
 * Presentation-only math delimiter repair for MessageContent.
 *
 * Models emit $, $$, \( \), and \[ \] math, sometimes with HTML entities or
 * unfinished delimiters while a response is still streaming. This rewrite
 * runs only on the presentation string. Stored answers are never modified.
 */

type Fence = { char: "`" | "~"; length: number };

const MATH_ENTITIES: Record<string, string> = {
  "&dollar;": "$",
  "&#36;": "$",
  "&#x24;": "$",
  "&bsol;": "\\",
  "&#92;": "\\",
  "&#x5c;": "\\",
  "&lpar;": "(",
  "&rpar;": ")",
  "&lsqb;": "[",
  "&rsqb;": "]",
  "&lt;": "<",
  "&gt;": ">",
  "&amp;": "&",
  "&nbsp;": " ",
  "&#60;": "<",
  "&#62;": ">",
  "&#38;": "&",
};

export function presentMathMarkdown(source: string): string {
  const lines = source.replace(/\r\n/g, "\n").replace(/\r/g, "\n").split("\n");
  const out: string[] = [];
  let fence: Fence | null = null;
  let pending: string[] = [];

  const flushPending = () => {
    if (pending.length === 0) return;
    out.push(transformMathRegion(pending.join("\n")));
    pending = [];
  };

  for (const line of lines) {
    if (fence) {
      out.push(line);
      if (closesFence(line, fence)) fence = null;
      continue;
    }

    const opened = openFence(line);
    if (opened) {
      flushPending();
      fence = opened;
      out.push(line);
      continue;
    }

    pending.push(line);
  }

  flushPending();
  return out.join("\n");
}

function transformMathRegion(region: string): string {
  return mapOutsideInlineCode(region, (chunk) => {
    const decoded = decodeEntities(chunk, MATH_ENTITIES);
    const withTex = convertTexDelimiters(decoded);
    return normalizeDollarMath(withTex);
  });
}

function convertTexDelimiters(text: string): string {
  const displayConverted = text.replace(
    /\\{1,2}\[([\s\S]*?)\\{1,2}\]/g,
    (full, inner: string) => (looksLikeDisplayMath(inner) ? toDisplayMath(inner) : full),
  );
  return displayConverted.replace(/\\{1,2}\(([\s\S]*?)\\{1,2}\)/g, (_full, inner: string) => {
    return `$${prepareMathInner(inner)}$`;
  });
}

function normalizeDollarMath(text: string): string {
  let out = "";
  let index = 0;

  while (index < text.length) {
    if (text[index] === "$" && !isEscaped(text, index)) {
      if (text[index + 1] === "$") {
        const close = findDisplayClose(text, index + 2);
        if (close == null) {
          out += `\\$\\$${text.slice(index + 2)}`;
          break;
        }
        out += toDisplayMath(text.slice(index + 2, close));
        index = close + 2;
        continue;
      }

      const close = findInlineClose(text, index + 1);
      if (close == null) {
        out += text[index];
        index += 1;
        continue;
      }

      const inner = text.slice(index + 1, close);
      if (looksLikeInlineMath(inner)) {
        out += `$${prepareMathInner(inner)}$`;
      } else {
        out += `\\$${inner}\\$`;
      }
      index = close + 1;
      continue;
    }

    out += text[index];
    index += 1;
  }

  return out;
}

function toDisplayMath(inner: string): string {
  return `\n$$\n${prepareMathInner(inner).trim()}\n$$\n`;
}

function prepareMathInner(inner: string): string {
  return decodeEntities(inner, MATH_ENTITIES).replace(/(^|[^\\])\|/g, "$1\\vert ");
}

function looksLikeDisplayMath(inner: string): boolean {
  const value = inner.trim();
  if (!value) return false;
  return /\\[A-Za-z]+|[\^_=+\-*/<>]|\\[{}]/.test(value);
}

function looksLikeInlineMath(inner: string): boolean {
  const value = inner.trim();
  if (!value) return false;
  if (isCurrencyAmount(value)) return false;
  if (/^\d/.test(value) && /\s/.test(value) && !/[\\^_{}=]/.test(value)) return false;
  if (/[\\^_{}]/.test(value)) return true;
  if (/[=<>]/.test(value) && /[A-Za-z0-9]/.test(value)) return true;
  if (/^[A-Za-z][A-Za-z0-9]*$/.test(value)) return true;
  if (/[+\-*/]/.test(value) && /[A-Za-z0-9]/.test(value)) return true;
  return /[A-Za-z]/.test(value) && /[0-9]/.test(value);
}

function isCurrencyAmount(value: string): boolean {
  return /^\d{1,3}(?:,\d{3})*(?:\.\d+)?$/.test(value) || /^\d+(?:\.\d+)?$/.test(value);
}

function findDisplayClose(text: string, start: number): number | null {
  for (let index = start; index < text.length - 1; index += 1) {
    if (text[index] === "$" && text[index + 1] === "$" && !isEscaped(text, index)) {
      return index;
    }
  }
  return null;
}

function findInlineClose(text: string, start: number): number | null {
  for (let index = start; index < text.length; index += 1) {
    if (text[index] === "\n") return null;
    if (text[index] === "$" && !isEscaped(text, index) && text[index + 1] !== "$") {
      return index;
    }
  }
  return null;
}

function isEscaped(text: string, index: number): boolean {
  let slashes = 0;
  for (let cursor = index - 1; cursor >= 0 && text[cursor] === "\\"; cursor -= 1) {
    slashes += 1;
  }
  return slashes % 2 === 1;
}

function decodeEntities(text: string, entities: Record<string, string>): string {
  return text.replace(
    /&(?:dollar|bsol|lpar|rpar|lsqb|rsqb|lt|gt|amp|nbsp|#36|#x24|#92|#x5c|#60|#62|#38);/gi,
    (entity) => entities[entity.toLowerCase()] ?? entity,
  );
}

function mapOutsideInlineCode(text: string, map: (chunk: string) => string): string {
  let out = "";
  let index = 0;

  while (index < text.length) {
    if (text[index] === "`") {
      const ticks = tickRun(text, index);
      const close = findClosingTicks(text, index + ticks, ticks);
      if (close != null) {
        out += text.slice(index, close + ticks);
        index = close + ticks;
        continue;
      }
    }

    const next = text.indexOf("`", index);
    const end = next === -1 ? text.length : next;
    out += map(text.slice(index, end));
    index = end;
  }

  return out;
}

function tickRun(text: string, start: number): number {
  let count = 0;
  while (text[start + count] === "`") count += 1;
  return count;
}

function findClosingTicks(text: string, start: number, ticks: number): number | null {
  let index = start;
  while (index < text.length) {
    if (text[index] !== "`") {
      index += 1;
      continue;
    }
    const run = tickRun(text, index);
    if (run === ticks) return index;
    index += run;
  }
  return null;
}

function openFence(line: string): Fence | null {
  const match = /^[ \t]{0,3}(`{3,}|~{3,})(.*)$/.exec(line);
  if (!match) return null;
  const marker = match[1];
  const info = match[2];
  if (marker[0] === "`" && info.includes("`")) return null;
  return { char: marker[0] as "`" | "~", length: marker.length };
}

function closesFence(line: string, fence: Fence): boolean {
  const match = /^[ \t]{0,3}(`{3,}|~{3,})[ \t]*$/.exec(line);
  if (!match) return false;
  const marker = match[1];
  return marker[0] === fence.char && marker.length >= fence.length;
}
