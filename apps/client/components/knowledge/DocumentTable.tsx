"use client";

import { Fragment, useRef, useState } from "react";
import { Icon } from "@/components/Icon";
import { StatusBadge } from "@/components/StatusBadge";
import { VersionPanel } from "@/components/knowledge/VersionPanel";
import type { DocumentSummary } from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { button } from "@/lib/ui";
import { ACCEPTED_EXTENSIONS, type Notify, uploadFiles } from "@/lib/upload";

interface Props {
  docs: DocumentSummary[];
  workspaceId: string;
  onChanged: () => void | Promise<void>;
  notify: Notify;
}

// Muted per-type colours, so a long list can be scanned by kind.
const TYPE_STYLE: Record<string, string> = {
  pdf: "bg-red-50 text-red-700 dark:bg-red-950/60 dark:text-red-300",
  docx: "bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300",
  csv: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300",
  md: "bg-violet-50 text-violet-700 dark:bg-violet-950/60 dark:text-violet-300",
  txt: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300",
};

function FileType({ filename }: { filename: string }) {
  const ext = filename.includes(".") ? filename.split(".").pop()!.toLowerCase() : "";
  return (
    <span
      className={`hidden h-6 w-11 shrink-0 sm:inline-flex items-center justify-center rounded text-[10.5px] font-semibold tracking-wide uppercase ${
        TYPE_STYLE[ext] ?? TYPE_STYLE.txt
      }`}
    >
      {ext || "file"}
    </span>
  );
}

const TH = "px-4 py-2.5 text-[12px] font-medium tracking-wide text-faint uppercase";

export function DocumentTable({ docs, workspaceId, onChanged, notify }: Props) {
  const [openId, setOpenId] = useState<string | null>(null);

  return (
    <div className="overflow-x-auto rounded-xl border border-rule">
      <table className="w-full text-left sm:min-w-[44rem]">
        <caption className="sr-only">Documents in this workspace</caption>
        <thead className="border-b border-rule bg-sunken">
          <tr>
            <th scope="col" className={TH}>Document</th>
            <th scope="col" className={`${TH} whitespace-nowrap`}>Status</th>
            <th scope="col" className={`${TH} hidden sm:table-cell`}>Version</th>
            <th scope="col" className={`${TH} hidden sm:table-cell`}>Updated</th>
            <th scope="col" className={`${TH} text-right`}>
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">
          {docs.map((doc) => (
            <DocumentRow
              key={doc.id}
              doc={doc}
              open={openId === doc.id}
              onToggle={() => setOpenId(openId === doc.id ? null : doc.id)}
              workspaceId={workspaceId}
              onChanged={onChanged}
              notify={notify}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface RowProps {
  doc: DocumentSummary;
  open: boolean;
  onToggle: () => void;
  workspaceId: string;
  onChanged: () => void | Promise<void>;
  notify: Notify;
}

function DocumentRow({ doc, open, onToggle, workspaceId, onChanged, notify }: RowProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);

  async function addVersion(file: File | undefined) {
    if (!file) return;
    setUploading(true);
    try {
      await uploadFiles(workspaceId, [file], notify, doc.id);
    } finally {
      setUploading(false);
      await onChanged();
    }
  }

  const detailId = `versions-${doc.id}`;

  return (
    <Fragment>
      <tr className={`group ${open ? "bg-sunken" : "hover:bg-sunken/70"}`}>
        <th scope="row" className="w-full max-w-0 px-4 py-3 font-normal">
          <button
            onClick={onToggle}
            aria-expanded={open}
            aria-controls={detailId}
            className="flex w-full max-w-[36rem] min-w-0 items-center gap-3 text-left"
          >
            <FileType filename={doc.filename} />
            <span className="truncate font-medium" title={doc.source_url ?? doc.filename}>
              {doc.filename}
            </span>
            {doc.source_id && (
              <Icon name="link" className="size-3.5 text-faint" />
            )}
          </button>
        </th>
        <td className="px-4 py-3">
          <StatusBadge status={doc.status} />
        </td>
        <td className="hidden px-4 py-3 text-muted tabular-nums sm:table-cell">v{doc.current_version}</td>
        <td className="hidden px-4 py-3 whitespace-nowrap text-muted sm:table-cell">{relativeTime(doc.updated_at)}</td>
        <td className="px-4 py-3">
          <div className="flex justify-end gap-1.5">
            {doc.source_url ? (
              // Synced documents change at their source; an upload here would be replaced by the next sync.
              <a
                href={doc.source_url}
                target="_blank"
                rel="noreferrer noopener"
                className={button.small}
                aria-label={`Open the original of ${doc.filename}`}
              >
                <Icon name="external" className="size-3.5" />
                <span className="hidden sm:inline">Original</span>
              </a>
            ) : doc.source_id ? null : (
              <button
                onClick={() => inputRef.current?.click()}
                disabled={uploading}
                className={button.small}
                aria-label={`Upload a new version of ${doc.filename}`}
              >
                <Icon name="upload" className="size-3.5" />
                <span className="hidden sm:inline">{uploading ? "Uploading" : "New version"}</span>
              </button>
            )}
            <button
              onClick={onToggle}
              aria-expanded={open}
              aria-controls={detailId}
              className={`${button.small} ${open ? "bg-sunken" : ""}`}
            >
              <Icon name="history" className="size-3.5" />
              <span className="hidden sm:inline">History</span>
              <span className="sr-only sm:hidden">Version history</span>
            </button>
          </div>
          <input
            ref={inputRef}
            type="file"
            accept={ACCEPTED_EXTENSIONS.join(",")}
            className="sr-only"
            tabIndex={-1}
            aria-label={`New version of ${doc.filename}`}
            onChange={(e) => {
              void addVersion(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </td>
      </tr>
      {open && (
        <tr id={detailId} className="bg-sunken">
          <td colSpan={5} className="px-3 pt-1 pb-4 sm:px-4">
            <div className="rounded-lg border border-rule bg-surface px-4 py-3 sm:ml-14">
              <VersionPanel
                documentId={doc.id}
                refreshToken={`${doc.updated_at}:${doc.status}`}
                onChanged={onChanged}
                notify={notify}
              />
            </div>
          </td>
        </tr>
      )}
    </Fragment>
  );
}
