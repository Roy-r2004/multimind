import { memo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { normalizeDocumentMarkdown, protocolDocumentTables } from "@/lib/protocols/markdown";
import type { ItemLabel } from "@/lib/protocols/status";
import { cn } from "@/lib/utils";

const LABEL_CELL: Record<ItemLabel, string> = {
  unchanged: "border-l-slate-200 text-foreground/80",
  modified: "border-l-amber-400 text-amber-900",
  added: "border-l-emerald-500 text-emerald-900",
  removed: "border-l-rose-400 text-rose-800",
};

const STICKY_SHADOW = "shadow-[1px_0_0_var(--color-border)]";

const components: Components = {
  h1: ({ children }) => (
    <h2 className="mb-4 mt-10 text-2xl font-semibold leading-tight text-foreground first:mt-0">
      {children}
    </h2>
  ),
  h2: ({ children }) => (
    <h3 className="mb-3 mt-9 text-xl font-semibold leading-snug text-foreground first:mt-0">
      {children}
    </h3>
  ),
  h3: ({ children }) => (
    <h4 className="mb-2 mt-7 text-base font-semibold leading-snug text-foreground first:mt-0">
      {children}
    </h4>
  ),
  h4: ({ children }) => (
    <h5 className="mb-2 mt-5 font-sans text-sm font-semibold text-foreground first:mt-0">
      {children}
    </h5>
  ),
  h5: ({ children }) => (
    <h6 className="mb-1.5 mt-4 font-sans text-sm font-medium text-foreground first:mt-0">
      {children}
    </h6>
  ),
  p: ({ children }) => (
    <p className="mb-3 max-w-[78ch] text-[0.9375rem] leading-[1.7] text-foreground/90 last:mb-0">
      {children}
    </p>
  ),
  ul: ({ children }) => (
    <ul className="mb-4 max-w-[78ch] list-disc space-y-1.5 pl-5 text-[0.9375rem] leading-[1.65] text-foreground/90 last:mb-0">
      {children}
    </ul>
  ),
  ol: ({ children, start }) => (
    <ol
      start={start}
      className="mb-4 max-w-[78ch] list-decimal space-y-1.5 pl-5 text-[0.9375rem] leading-[1.65] text-foreground/90 last:mb-0"
    >
      {children}
    </ol>
  ),
  li: ({ children }) => <li className="pl-0.5 marker:text-muted-foreground">{children}</li>,
  blockquote: ({ children }) => (
    <blockquote className="mb-4 max-w-[78ch] border-l-2 border-primary/30 bg-muted/40 py-2 pl-4 text-[0.9375rem] leading-relaxed text-foreground/85">
      {children}
    </blockquote>
  ),
  hr: () => <hr className="my-8 border-border/80" />,
  strong: ({ children }) => <strong className="font-semibold text-foreground">{children}</strong>,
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
  code: ({ children }) => (
    <code className="rounded-md bg-muted px-1.5 py-0.5 font-mono text-[0.8125rem] text-foreground/90">
      {children}
    </code>
  ),
  pre: ({ children }) => (
    <pre className="mb-4 overflow-x-auto rounded-xl bg-muted p-3 text-[0.8125rem] [&_code]:bg-transparent [&_code]:p-0">
      {children}
    </pre>
  ),
  table: ({ children, node }) => {
    const idTable = Boolean(node?.properties?.dataIdTable);
    return (
      <div
        role="region"
        aria-label="Table"
        tabIndex={0}
        className="my-5 max-w-full overflow-auto rounded-xl border border-border bg-card outline-none focus-visible:ring-2 focus-visible:ring-ring/40 md:max-h-[72vh]"
      >
        <table
          className={cn(
            "w-full border-separate border-spacing-0 text-left text-[0.8125rem] leading-relaxed",
            "[&_tbody_tr>td]:bg-card [&_tbody_tr:nth-child(even)>td]:bg-[oklch(0.985_0.006_235)]",
            "[&_tbody_tr:hover>td]:bg-[oklch(0.965_0.02_235)] [&_tbody_tr:last-child>td]:border-b-0",
            idTable ? "min-w-[62rem]" : "min-w-[40rem]",
          )}
        >
          {children}
        </table>
      </div>
    );
  },
  th: ({ children, node, style }) => {
    const sticky = Boolean(node?.properties?.dataSticky);
    return (
      <th
        style={style}
        className={cn(
          "sticky top-0 z-10 border-b border-border bg-muted px-3.5 py-2.5 align-bottom text-xs font-semibold text-foreground",
          sticky && cn("left-0 z-20 min-w-[8.5rem]", STICKY_SHADOW),
        )}
      >
        {children}
      </th>
    );
  },
  td: ({ children, node, style }) => {
    const sticky = Boolean(node?.properties?.dataSticky);
    const label = node?.properties?.dataLabel as ItemLabel | undefined;
    return (
      <td
        style={style}
        className={cn(
          "border-b border-border/60 px-3.5 py-3 align-top text-foreground/90 [overflow-wrap:anywhere]",
          sticky && cn("sticky left-0 z-[1] min-w-[8.5rem] max-w-[12rem]", STICKY_SHADOW),
          label && cn("border-l-[3px] font-medium", LABEL_CELL[label]),
        )}
      >
        {children}
      </td>
    );
  },
};

const REMARK_PLUGINS = [remarkGfm];
const REHYPE_PLUGINS = [protocolDocumentTables];

function DocumentReaderInner({ markdown, className }: { markdown: string; className?: string }) {
  const text = normalizeDocumentMarkdown(markdown);
  if (!text) return null;
  return (
    <div className={cn("min-w-0 max-w-full break-words", className)}>
      <ReactMarkdown
        remarkPlugins={REMARK_PLUGINS}
        rehypePlugins={REHYPE_PLUGINS}
        components={components}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}

/** Renders a Protocol Builder document (Markdown with large tables) for reading. */
export const DocumentReader = memo(DocumentReaderInner);
