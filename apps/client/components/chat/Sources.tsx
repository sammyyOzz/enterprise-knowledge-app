"use client";

import { Icon } from "@/components/Icon";
import type { Citation } from "@/lib/api";

export const CHIP =
  "inline-flex h-5 min-w-5 items-center justify-center rounded-[4px] bg-mark px-1 align-baseline font-sans text-[11.5px] font-semibold leading-none text-mark-ink";

export function sourceId(scope: "inline" | "panel", messageId: string, index: number) {
  return `src-${scope}-${messageId}-${index}`;
}

export function SourceCard({
  citation,
  id,
  active,
  onSelect,
}: {
  citation: Citation;
  id: string;
  active: boolean;
  onSelect?: () => void;
}) {
  const where = [
    citation.page_number ? `page ${citation.page_number}` : null,
    citation.version_number > 1 ? `version ${citation.version_number}` : null,
  ].filter(Boolean);

  return (
    <li
      id={id}
      onClick={onSelect}
      className={`rounded-lg border bg-surface p-3 transition-colors ${
        active ? "border-accent ring-3 ring-accent/10" : "border-rule"
      } ${onSelect ? "cursor-pointer hover:border-faint" : ""}`}
    >
      <div className="flex items-start gap-2.5">
        <span className={`${CHIP} mt-px`}>{citation.index}</span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-[13.5px] font-medium" title={citation.source_url ?? citation.filename}>
            {citation.source_url ? (
              <a
                href={citation.source_url}
                target="_blank"
                rel="noreferrer noopener"
                onClick={(e) => e.stopPropagation()}
                className="hover:text-accent hover:underline"
              >
                {citation.filename}
                <Icon name="external" className="ml-1 inline size-3 align-[-1px] text-faint" />
              </a>
            ) : (
              citation.filename
            )}
            {where.length > 0 && <span className="font-normal text-muted">, {where.join(", ")}</span>}
          </p>
          {citation.heading_path && <p className="truncate text-[12.5px] text-muted">{citation.heading_path}</p>}
        </div>
      </div>
      <p className="mt-2 border-l-2 border-mark pl-2.5 text-[13px] leading-relaxed text-muted">{citation.snippet}</p>
    </li>
  );
}

/** Right-hand panel on wide screens: the sources behind the selected answer. */
export function SourcesPanel({
  messageId,
  citations,
  activeIndex,
  onSelect,
}: {
  messageId: string | null;
  citations: Citation[];
  activeIndex: number | null;
  onSelect: (index: number) => void;
}) {
  return (
    <aside aria-label="Sources" className="hidden w-[clamp(320px,26vw,500px)] shrink-0 flex-col border-l border-rule bg-sunken xl:flex">
      <div className="flex h-14 shrink-0 items-center gap-2 border-b border-rule px-5">
        <Icon name="quote" className="size-4 text-muted" />
        <h2 className="font-medium">Sources</h2>
        {citations.length > 0 && <span className="text-muted">{citations.length}</span>}
      </div>
      {messageId && citations.length > 0 ? (
        <ol className="flex-1 space-y-2.5 overflow-y-auto p-4">
          {citations.map((c) => (
            <SourceCard
              key={c.chunk_id}
              citation={c}
              id={sourceId("panel", messageId, c.index)}
              active={activeIndex === c.index}
              onSelect={() => onSelect(c.index)}
            />
          ))}
        </ol>
      ) : (
        <div className="p-5 text-[13.5px] text-muted">
          <p>The passages an answer is based on appear here.</p>
          <p className="mt-2">
            Select a numbered marker such as <span className={CHIP}>1</span> in an answer to jump to its source.
          </p>
        </div>
      )}
    </aside>
  );
}
