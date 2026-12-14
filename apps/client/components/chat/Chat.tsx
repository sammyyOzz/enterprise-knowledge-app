"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Composer } from "@/components/chat/Composer";
import { ConversationList } from "@/components/chat/ConversationList";
import { MessageView, type UiMessage } from "@/components/chat/MessageView";
import { SourcesPanel, sourceId } from "@/components/chat/Sources";
import { Icon } from "@/components/Icon";
import {
  type ChatMessage,
  type ConversationSummary,
  type Usage,
  askStream,
  errorMessage,
  getConversation,
  getUsage,
  listConversations,
} from "@/lib/api";
import { uid } from "@/lib/format";
import { button } from "@/lib/ui";
import { useDocuments } from "@/lib/useDocuments";

/** Which answer's sources are shown, and which source is highlighted. */
interface Focus {
  messageId: string;
  index: number | null;
}

const WIDE = "(min-width: 1280px)"; // Tailwind's xl: the side panel is visible

function scrollToSource(id: string) {
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.getElementById(id)?.scrollIntoView({ block: "nearest", behavior: reduce ? "auto" : "smooth" });
}

/** "18 of 20 questions left today", or null when this account has no daily limit. */
function questionsLeft(usage: Usage | null): string | null {
  const limit = usage?.questions.limit;
  if (!usage || limit == null) return null;
  const left = Math.max(limit - usage.questions.used, 0);
  if (left === 0) return "No questions left today (resets at midnight UTC)";
  return `${left} of ${limit} ${limit === 1 ? "question" : "questions"} left today`;
}

function toUi(message: ChatMessage): UiMessage {
  return {
    id: message.id,
    role: message.role,
    content: message.content,
    citations: message.citations ?? [],
    refused: message.refused,
    status: "done",
  };
}

