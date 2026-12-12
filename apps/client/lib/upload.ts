import { errorMessage, uploadDocument } from "./api";

export const ACCEPTED_EXTENSIONS = [".pdf", ".docx", ".txt", ".md", ".csv"];
export const MAX_UPLOAD_BYTES = 25 * 1024 * 1024; // keep in sync with the API

export type Notify = (text: string, tone?: "info" | "success" | "error") => void;

function extensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot === -1 ? "" : name.slice(dot).toLowerCase();
}

/**
 * Uploads files one at a time and reports each outcome. Pass `documentId` to add the file as a
 * new version of that document (even if its filename differs). Returns how many were accepted.
 */
export async function uploadFiles(
  workspaceId: string,
  files: File[],
  notify: Notify,
  documentId?: string,
): Promise<number> {
  let accepted = 0;
  for (const file of files) {
    if (!ACCEPTED_EXTENSIONS.includes(extensionOf(file.name))) {
      notify(`${file.name}: unsupported type. Use ${ACCEPTED_EXTENSIONS.join(", ")}.`, "error");
      continue;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      notify(`${file.name}: larger than ${MAX_UPLOAD_BYTES / (1024 * 1024)} MB.`, "error");
      continue;
    }
    try {
      const result = await uploadDocument(workspaceId, file, documentId);
      if (result.outcome === "duplicate") {
        notify(`${file.name}: identical content is already in the knowledge base.`, "info");
        continue;
      }
      accepted += 1;
      if (result.outcome === "requeued") notify(`${file.name}: processing restarted.`, "success");
      else if (result.version_number > 1) notify(`${file.name}: added as version ${result.version_number}.`, "success");
      else notify(`${file.name}: uploaded, now processing.`, "success");
    } catch (error) {
      notify(`${file.name}: ${errorMessage(error)}`, "error");
    }
  }
  return accepted;
}