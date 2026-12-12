"use client";

import { useState } from "react";
import { Icon } from "@/components/Icon";
import { AddSourceDialog } from "@/components/knowledge/AddSourceDialog";
import { DocumentTable } from "@/components/knowledge/DocumentTable";
import { SourceList } from "@/components/knowledge/SourceList";
import { DropArea, FILE_HINT, UploadButton, useUploader } from "@/components/knowledge/UploadZone";
import { Notices, useNotices } from "@/components/Notices";
import { button } from "@/lib/ui";
import { useDocuments } from "@/lib/useDocuments";
import { useSources } from "@/lib/useSources";
import { useRequiredWorkspace } from "@/lib/workspace";

export default function KnowledgePage() {
  const workspaceId = useRequiredWorkspace();
  const { docs, error, refresh } = useDocuments(workspaceId);
  const { notices, notify, dismiss } = useNotices();
  const { upload, uploading } = useUploader(workspaceId, refresh, notify);
  const [query, setQuery] = useState("");
  const [connecting, setConnecting] = useState(false);
  const { sources, refresh: refreshSources } = useSources(workspaceId, refresh);

  const counts = {
    ready: docs?.filter((d) => d.status === "ready").length ?? 0,
    working: docs?.filter((d) => d.status === "pending" || d.status === "processing").length ?? 0,
    failed: docs?.filter((d) => d.status === "failed").length ?? 0,
  };
  const needle = query.trim().toLowerCase();
  const shown = docs?.filter((d) => d.filename.toLowerCase().includes(needle)) ?? [];

  return (
    <DropArea onFiles={(files) => void upload(files)}>
      <div className="flex h-full flex-col">
        <div className="flex h-14 shrink-0 items-center gap-4 border-b border-rule px-5 md:px-8">
          <h1 className="font-medium">Knowledge base</h1>
          {docs !== null && docs.length > 0 && (
            <p className="hidden text-[13px] text-muted sm:block">
              {docs.length} {docs.length === 1 ? "document" : "documents"}
              <span className="mx-1.5 text-faint">·</span>
              {counts.ready} ready
              {counts.working > 0 && (
                <>
                  <span className="mx-1.5 text-faint">·</span>
                  {counts.working} processing
                </>
              )}
              {counts.failed > 0 && (
                <>
                  <span className="mx-1.5 text-faint">·</span>
                  <span className="text-bad">{counts.failed} failed</span>
                </>
              )}
            </p>
          )}
          <div className="ml-auto flex gap-2">
            <button onClick={() => setConnecting(true)} className={button.secondary}>
              <Icon name="link" />
              <span className="hidden sm:inline">Connect source</span>
              <span className="sr-only sm:hidden">Connect a source</span>
            </button>
            <UploadButton onFiles={(files) => void upload(files)} uploading={uploading} />
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-6 md:px-8">
          {error && (
            <div role="alert" className="mb-4 flex items-center gap-3 rounded-md border border-bad/30 bg-bad/5 px-3 py-2 text-bad">
              <p className="flex-1">{error}</p>
              <button onClick={() => void refresh()} className={button.small}>
                Try again
              </button>
            </div>
          )}

          {sources !== null && sources.length > 0 && (
            <SourceList sources={sources} onChanged={async () => {
                await Promise.all([refreshSources(), refresh()]);
              }} notify={notify} />
          )}

          {docs === null && !error && <p className="text-muted">Loading documents</p>}

          {docs !== null && docs.length === 0 && (
            <div className="grid h-full min-h-72 place-items-center rounded-xl border border-dashed border-rule bg-sunken">
              <div className="max-w-sm text-center">
                <Icon name="upload" className="mx-auto size-7 text-faint" />
                <p className="mt-3 font-medium">Add your first documents</p>
                <p className="mt-1 text-[13.5px] text-muted">
                  Drop files anywhere on this page, or use Upload. {FILE_HINT} You can also connect a web page or
                  site, Google Drive, Notion or Confluence. Once a document is ready, you can ask questions about it.
                </p>
                <button onClick={() => setConnecting(true)} className={`${button.secondary} mt-4`}>
                  <Icon name="link" />
                  Connect a source
                </button>
              </div>
            </div>
          )}

          {docs !== null && docs.length > 0 && (
            <>
              <div className="mb-4 flex flex-wrap items-center gap-3">
                <div className="relative w-full max-w-xs">
                  <Icon name="search" className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-faint" />
                  <label htmlFor="doc-search" className="sr-only">
                    Filter documents
                  </label>
                  <input
                    id="doc-search"
                    type="search"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder="Filter by name"
                    className="h-9 w-full rounded-md border border-rule bg-surface pr-3 pl-8 text-[13.5px] placeholder:text-faint focus:border-accent focus:ring-3 focus:ring-accent/15 focus:outline-none focus-visible:outline-none"
                  />
                </div>
                <p className="text-[13px] text-faint">Drop files anywhere here to upload them.</p>
              </div>
              {shown.length > 0 ? (
                <DocumentTable docs={shown} workspaceId={workspaceId} onChanged={refresh} notify={notify} />
              ) : (
                <p className="text-muted">No documents match “{query.trim()}”.</p>
              )}
            </>
          )}
        </div>
      </div>
      <AddSourceDialog
        open={connecting}
        workspaceId={workspaceId}
        onClose={() => setConnecting(false)}
        onAdded={(source) => {
          setConnecting(false);
          notify(`Connected ${source.name}. Its documents will appear here as they're read.`, "success");
          void refreshSources();
        }}
      />
      <Notices notices={notices} onDismiss={dismiss} />
    </DropArea>
  );
}
