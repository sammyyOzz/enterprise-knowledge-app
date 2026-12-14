"use client";

import { Icon } from "@/components/Icon";

interface Props {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
  streaming: boolean;
  /** Shown after the keyboard hint, e.g. how many questions are left today. */
  note?: string | null;
}

export function Composer({ value, onChange, onSend, onStop, streaming, note }: Props) {
  const canSend = value.trim().length > 0 && !streaming;

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (canSend) onSend();
      }}
      className="shrink-0 px-5 pt-2 pb-4 md:px-8"
    >
      <div className="flex items-end gap-2 rounded-xl border border-rule bg-surface p-1.5 pl-3.5 shadow-[0_1px_3px_rgb(0_0_0/0.05)] focus-within:border-accent focus-within:ring-3 focus-within:ring-accent/10">
        <label htmlFor="question" className="sr-only">
          Your question
        </label>
        <textarea
          id="question"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              if (canSend) onSend();
            }
          }}
          rows={1}
          maxLength={2000}
          placeholder="Ask a question about your documents"
          className="field-sizing-content max-h-48 min-h-9 flex-1 resize-none bg-transparent py-1.5 placeholder:text-faint focus:outline-none focus-visible:outline-none"
        />
        {streaming ? (
          <button
            type="button"
            onClick={onStop}
            aria-label="Stop answering"
            title="Stop"
            className="grid size-9 shrink-0 place-items-center rounded-lg border border-rule text-ink hover:bg-sunken"
          >
            <Icon name="stop" className="size-3.5 fill-current" />
          </button>
        ) : (
          <button
            type="submit"
            disabled={!canSend}
            aria-label="Ask"
            title="Ask (Enter)"
            className="grid size-9 shrink-0 place-items-center rounded-lg bg-accent text-accent-ink hover:bg-accent/90 disabled:bg-rule disabled:text-faint"
          >
            <Icon name="send" className="size-4.5" />
          </button>
        )}
      </div>
      <p className="mt-1.5 px-1 text-[12px] text-faint">
        Enter to send, Shift+Enter for a new line
        {note && <span aria-live="polite"> · {note}</span>}
      </p>
    </form>
  );
}
