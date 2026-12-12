"use client";

import { Icon } from "@/components/Icon";
import type { ConversationSummary } from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { button } from "@/lib/ui";

interface Props {
  conversations: ConversationSummary[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onNew: () => void;
}

export function ConversationList({ conversations, activeId, onSelect, onNew }: Props) {
  return (
    <div className="flex h-full flex-col">
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-rule pr-2.5 pl-4">
        <h2 className="font-medium">Conversations</h2>
        <button onClick={onNew} className={button.icon} aria-label="New conversation" title="New conversation">
          <Icon name="plus" className="size-4.5" />
        </button>
      </div>
      <nav aria-label="Conversations" className="flex-1 overflow-y-auto p-2">
        {conversations.length === 0 ? (
          <p className="px-2 py-2 text-[13.5px] text-muted">Questions you ask are saved here.</p>
        ) : (
          <ul className="space-y-0.5">
            {conversations.map((c) => {
              const active = c.id === activeId;
              return (
                <li key={c.id}>
                  <button
                    onClick={() => onSelect(c.id)}
                    aria-current={active ? "true" : undefined}
                    className={`block w-full rounded-md px-2.5 py-2 text-left ${
                      active ? "bg-accent-soft" : "hover:bg-sunken"
                    }`}
                  >
                    <span className={`block truncate text-[13.5px] ${active ? "font-medium text-ink" : ""}`}>
                      {c.title}
                    </span>
                    <span className="block text-[12px] text-faint">{relativeTime(c.updated_at)}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </nav>
    </div>
  );
}
