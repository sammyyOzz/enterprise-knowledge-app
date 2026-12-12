"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { Icon } from "@/components/Icon";
import { ConnectorInfo, createSource, errorMessage, listConnectors, SourceInfo, SourceKind } from "@/lib/api";
import { button, field } from "@/lib/ui";

const PLACEHOLDER: Record<SourceKind, string> = {
  web: "https://intranet.example.com/handbook/",
  google_drive: "https://drive.google.com/drive/folders/...",
  notion: "https://www.notion.so/your-team/Page-title-...",
  confluence: "https://your-team.atlassian.net/wiki/spaces/HR",
};

const SCHEDULES = [
  { label: "Only when I sync", hours: null },
  { label: "Every day", hours: 24 },
  { label: "Every week", hours: 168 },
] as const;

interface Props {
  open: boolean;
  workspaceId: string;
  onClose: () => void;
  onAdded: (source: SourceInfo) => void;
}

export function AddSourceDialog({ open, workspaceId, onClose, onAdded }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [connectors, setConnectors] = useState<ConnectorInfo[] | null>(null);
  const [kind, setKind] = useState<SourceKind>("web");
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");
  const [crawl, setCrawl] = useState(false);
  const [maxPages, setMaxPages] = useState(25);
  const [schedule, setSchedule] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  useEffect(() => {
    if (!open || connectors) return;
    listConnectors().then(setConnectors, (e) => setError(errorMessage(e)));
  }, [open, connectors]);

  const selected = connectors?.find((c) => c.kind === kind);

  function reset() {
    setUrl("");
    setName("");
    setCrawl(false);
    setMaxPages(25);
    setSchedule(null);
    setError(null);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const source = await createSource({
        workspace_id: workspaceId,
        kind,
        url: url.trim(),
        name: name.trim() || undefined,
        crawl: kind === "web" ? crawl : undefined,
        max_pages: kind === "web" && crawl ? maxPages : undefined,
        sync_interval_hours: schedule,
      });
      reset();
      onAdded(source);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      aria-labelledby="add-source-title"
      className="m-auto w-[min(40rem,calc(100vw-2rem))] rounded-xl border border-rule bg-surface p-0 text-ink shadow-xl backdrop:bg-ink/30"
    >
      <form onSubmit={submit}>
        <div className="flex items-center border-b border-rule px-5 py-3.5">
          <h2 id="add-source-title" className="font-medium">
            Connect a source
          </h2>
          <button type="button" onClick={onClose} className={`${button.icon} ml-auto`} aria-label="Close">
            <Icon name="close" />
          </button>
        </div>

        <div className="space-y-5 px-5 py-5">
          <fieldset>
            <legend className="mb-2 text-[13px] font-medium text-muted">Where from</legend>
            {connectors === null && !error && <p className="text-muted">Loading</p>}
            <div className="grid gap-2 sm:grid-cols-2">
              {connectors?.map((c) => (
                <label
                  key={c.kind}
                  className={`flex cursor-pointer gap-3 rounded-lg border p-3 ${
                    kind === c.kind ? "border-accent bg-accent-soft ring-3 ring-accent/10" : "border-rule hover:bg-sunken"
                  } ${c.available ? "" : "cursor-not-allowed opacity-60"}`}
                >
                  <input
                    type="radio"
                    name="kind"
                    value={c.kind}
                    checked={kind === c.kind}
                    disabled={!c.available}
                    onChange={() => setKind(c.kind)}
                    className="mt-1 accent-accent"
                  />
                  <span className="min-w-0">
                    <span className="block font-medium">{c.label}</span>
                    <span className="block text-[12.5px] leading-snug text-muted">
                      {c.available ? c.description : c.unavailable_reason}
                    </span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>

          <div>
            <label htmlFor="source-url" className="mb-1.5 block text-[13px] font-medium text-muted">
              Link
            </label>
            <input
              id="source-url"
              required
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder={PLACEHOLDER[kind]}
              className={field}
              autoComplete="off"
              spellCheck={false}
            />
            {selected?.notes && <p className="mt-1.5 text-[12.5px] text-muted">{selected.notes}</p>}
          </div>

          {kind === "web" && (
            <div className="rounded-lg border border-rule p-3">
              <label className="flex items-start gap-2.5">
                <input
                  type="checkbox"
                  checked={crawl}
                  onChange={(e) => setCrawl(e.target.checked)}
                  className="mt-1 accent-accent"
                />
                <span>
                  <span className="block font-medium">Include the pages it links to</span>
                  <span className="block text-[12.5px] text-muted">
                    Follows links that stay under the same address (for example everything under /handbook/), and
                    respects the site&apos;s robots.txt.
                  </span>
                </span>
              </label>
              {crawl && (
                <label className="mt-3 ml-6 flex items-center gap-2 text-[13px] text-muted">
                  Up to
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={maxPages}
                    onChange={(e) => setMaxPages(Number(e.target.value))}
                    className="h-8 w-20 rounded-md border border-rule bg-surface px-2 text-ink tabular-nums focus:border-accent focus:ring-3 focus:ring-accent/15 focus:outline-none"
                  />
                  pages
                </label>
              )}
            </div>
          )}

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="source-name" className="mb-1.5 block text-[13px] font-medium text-muted">
                Name <span className="font-normal text-faint">(optional)</span>
              </label>
              <input id="source-name" value={name} onChange={(e) => setName(e.target.value)} className={field} />
            </div>
            <div>
              <label htmlFor="source-schedule" className="mb-1.5 block text-[13px] font-medium text-muted">
                Keep up to date
              </label>
              <select
                id="source-schedule"
                value={schedule ?? ""}
                onChange={(e) => setSchedule(e.target.value ? Number(e.target.value) : null)}
                className={field}
              >
                {SCHEDULES.map((s) => (
                  <option key={s.label} value={s.hours ?? ""}>
                    {s.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {error && (
            <p role="alert" className="rounded-md border border-bad/30 bg-bad/5 px-3 py-2 text-[13.5px] text-bad">
              {error}
            </p>
          )}
        </div>

        <div className="flex justify-end gap-2 border-t border-rule bg-sunken px-5 py-3">
          <button type="button" onClick={onClose} className={button.secondary}>
            Cancel
          </button>
          <button type="submit" disabled={saving || !selected?.available} className={button.primary}>
            {saving ? "Checking the link" : "Connect and sync"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