export function Chat({ workspaceId }: { workspaceId: string }) {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [listOpen, setListOpen] = useState(false); // small screens: list and chat take turns
  const [focus, setFocus] = useState<Focus | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  const { docs } = useDocuments(workspaceId);

  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const stickToBottom = useRef(true);

  const loadConversations = useCallback(async () => {
    try {
      setConversations(await listConversations(workspaceId));
    } catch {
      // the list is a convenience; asking questions still works without it
    }
  }, [workspaceId]);

  const loadUsage = useCallback(async () => {
    try {
      setUsage(await getUsage());
    } catch {
      // only feeds the "questions left" hint; the server enforces the limit either way
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount: state is set after the request resolves, not synchronously
    void loadConversations();
  }, [loadConversations]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount: state is set after the request resolves, not synchronously
    void loadUsage();
  }, [loadUsage]);

  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    const el = scrollRef.current;
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight;
  }, [messages]);

  function onScroll() {
    const el = scrollRef.current;
    if (el) stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 96;
  }

  function newConversation() {
    abortRef.current?.abort();
    setActiveId(null);
    setMessages([]);
    setFocus(null);
    setLoadError(null);
    setListOpen(false);
  }

  async function openConversation(id: string) {
    abortRef.current?.abort();
    setActiveId(id);
    setMessages([]);
    setFocus(null);
    setLoadError(null);
    setListOpen(false);
    stickToBottom.current = true;
    try {
      const conversation = await getConversation(id);
      setMessages(conversation.messages.map(toUi));
    } catch (e) {
      setLoadError(errorMessage(e));
    }
  }

  async function send(question: string) {
    const text = question.trim();
    if (!text || streaming) return;

    const assistantId = uid();
    setMessages((current) => [
      ...current,
      { id: uid(), role: "user", content: text, citations: [], refused: false, status: "done" },
      { id: assistantId, role: "assistant", content: "", citations: [], refused: false, status: "streaming" },
    ]);
    setInput("");
    setFocus(null); // the panel follows the newest answer
    setStreaming(true);
    stickToBottom.current = true;

    const controller = new AbortController();
    abortRef.current = controller;
    const patch = (changes: Partial<UiMessage>) =>
      setMessages((current) => current.map((m) => (m.id === assistantId ? { ...m, ...changes } : m)));

    let streamed = "";
    let finished = false;
    try {
      for await (const event of askStream(
        { workspace_id: workspaceId, question: text, conversation_id: activeId },
        controller.signal,
      )) {
        if (event.type === "meta") {
          setActiveId(event.conversation_id);
        } else if (event.type === "token") {
          streamed += event.text;
          patch({ content: streamed });
        } else if (event.type === "done") {
          finished = true;
          // The final text is authoritative: invalid citation markers have been removed from it.
          patch({ content: event.answer, citations: event.citations, refused: event.refused, status: "done" });
        } else if (event.type === "error") {
          finished = true;
          patch({ status: "error", errorText: event.message });
        }
      }
      if (!finished) patch({ status: "error", errorText: "The connection closed before the answer finished." });
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") patch({ status: "stopped" });
      else patch({ status: "error", errorText: errorMessage(e) });
    } finally {
      setStreaming(false);
      abortRef.current = null;
      void loadConversations();
      void loadUsage();
    }
  }

  function retry(assistantIndex: number) {
    const question = messages[assistantIndex - 1]?.content;
    if (!question) return;
    setMessages((current) => current.slice(0, assistantIndex - 1)); // drop the failed exchange
    void send(question);
  }

  const lastIndex = messages.length - 1;
  // The side panel shows the chosen answer's sources, or else the latest answer that has some.
  const latestWithSources = [...messages].reverse().find((m) => m.role === "assistant" && m.status === "done" && m.citations.length > 0);
  const panelMessage = messages.find((m) => m.id === focus?.messageId) ?? latestWithSources ?? null;
  const activeSource = focus && panelMessage && focus.messageId === panelMessage.id ? focus.index : null;

  function cite(messageId: string, index: number | null) {
    setFocus({ messageId, index });
    if (index === null) return;
    const wide = window.matchMedia(WIDE).matches;
    requestAnimationFrame(() => scrollToSource(sourceId(wide ? "panel" : "inline", messageId, index)));
  }

  const title = conversations.find((c) => c.id === activeId)?.title ?? (messages.length ? "New conversation" : "Ask");
  const ready = docs?.filter((d) => d.status === "ready") ?? [];

  return (
    <div className="flex h-full">
      <aside
        className={`${listOpen ? "flex" : "hidden"} w-full shrink-0 flex-col border-r border-rule md:flex md:w-64 lg:w-72`}
      >
        <ConversationList
          conversations={conversations}
          activeId={activeId}
          onSelect={(id) => void openConversation(id)}
          onNew={newConversation}
        />
      </aside>

      <section className={`${listOpen ? "hidden" : "flex"} min-w-0 flex-1 flex-col md:flex`}>
        <div className="flex h-14 shrink-0 items-center gap-3 border-b border-rule px-5 md:px-8">
          <button
            onClick={() => setListOpen(true)}
            className={`${button.icon} -ml-2 md:hidden`}
            aria-label="Show conversations"
          >
            <Icon name="list" className="size-4.5" />
          </button>
          <h1 className="min-w-0 truncate font-medium">{title}</h1>
          {messages.length > 0 && (
            <button onClick={newConversation} className={`${button.ghost} ml-auto`}>
              <Icon name="plus" /> New
            </button>
          )}
        </div>

        <div
          ref={scrollRef}
          onScroll={onScroll}
          role="log"
          aria-label="Conversation"
          aria-busy={streaming}
          className="flex-1 overflow-y-auto px-5 py-8 md:px-8"
        >
          {loadError && (
            <p role="alert" className="rounded-md border border-bad/30 bg-bad/5 px-3 py-2 text-bad">
              {loadError}
            </p>
          )}
          {messages.length === 0 && !loadError && (
            <div className="max-w-2xl">
              <h2 className="text-2xl font-semibold tracking-tight">What do you want to know?</h2>
              <p className="mt-2 text-muted">
                Answers come only from the documents in this workspace, and every claim points to the passage it
                rests on. If the documents don&apos;t cover something, you&apos;ll be told.
              </p>
              <div className="mt-8 rounded-xl border border-rule bg-sunken p-4">
                <div className="flex items-center justify-between gap-4">
                  <p className="text-[13.5px] font-medium">
                    {docs === null
                      ? "Loading documents"
                      : `Searching ${ready.length} ${ready.length === 1 ? "document" : "documents"}`}
                  </p>
                  <Link href="/knowledge" className="text-[13.5px] font-medium text-accent hover:underline">
                    Manage
                  </Link>
                </div>
                {ready.length > 0 ? (
                  <ul className="mt-3 flex flex-wrap gap-1.5">
                    {ready.map((d) => (
                      <li
                        key={d.id}
                        className="inline-flex items-center gap-1.5 rounded-md border border-rule bg-surface px-2 py-1 text-[12.5px]"
                      >
                        <Icon name="file" className="size-3.5 text-faint" />
                        {d.filename}
                      </li>
                    ))}
                  </ul>
                ) : (
                  docs !== null && (
                    <p className="mt-2 text-[13.5px] text-muted">
                      Nothing to search yet. Add files in the knowledge base first.
                    </p>
                  )
                )}
              </div>
            </div>
          )}
          {messages.map((message, index) => (
            <MessageView
              key={message.id}
              message={message}
              selected={panelMessage?.id === message.id}
              activeSource={panelMessage?.id === message.id ? activeSource : null}
              onCite={(n) => cite(message.id, n)}
              onRetry={
                index === lastIndex && !streaming && (message.status === "error" || message.status === "stopped")
                  ? () => retry(index)
                  : undefined
              }
            />
          ))}
        </div>

        <Composer
          value={input}
          onChange={setInput}
          onSend={() => void send(input)}
          onStop={() => abortRef.current?.abort()}
          streaming={streaming}
          note={questionsLeft(usage)}
        />
      </section>

      <SourcesPanel
        messageId={panelMessage?.id ?? null}
        citations={panelMessage?.citations ?? []}
        activeIndex={activeSource}
        onSelect={(n) => panelMessage && setFocus({ messageId: panelMessage.id, index: n })}
      />
    </div>
  );
}
