import { readSse } from "./sse";

// NEXT_PUBLIC_* values are inlined at BUILD time, so for Docker pass it as a build arg.
export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

// ----------------------------------------------------------------------------- types
export type ProcessingStatus = "pending" | "processing" | "ready" | "failed";
export type JobStatus = "queued" | "running" | "succeeded" | "failed";
export type IngestionStage = "parsing" | "chunking" | "embedding" | "indexing" | "done";

export interface DocumentSummary {
  id: string;
  filename: string;
  mime_type: string;
  current_version: number;
  status: ProcessingStatus | null;
  created_at: string;
  updated_at: string;
  source_id: string | null; // set when synced from a connected source
  source_url: string | null;
}

export interface VersionSummary {
  id: string;
  version_number: number;
  status: ProcessingStatus;
  file_size: number;
  content_hash: string;
  error_message: string | null;
  created_at: string;
}

export interface DocumentDetail extends DocumentSummary {
  versions: VersionSummary[];
}

export interface JobInfo {
  id: string;
  attempt: number;
  status: JobStatus;
  stage: IngestionStage | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface VersionStatus {
  version_id: string;
  document_id: string;
  version_number: number;
  status: ProcessingStatus;
  error_message: string | null;
  attempts: number;
  latest_job: JobInfo | null;
  chunks_total: number;
  chunks_embedded: number;
}

export type UploadOutcome = "queued" | "requeued" | "duplicate";

export interface UploadResult {
  outcome: UploadOutcome;
  document_id: string;
  version_id: string;
  version_number: number;
  version_status: ProcessingStatus;
  job_id: string | null;
}

export interface Citation {
  index: number;
  chunk_id: string;
  document_id: string;
  version_id: string;
  version_number: number;
  filename: string;
  page_number: number | null;
  heading_path: string | null;
  snippet: string;
  score: number;
  source_url?: string | null;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  refused: boolean;
  created_at: string;
}

export interface ConversationSummary {
  id: string;
  workspace_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends ConversationSummary {
  messages: ChatMessage[];
}

export type AskEvent =
  | { type: "meta"; conversation_id: string }
  | { type: "token"; text: string }
  | {
      type: "done";
      message_id: string;
      conversation_id: string;
      answer: string;
      citations: Citation[];
      refused: boolean;
    }
  | { type: "error"; message: string };

// ----------------------------------------------------------------------------- plumbing
let onUnauthorized: (() => void) | null = null;

/** The auth provider registers this so any 401 from the API signs the user out of the UI. */
export function setUnauthorizedHandler(handler: (() => void) | null) {
  onUnauthorized = handler;
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong.";
}

function detailToMessage(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      const parts = detail
        .map((item) => (item && typeof item === "object" && "msg" in item ? String((item as { msg: unknown }).msg) : ""))
        .filter(Boolean);
      if (parts.length) return parts.join("; ");
    }
  }
  return fallback;
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(`${API_URL}${path}`, { credentials: "include", ...init });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(
      `Can't reach the server at ${API_URL}. Check that it is running and allows requests from this page.`,
      0,
    );
  }
}

async function failFrom(res: Response, path = ""): Promise<never> {
  if (res.status === 401 && !path.startsWith("/auth/")) onUnauthorized?.();
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    // not JSON: fall through to the generic message
  }
  throw new ApiError(detailToMessage(body, `Request failed (${res.status}).`), res.status);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await send(path, init);
  if (!res.ok) return failFrom(res, path);
  return (await res.json()) as T;
}

// ----------------------------------------------------------------------------- documents
export const listDocuments = (workspaceId: string, limit = 100) =>
  request<DocumentSummary[]>(`/documents?workspace_id=${encodeURIComponent(workspaceId)}&limit=${limit}`);

export const getDocument = (documentId: string) => request<DocumentDetail>(`/documents/${documentId}`);

export const getVersionStatus = (versionId: string) =>
  request<VersionStatus>(`/documents/versions/${versionId}`);

export const retryVersion = (versionId: string) =>
  request<UploadResult>(`/documents/versions/${versionId}/retry`, { method: "POST" });

export function uploadDocument(workspaceId: string, file: File, documentId?: string) {
  const form = new FormData();
  form.append("workspace_id", workspaceId);
  if (documentId) form.append("document_id", documentId);
  form.append("file", file);
  return request<UploadResult>("/documents/upload", { method: "POST", body: form });
}

