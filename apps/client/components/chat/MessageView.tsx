"use client";

import { CHIP, SourceCard, sourceId } from "@/components/chat/Sources";
import type { Citation } from "@/lib/api";
import { button } from "@/lib/ui";

export type MessageStatus = "done" | "streaming" | "error" | "stopped";

export interface UiMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  refused: boolean;
  status: MessageStatus;
  errorText?: string;
}

const MARKER = /\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\]/g;

/** Turns "[1]" / "[1, 2]" markers in the answer into chips that jump to the matching source. */
function renderWithCitations(text: string, cited: Set<number>, onCite: (n: number) => void) {
  const nodes: React.ReactNode[] = [];
  let last = 0;
  let key = 0;
  for (const match of text.matchAll(MARKER)) {
    const start = match.index ?? 0;
    if (start > last) nodes.push(text.slice(last, start));
    const numbers = match[1].split(/\s*,\s*/).map(Number);
    nodes.push(
      <span key={key++} className="mx-0.5 inline-flex gap-0.5 whitespace-nowrap">
        {numbers.map((n) =>
          cited.has(n) ? (
            <button key={n} onClick={() => onCite(n)} aria-label={`Show source ${n}`} className={`${CHIP} hover:brightness-95`}>
              {n}
            </button>
          ) : (
            <span key={n} className="text-muted">
              [{n}]
            </span>
          ),
        )}
      </span>,
    );
    last = start + match[0].length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

interface Props {
  message: UiMessage;
  selected: boolean; // its sources are the ones shown in the side panel
  activeSource: number | null;
  onCite: (index: number | null) => void;
  onRetry?: () => void;
}

export function MessageView({ message, selected, activeSource, onCite, onRetry }: Props) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end pt-8 first:pt-0">
        <p className="max-w-[min(42rem,85%)] rounded-2xl rounded-br-md bg-accent-soft px-4 py-2.5 whitespace-pre-wrap">
          {message.content}
        </p>
      </div>
    );
  }

  const streaming = message.status === "streaming";
  const interactive = message.status === "done" && message.citations.length > 0;
  const cited = new Set(message.citations.map((c) => c.index));

  return (
    <article className="pt-5">
      <div className="max-w-[72ch] font-serif text-[17px] leading-[1.7] whitespace-pre-wrap">
        {interactive ? renderWithCitations(message.content, cited, onCite) : message.content}
        {streaming && (
          <span aria-hidden className="ml-0.5 inline-block h-[1.05em] w-0.5 translate-y-[0.2em] animate-pulse bg-ink" />
        )}
        {streaming && message.content === "" && (
          <span className="font-sans text-[14.5px] text-muted">Searching your documents</span>
        )}
      </div>

      {message.status === "done" && message.refused && message.citations.length === 0 && (
        <p className="mt-3 inline-block rounded-md bg-sunken px-2.5 py-1 text-[13px] text-muted">
          No document backs this answer.
        </p>
      )}

      {message.status === "error" && (
        <div role="alert" className="mt-3 max-w-[72ch] rounded-md border border-bad/30 bg-bad/5 px-3 py-2 text-bad">
          <p>{message.errorText ?? "The answer couldn't be completed."}</p>
          {onRetry && (
            <button onClick={onRetry} className={`${button.small} mt-2`}>
              Ask again
            </button>
          )}
        </div>
      )}

      {message.status === "stopped" && (
        <p className="mt-2 flex items-center gap-3 text-[13.5px] text-muted">
          Stopped.
          {onRetry && (
            <button onClick={onRetry} className={button.small}>
              Ask again
            </button>
          )}
        </p>
      )}

      {interactive && (
        <>
          {/* Wide screens show sources in the side panel; this button selects this answer's. */}
          <button
            onClick={() => onCite(null)}
            className={`mt-3 hidden items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[12.5px] xl:inline-flex ${
              selected ? "border-accent/40 bg-accent-soft text-accent" : "border-rule text-muted hover:text-ink"
            }`}
          >
            {message.citations.length} {message.citations.length === 1 ? "source" : "sources"}
          </button>

          <section aria-label="Sources" className="mt-4 max-w-[72ch] xl:hidden">
            <h3 className="text-[12px] font-medium tracking-wide text-faint uppercase">Sources</h3>
            <ol className="mt-2 space-y-2">
              {message.citations.map((c) => (
                <SourceCard
                  key={c.chunk_id}
                  citation={c}
                  id={sourceId("inline", message.id, c.index)}
                  active={selected && activeSource === c.index}
                />
              ))}
            </ol>
          </section>
        </>
      )}
    </article>
  );
}
