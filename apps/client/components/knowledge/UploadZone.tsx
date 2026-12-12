"use client";

import { useRef, useState } from "react";
import { Icon } from "@/components/Icon";
import { ACCEPTED_EXTENSIONS, MAX_UPLOAD_BYTES, type Notify, uploadFiles } from "@/lib/upload";
import { button } from "@/lib/ui";

/** Uploads files and tracks whether an upload is running. */
export function useUploader(workspaceId: string, onUploaded: () => void | Promise<void>, notify: Notify) {
  const [uploading, setUploading] = useState(false);

  async function upload(files: File[]) {
    if (files.length === 0 || uploading) return;
    setUploading(true);
    try {
      await uploadFiles(workspaceId, files, notify);
    } finally {
      setUploading(false);
      await onUploaded();
    }
  }

  return { upload, uploading };
}

export function UploadButton({ onFiles, uploading }: { onFiles: (files: File[]) => void; uploading: boolean }) {
  const inputRef = useRef<HTMLInputElement>(null);
  return (
    <>
      <button onClick={() => inputRef.current?.click()} disabled={uploading} className={button.primary}>
        <Icon name="upload" />
        {uploading ? "Uploading" : "Upload"}
      </button>
      <input
        ref={inputRef}
        type="file"
        multiple
        accept={ACCEPTED_EXTENSIONS.join(",")}
        className="sr-only"
        tabIndex={-1}
        aria-label="Choose files to upload"
        onChange={(e) => {
          onFiles(Array.from(e.target.files ?? []));
          e.target.value = ""; // allow picking the same file again
        }}
      />
    </>
  );
}

/** Lets files be dropped anywhere on the wrapped area, with an overlay while dragging. */
export function DropArea({ onFiles, children }: { onFiles: (files: File[]) => void; children: React.ReactNode }) {
  const [dragging, setDragging] = useState(false);
  const depth = useRef(0); // dragenter/leave fire for every child element

  return (
    <div
      className="relative h-full"
      onDragEnter={(e) => {
        if (!e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
        depth.current += 1;
        setDragging(true);
      }}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) e.preventDefault();
      }}
      onDragLeave={() => {
        depth.current = Math.max(0, depth.current - 1);
        if (depth.current === 0) setDragging(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        depth.current = 0;
        setDragging(false);
        onFiles(Array.from(e.dataTransfer.files));
      }}
    >
      {children}
      {dragging && (
        <div className="pointer-events-none absolute inset-3 z-10 grid place-items-center rounded-xl border-2 border-dashed border-accent bg-accent-soft/85">
          <div className="text-center">
            <Icon name="upload" className="mx-auto size-7 text-accent" />
            <p className="mt-2 font-medium">Drop to upload</p>
            <p className="text-[13px] text-muted">{FILE_HINT}</p>
          </div>
        </div>
      )}
    </div>
  );
}

export const FILE_HINT = `PDF, Word, Markdown, text or CSV, up to ${MAX_UPLOAD_BYTES / (1024 * 1024)} MB each.`;