// ----------------------------------------------------------------------------- connected sources
export type SourceKind = "web" | "google_drive" | "notion" | "confluence";
export type SourceStatus = "queued" | "syncing" | "idle" | "failed";

export interface ConnectorInfo {
  kind: SourceKind;
  label: string;
  description: string;
  available: boolean;
  unavailable_reason: string | null;
  notes: string | null;
}

export interface SyncReport {
  found: number;
  new: number;
  updated: number;
  unchanged: number;
  retried: number;
  missing: number;
  truncated: boolean;
  skipped: { id: string; title: string; reason: string }[];
}

export interface SourceInfo {
  id: string;
  workspace_id: string;
  kind: SourceKind;
  name: string;
  url: string;
  crawl: boolean;
  max_pages: number | null;
  sync_interval_hours: number | null;
  status: SourceStatus;
  last_synced_at: string | null;
  last_error: string | null;
  last_report: SyncReport | null;
  document_count: number;
  created_at: string;
}

export interface SourceInput {
  workspace_id: string;
  kind: SourceKind;
  url: string;
  name?: string;
  crawl?: boolean;
  max_pages?: number;
  sync_interval_hours?: number | null;
}

const jsonBody = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const listConnectors = () => request<ConnectorInfo[]>("/sources/connectors");

export const listSources = (workspaceId: string) =>
  request<SourceInfo[]>(`/sources?workspace_id=${encodeURIComponent(workspaceId)}`);

export const createSource = (input: SourceInput) => request<SourceInfo>("/sources", jsonBody("POST", input));

export const syncSource = (id: string) => request<SourceInfo>(`/sources/${id}/sync`, { method: "POST" });

export const updateSource = (id: string, changes: { name?: string; sync_interval_hours?: number | null }) =>
  request<SourceInfo>(`/sources/${id}`, jsonBody("PATCH", changes));

export async function deleteSource(id: string): Promise<void> {
  const res = await send(`/sources/${id}`, { method: "DELETE" });
  if (!res.ok) await failFrom(res, `/sources/${id}`);
}

// ----------------------------------------------------------------------------- chat
export const listConversations = (workspaceId: string) =>
  request<ConversationSummary[]>(`/conversations?workspace_id=${encodeURIComponent(workspaceId)}`);

export const getConversation = (id: string) => request<ConversationDetail>(`/conversations/${id}`);

export async function* askStream(
  payload: { workspace_id: string; question: string; conversation_id: string | null },
  signal: AbortSignal,
): AsyncGenerator<AskEvent> {
  const res = await send("/conversations/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify(payload),
    signal,
  });
  if (!res.ok) await failFrom(res, "/conversations/ask");
  yield* readSse<AskEvent>(res);
}

// ----------------------------------------------------------------------------- auth
export interface UserInfo {
  id: string;
  email: string;
  full_name: string | null;
  role: "admin" | "member";
}

export interface WorkspaceAccess {
  id: string;
  name: string;
  role: "owner" | "editor" | "viewer";
}

export interface Me {
  user: UserInfo;
  organization: { id: string; name: string };
  workspaces: WorkspaceAccess[];
}

export interface SignupInput {
  email: string;
  password: string;
  full_name?: string;
  organization_name: string;
}

const jsonPost = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const login = (email: string, password: string) =>
  request<Me>("/auth/login", jsonPost({ email, password }));

export const signup = (input: SignupInput) => request<Me>("/auth/signup", jsonPost(input));

export async function logout(): Promise<void> {
  const res = await send("/auth/logout", { method: "POST" });
  if (!res.ok) await failFrom(res, "/auth/logout");
}

export interface ActionUsage {
  used: number;
  limit: number | null; // null: no daily limit for this account
}

/** Today's use of the daily limits. They reset at midnight UTC. */
export interface Usage {
  questions: ActionUsage;
  uploads: ActionUsage;
  source_syncs: ActionUsage;
  resets_at: string;
}

export const getUsage = () => request<Usage>("/auth/usage");

/** The signed-in user, or null if there is no valid session. */
export async function fetchMe(): Promise<Me | null> {
  const res = await send("/auth/me");
  if (res.status === 401) return null;
  if (!res.ok) return failFrom(res, "/auth/me");
  return (await res.json()) as Me;
}