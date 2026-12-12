"use client";

import { useCallback, useEffect, useState } from "react";
import { DocumentSummary, errorMessage, listDocuments } from "./api";

const POLL_MS = 2500;

/** Loads the document list and keeps refreshing it while anything is still being processed. */
export function useDocuments(workspaceId: string) {
  const [docs, setDocs] = useState<DocumentSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setDocs(await listDocuments(workspaceId));
      setError(null);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [workspaceId]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount: state is set after the request resolves, not synchronously
    void refresh();
  }, [refresh]);

  const active = docs?.some((d) => d.status === "pending" || d.status === "processing") ?? false;
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => void refresh(), POLL_MS);
    return () => clearInterval(timer);
  }, [active, refresh]);

  return { docs, error, refresh };
}