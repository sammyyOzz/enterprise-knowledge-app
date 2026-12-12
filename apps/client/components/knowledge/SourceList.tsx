"use client";

import { useState } from "react";
import { Icon, type IconName } from "@/components/Icon";
import type { Notify } from "@/lib/upload";
import { deleteSource, errorMessage, SourceInfo, SourceKind, syncSource } from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { button } from "@/lib/ui";

const KIND: Record<SourceKind, { label: string; icon: IconName }> = {
  web: { label: "Web", icon: "globe" },
  google_drive: { label: "Google Drive", icon: "file" },
  notion: { label: "Notion", icon: "file" },
  confluence: { label: "Confluence", icon: "file" },
};

interface Props {
  sources: SourceInfo[];
  onChanged: () => void | Promise<void>;
  notify: Notify;
}

/** Connected sources, with what their last sync did and controls to sync again or disconnect. */
export function SourceList({ sources, onChanged, notify }: Props) {
  return (
    <section aria-labelledby="sources-heading" className="mb-6">
      <h2 id="sources-heading" className="mb-2 text-[12px] font-medium tracking-wide text-faint uppercase">
        Connected sources
      </h2>
      <ul className="divide-y divide-rule rounded-xl border border-rule">
        {sources.map((source) => (
          <SourceRow key={source.id} source={source} onChanged={onChanged} notify={notify} />
        ))}
      </ul>
    </section>
  );
}

function summary(source: SourceInfo): string {
  const r = source.last_report;
  if (!r) return "";
  const parts = [
    r.new && `${r.new} new`,
    r.updated && `${r.updated} updated`,
    r.unchanged && `${r.unchanged} unchanged`,
    r.retried && `${r.retried} retried`,
    r.skipped.length && `${r.skipped.length}${r.skipped.length >= 50 ? "+" : ""} skipped`,
    r.missing && `${r.missing} no longer at the source`,
  ].filter(Boolean);
  return parts.join(" · ") + (r.truncated ? " · stopped at the item limit" : "");
}

function SourceRow({ source, onChanged, notify }: { source: SourceInfo } & Omit<Props, "sources">) {
  const [busy, setBusy] = useState(false);
  const [showSkipped, setShowSkipped] = useState(false);
  const kind = KIND[source.kind];
  const working = source.status === "queued" || source.status === "syncing";
  const skipped = source.last_report?.skipped ?? [];

  async function sync() {
    setBusy(true);
    try {
      await syncSource(source.id);
      notify(`Syncing ${source.name}`);
    } catch (e) {
      notify(errorMessage(e), "error");
    } finally {
      setBusy(false);
      await onChanged();
    }
  }

  async function remove() {
    const ok = window.confirm(
      `Disconnect “${source.name}”? Its ${source.document_count} documents stay in the knowledge base, but won't be updated any more.`,
    );
    if (!ok) return;
    setBusy(true);
    try {
      await deleteSource(source.id);
      notify(`Disconnected ${source.name}`, "success");
    } catch (e) {
      notify(errorMessage(e), "error");
    } finally {
      setBusy(false);
      await onChanged();
    }
  }

  const status = (
    <>
      {working ? (
        <span className="inline-flex items-center gap-1.5 text-warn">
          <span aria-hidden className="size-1.5 animate-pulse rounded-full bg-warn" />
          {source.status === "queued" ? "Waiting to sync" : "Syncing"}
          {source.document_count > 0 && <span className="text-muted">· {source.document_count} documents so far</span>}
        </span>
      ) : source.status === "failed" ? (
        <span className="text-bad">Sync failed</span>
      ) : (
        <span>
          {source.document_count} {source.document_count === 1 ? "document" : "documents"}
          {source.last_synced_at && <span className="text-faint"> · synced {relativeTime(source.last_synced_at)}</span>}
        </span>
      )}
      {source.sync_interval_hours && (
        <span className="block text-[12px] text-faint">
          Syncs every{" "}
          {source.sync_interval_hours === 24 ? "day" : source.sync_interval_hours === 168 ? "week" : `${source.sync_interval_hours} hours`}
        </span>
      )}
    </>
  );

  return (
    <li className="px-4 py-3">
      <div className="flex items-start gap-3">
        <span className="grid size-8 shrink-0 place-items-center rounded-md bg-accent-soft text-accent" title={kind.label}>
          <Icon name={kind.icon} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium">
            {source.name}
            <span className="ml-2 font-normal text-faint">{kind.label}</span>
          </p>
          <a
            href={source.url}
            target="_blank"
            rel="noreferrer noopener"
            className="block truncate text-[12.5px] text-muted hover:text-accent hover:underline"
          >
            {source.url}
            {source.crawl && <span className="text-faint"> and linked pages (up to {source.max_pages})</span>}
          </a>
          <div className="mt-1 text-[13px] text-muted sm:hidden">{status}</div>
        </div>
        <div className="hidden pt-1 text-right text-[13px] text-muted sm:block">{status}</div>
        <div className="flex shrink-0 gap-1.5">
          <button onClick={() => void sync()} disabled={busy || working} className={button.small}>
            <Icon name="refresh" className={`size-3.5 ${working ? "animate-spin" : ""}`} />
            <span className="hidden sm:inline">Sync now</span>
            <span className="sr-only sm:hidden">Sync {source.name} now</span>
          </button>
          <button onClick={() => void remove()} disabled={busy} className={button.small} aria-label={`Disconnect ${source.name}`}>
            <Icon name="trash" className="size-3.5" />
          </button>
        </div>
      </div>

      {source.last_error && !working && (
        <p className="mt-2 ml-11 text-[13px] text-bad">{source.last_error}</p>
      )}
      {!working && source.last_report && (
        <div className="mt-1.5 ml-11 text-[12.5px] text-muted">
          <span>Last sync: {summary(source) || "nothing found"}</span>
          {skipped.length > 0 && (
            <button onClick={() => setShowSkipped(!showSkipped)} aria-expanded={showSkipped} className="ml-2 text-accent hover:underline">
              {showSkipped ? "Hide skipped" : "Why skipped?"}
            </button>
          )}
          {showSkipped && (
            <ul className="mt-2 space-y-1 rounded-md bg-sunken p-2.5">
              {skipped.map((item) => (
                <li key={item.id} className="flex gap-2">
                  <span className="min-w-0 shrink truncate font-medium text-ink" title={item.id}>
                    {item.title}
                  </span>
                  <span className="text-muted">{item.reason}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </li>
  );
}
