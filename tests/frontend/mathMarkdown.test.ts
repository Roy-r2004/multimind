import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { unified } from "unified";
import remarkParse from "remark-parse";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import remarkBreaks from "remark-breaks";
import remarkRehype from "remark-rehype";
import rehypeKatex from "rehype-katex";
import type { Element, Root, RootContent } from "hast";

import { presentAnswerMarkdown } from "../../src/lib/answerMarkdown.ts";
import { presentMathMarkdown } from "../../src/lib/mathMarkdown.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "../..");
const read = (path: string) => readFileSync(join(root, path), "utf8");

const messageContentSrc = read("src/components/chat/MessageContent.tsx");
const chatSrc = read("src/routes/chat.tsx");
const sharedSrc = read("src/routes/shared.$token.tsx");
const stylesSrc = read("src/styles.css");

function present(source: string): string {
  return presentAnswerMarkdown(presentMathMarkdown(source));
}

async function renderMath(source: string): Promise<Root> {
  const markdown = present(source);
  const processor = unified()
    .use(remarkParse)
    .use(remarkGfm)
    .use(remarkMath)
    .use(remarkBreaks)
    .use(remarkRehype)
    .use(rehypeKatex, { strict: "ignore", throwOnError: false });
  return (await processor.run(processor.parse(markdown), { value: markdown })) as Root;
}

function collect(node: Root | RootContent, visit: (node: Root | RootContent) => void) {
  visit(node);
  if ("children" in node) {
    for (const child of node.children) collect(child, visit);
  }
}

function classNames(tree: Root): string[] {
  const names: string[] = [];
  collect(tree, (node) => {
    if (node.type !== "element") return;
    const value = (node as Element).properties?.className;
    if (Array.isArray(value)) names.push(...value.map(String));
    else if (typeof value === "string") names.push(value);
  });
  return names;
}

function textOf(node: Root | RootContent): string {
  if (node.type === "text") return node.value;
  return "children" in node ? node.children.map((child) => textOf(child)).join("") : "";
}

function hasKatex(tree: Root): boolean {
  return classNames(tree).includes("katex");
}

test("inline and block dollar math become KaTeX", async () => {
  const inline = await renderMath("The mass-energy relation is $E=mc^2$.");
  const block = await renderMath("$$\n\\frac{1}{2}\n$$");
  assert.equal(hasKatex(inline), true);
  assert.equal(hasKatex(block), true);
  assert.equal(classNames(block).includes("katex-display"), true);
  assert.match(textOf(inline), /mass-energy/);
});

test("TeX parentheses and brackets render as inline and display math", async () => {
  const inline = await renderMath("A fraction \\(\\frac{a}{b}\\) stays in the sentence.");
  const block = await renderMath("\\[\n\\int_0^1 x^2 \\, dx\n\\]");
  assert.equal(hasKatex(inline), true);
  assert.equal(hasKatex(block), true);
  assert.equal(classNames(block).includes("katex-display"), true);
});

test("fractions, matrices, integrals, Greek letters, superscripts and subscripts render", async () => {
  const tree = await renderMath(
    [
      "Euler: $e^{i\\pi}+1=0$.",
      "",
      "$$",
      "\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}",
      "$$",
      "",
      "The Gaussian integral is $\\int_{-\\infty}^{\\infty} e^{-x^2}\\,dx = \\sqrt{\\pi}$.",
      "",
      "Subscripts use $x_i^2$ and Greek letters such as $\\alpha + \\beta$.",
    ].join("\n"),
  );
  const htmlClasses = classNames(tree);
  assert.equal(htmlClasses.filter((name) => name === "katex").length >= 4, true);
  assert.equal(htmlClasses.includes("mfrac") || htmlClasses.includes("sqrt"), true);
  assert.equal(htmlClasses.includes("mtable") || htmlClasses.includes("mord"), true);
  assert.match(textOf(tree), /Euler/);
});

test("HTML entities inside math are decoded before KaTeX", async () => {
  const tree = await renderMath("Compare &#36;x &lt; y&#36; and &dollar;\\alpha&dollar;.");
  assert.equal(classNames(tree).filter((name) => name === "katex").length >= 2, true);
  assert.equal(textOf(tree).includes("&lt;"), false);
  assert.equal(textOf(tree).includes("&#36;"), false);
});

test("currency, prose dollars, and code stay literal", async () => {
  const source = [
    "The plan costs $10 and $20 per seat.",
    "",
    "Keep `$E=mc^2$` as code.",
    "",
    "```tex",
    "$$\\frac{1}{2}$$",
    "\\(x^2\\)",
    "```",
  ].join("\n");
  const presented = presentMathMarkdown(source);
  assert.match(presented, /\\\$10 and \\\$20/);
  assert.match(presented, /`\$E=mc\^2\$`/);
  assert.match(presented, /```tex\n\$\$\\frac\{1\}\{2\}\$\$\n\\\(x\^2\\\)\n```/);

  const tree = await renderMath(source);
  assert.equal(hasKatex(tree), false);
  assert.match(textOf(tree), /\$10 and \$20/);
  assert.match(textOf(tree), /\$E=mc\^2\$/);
});

test("unclosed display math stays readable while a response is streaming", async () => {
  const partial = presentMathMarkdown("The integral is:\n$$\n\\int_0^1 x^2");
  assert.match(partial, /\\\$\\\$/);
  const tree = await renderMath("The integral is:\n$$\n\\int_0^1 x^2");
  assert.equal(hasKatex(tree), false);
  assert.match(textOf(tree), /integral/);

  const complete = await renderMath("The integral is:\n$$\n\\int_0^1 x^2\n$$");
  assert.equal(hasKatex(complete), true);
});

test("ordinary Markdown, tables, and escaped brackets stay intact", () => {
  const ordinary = "The answer is 42.\n\n- one\n- two\n\nSee \\[note\\] for context.";
  assert.equal(presentMathMarkdown(ordinary), ordinary);

  const table = "| Item | Price |\n| --- | --- |\n| Alpha | $10 |";
  assert.equal(present(table), table);
});

test("MessageContent renders math for Council, Verdict, and single-AI answers", () => {
  assert.match(messageContentSrc, /remarkMath/);
  assert.match(messageContentSrc, /rehypeKatex/);
  assert.match(messageContentSrc, /presentMathMarkdown\(cleaned\)/);
  assert.match(stylesSrc, /@import "katex\/dist\/katex\.min\.css"/);
  assert.match(stylesSrc, /\.message-content \.katex/);
  assert.match(stylesSrc, /\.dark \.message-content \.katex/);
  assert.match(chatSrc, /<MessageContent stickyHeadings>\{a\?\.text \?\? ""\}<\/MessageContent>/);
  assert.match(chatSrc, /<MessageContent variant="verdict" stickyHeadings>\{turn\.verdict\.text\}<\/MessageContent>/);
  assert.match(sharedSrc, /<MessageContent stickyHeadings>\{a\.text \?\? "-"\}<\/MessageContent>/);
  assert.match(sharedSrc, /<MessageContent stickyHeadings>\{turn\.verdict\.text\}<\/MessageContent>/);
});
