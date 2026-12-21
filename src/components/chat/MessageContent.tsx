import { memo, useMemo, useRef, useState, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";
import ReactMarkdown, { type Components, type ExtraProps } from "react-markdown";
import type { PluggableList } from "unified";
import rehypeKatex from "rehype-katex";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import { toast } from "sonner";
import { presentAnswerMarkdown } from "@/lib/answerMarkdown";
import { groupAnswerSections } from "@/lib/answerSections";
import { presentMathMarkdown } from "@/lib/mathMarkdown";
import { copyRichContent } from "@/lib/richClipboard";
import { cn } from "@/lib/utils";
import { verdictTablePlainText } from "@/lib/verdictTableCopy";
import { preserveOrderedListValues } from "@/lib/preserveOrderedListValues";

type MessageContentProps = {
  children: string;
  className?: string;
  /** Typography and spacing appropriate to the surface rendering the Markdown. */
  variant?: "default" | "verdict";
  /** Allow document previews to reuse Verdict typography without copy controls. */
  showTableCopy?: boolean;
  /** Tighter typography for model answer cards */
  compact?: boolean;
  /** Softer color for secondary text (e.g. verdict reasoning) */
  muted?: boolean;
  /**
   * Keep the current section's title visible while its text scrolls. No ancestor between
   * this and the page's scroller may use overflow-hidden (use overflow-clip instead).
   */
  stickyHeadings?: boolean;
};

/**
 * Tables grow with their rows and wrap cell text so the conversation scroller is the only
 * scrollbar. Column widths share the available response width.
 */
const TABLE_FRAME = "min-w-0 max-w-full rounded-lg border border-border bg-card";
const TABLE =
  "w-full table-fixed border-separate border-spacing-0 text-left [&_tbody_tr:nth-child(even)]:bg-muted/30 [&_tbody_tr:last-child>td]:border-b-0";

const SECTION_SPACING = {
  default: { h1: "mt-4", h2: "mt-3", h3: "mt-3", h4: "mt-2" },
  verdict: { h1: "mt-7", h2: "mt-6", h3: "mt-5", h4: "mt-4" },
} as const;

function buildComponents(compact: boolean, variant: "default" | "verdict" = "default"): Components {
  const isVerdict = variant === "verdict";
  const text = compact ? "text-[0.8125rem]" : "text-sm";
  const heading = compact ? "text-sm" : "text-base";
  const codeSize = compact ? "text-[0.75rem]" : "text-[0.8125rem]";

  return {
    p: ({ children }) => (
      <p
        className={cn(
          isVerdict ? "mb-4 text-[0.9375rem] leading-[1.75] sm:text-base" : "mb-3 leading-[1.7]",
          "last:mb-0",
          !isVerdict && text,
        )}
      >
        {children}
      </p>
    ),
    ul: ({ children }) => (
      <ul
        className={cn(
          isVerdict
            ? "mb-4 list-disc space-y-2 pl-6 text-[0.9375rem] leading-[1.7] sm:text-base [&_ol]:mt-2 [&_ul]:mt-2"
            : "mb-3 list-disc space-y-1.5 pl-5",
          "last:mb-0",
          !isVerdict && text,
        )}
      >
        {children}
      </ul>
    ),
    ol: ({ children, start }) => (
      <ol
        start={start}
        className={cn(
          isVerdict
            ? "mb-4 list-decimal space-y-2 pl-6 text-[0.9375rem] leading-[1.7] sm:text-base [&_ol]:mt-2 [&_ul]:mt-2"
            : "mb-3 list-decimal space-y-1.5 pl-5",
          "last:mb-0",
          !isVerdict && text,
        )}
      >
        {children}
      </ol>
    ),
    li: ({ children, value }) => <li value={value} className="pl-0.5 marker:text-muted-foreground">{children}</li>,
    h1: ({ children }) => (
      <h3
        className={cn(
          isVerdict
            ? "mb-3 mt-7 text-xl font-semibold leading-tight tracking-tight sm:text-2xl"
            : "mb-2 mt-4 font-semibold",
          "first:mt-0",
          !isVerdict && heading,
        )}
      >
        {children}
      </h3>
    ),
    h2: ({ children }) => (
      <h4
        className={cn(
          isVerdict
            ? "mb-2.5 mt-6 text-lg font-semibold leading-snug tracking-tight sm:text-xl"
            : "mb-2 mt-3 font-semibold",
          "first:mt-0",
          !isVerdict && heading,
        )}
      >
        {children}
      </h4>
    ),
    h3: ({ children }) => (
      <h5
        className={cn(
          isVerdict
            ? "mb-2 mt-5 text-base font-semibold leading-snug sm:text-lg"
            : "mb-1.5 mt-3 font-medium",
          "first:mt-0",
          !isVerdict && text,
        )}
      >
        {children}
      </h5>
    ),
    h4: ({ children }) => (
      <h6
        className={cn(
          isVerdict ? "mb-1.5 mt-4 text-base font-semibold" : "mb-1 mt-2 font-medium",
          "first:mt-0",
          !isVerdict && text,
        )}
      >
        {children}
      </h6>
    ),
    blockquote: ({ children }) => (
      <blockquote
        className={cn(
          isVerdict
            ? "mb-5 border-l-2 border-primary/25 bg-muted/30 py-2 pl-4 text-[0.9375rem] leading-relaxed italic sm:text-base"
            : "mb-3 border-l-2 border-primary/25 bg-muted/30 py-1 pl-3 italic",
          "last:mb-0",
          !isVerdict && text,
        )}
      >
        {children}
      </blockquote>
    ),
    hr: () => <hr className={cn(isVerdict ? "my-6" : "my-4", "border-border/80")} />,
    strong: ({ children }) => <strong className="font-semibold text-foreground">{children}</strong>,
    em: ({ children }) => <em className="italic">{children}</em>,
    a: ({ href, children }) => (
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        className="font-medium text-primary underline decoration-primary/40 underline-offset-2 hover:decoration-primary"
      >
        {children}
      </a>
    ),
    code: ({ className, children, ...props }) => {
      const isBlock = Boolean(className?.includes("language-"));
      if (isBlock) {
        return (
          <code
            className={cn(
              "block overflow-x-auto rounded-lg bg-muted/90 px-3 py-2.5 font-mono leading-relaxed text-foreground/90",
              codeSize,
              className,
            )}
            {...props}
          >
            {children}
          </code>
        );
      }
      return (
        <code
          className={cn(
            "rounded-md bg-muted/90 px-1.5 py-0.5 font-mono text-foreground/90",
            codeSize,
          )}
          {...props}
        >
          {children}
        </code>
      );
    },
    pre: ({ children }) => (
      <pre className={cn(isVerdict ? "mb-5" : "mb-3", "overflow-x-auto rounded-lg last:mb-0")}>
        {children}
      </pre>
    ),
    // Sections from groupAnswerSections: the heading is now a first child (so has no top
    // margin of its own) and the section carries that spacing instead.
    div: ({ children, node, ...props }) => {
      const level = node?.properties?.dataAnswerSection;
      if (!level) return <div {...props}>{children}</div>;
      const spacing = SECTION_SPACING[variant];
      return (
        <div className={cn("answer-section first:mt-0", spacing[level as keyof typeof spacing])}>
          {children}
        </div>
      );
    },
    table: ({ children }) => (
      <div
        role="region"
        aria-label="Table"
        className={cn(isVerdict ? "mb-5 mt-1" : "mb-3", TABLE_FRAME, "last:mb-0")}
      >
        <table className={cn(TABLE, codeSize)}>{children}</table>
      </div>
    ),
    thead: ({ children }) => <thead>{children}</thead>,
    th: ({ children }) => (
      <th className="sticky top-0 z-10 min-w-0 break-words border-b border-border bg-muted px-3 py-2 font-semibold whitespace-normal text-foreground [overflow-wrap:break-word] [&_a]:break-all [&_code]:break-all">
        {children}
      </th>
    ),
    td: ({ children }) => (
      <td className="min-w-0 break-words border-b border-border/60 px-3 py-2 align-top whitespace-normal [overflow-wrap:break-word] [&_a]:break-all [&_code]:break-all">
        {children}
      </td>
    ),
  };
}

const compactComponents = buildComponents(true);
const defaultComponents = buildComponents(false);
const verdictBaseComponents = buildComponents(false, "verdict");

type VerdictTableProps = ExtraProps & { children?: ReactNode };

function createVerdictComponents(sourceMarkdown: string): Components {
  function VerdictMarkdownTable({ children, node }: VerdictTableProps) {
    const tableRef = useRef<HTMLTableElement>(null);
    const [copied, setCopied] = useState(false);

    async function handleCopy() {
      const html = tableRef.current?.outerHTML;
      const plainText = verdictTablePlainText(sourceMarkdown, node?.position, html);
      try {
        await copyRichContent({ plainText, html, plainTextIsMarkdown: true });
        setCopied(true);
        toast.success("Table copied");
        window.setTimeout(() => setCopied(false), 2000);
      } catch {
        toast.error("Could not copy table");
      }
    }

    return (
      <div className="relative mb-5 mt-1 last:mb-0">
        <div
          className="mb-1 flex justify-end"
          data-verdict-table-copy-control=""
        >
          <button
            type="button"
            title={copied ? "Copied" : "Copy table"}
            aria-label={copied ? "Copied" : "Copy table"}
            onClick={() => void handleCopy()}
            className={cn(
              "inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[0.6875rem] font-medium transition",
              copied
                ? "text-primary"
                : "text-muted-foreground hover:bg-accent hover:text-foreground",
            )}
          >
            {copied ? (
              <Check className="size-3" aria-hidden />
            ) : (
              <Copy className="size-3" aria-hidden />
            )}
            {copied ? "Copied" : "Copy"}
          </button>
        </div>
        <div role="region" aria-label="Table" className={TABLE_FRAME}>
          <table ref={tableRef} className={cn(TABLE, "text-[0.8125rem]")}>
            {children}
          </table>
        </div>
      </div>
    );
  }

  return {
    ...verdictBaseComponents,
    table: VerdictMarkdownTable,
  };
}

const KATEX_OPTIONS = {
  strict: "ignore" as const,
  errorColor: "var(--destructive)",
  trust: false,
};
const REMARK_PLUGINS: PluggableList = [remarkGfm, remarkMath, remarkBreaks];
const REHYPE_PLUGINS: PluggableList = [[rehypeKatex, KATEX_OPTIONS], preserveOrderedListValues];
const REHYPE_PLUGINS_WITH_SECTIONS: PluggableList = [
  [rehypeKatex, KATEX_OPTIONS],
  preserveOrderedListValues,
  groupAnswerSections,
];

function normalizeMessageText(text: string): string {
  const cleaned = text
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/&nbsp;/gi, " ")
    .replace(/\r\n/g, "\n")
    .replace(/\r/g, "\n");
  return presentAnswerMarkdown(presentMathMarkdown(cleaned));
}

function MessageContentInner({
  children,
  className,
  variant = "default",
  showTableCopy = true,
  compact = false,
  muted = false,
  stickyHeadings = false,
}: MessageContentProps) {
  const text = normalizeMessageText(children ?? "").trim();
  const components = useMemo(() => {
    if (compact) return compactComponents;
    if (variant === "verdict") {
      return showTableCopy ? createVerdictComponents(text) : verdictBaseComponents;
    }
    return defaultComponents;
  }, [compact, variant, showTableCopy, text]);
  if (!text) return null;

  return (
    <div
      className={cn(
        "message-content min-w-0 max-w-full break-words [overflow-wrap:anywhere]",
        muted ? "text-muted-foreground" : "text-foreground/92",
        className,
      )}
    >
      <ReactMarkdown
        remarkPlugins={REMARK_PLUGINS}
        rehypePlugins={stickyHeadings ? REHYPE_PLUGINS_WITH_SECTIONS : REHYPE_PLUGINS}
        components={components}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}

export const MessageContent = memo(MessageContentInner);
