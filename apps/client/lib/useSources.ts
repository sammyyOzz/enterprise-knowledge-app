"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage, listSources, SourceInfo } from "./api";

const POLL_MS = 3000;

/**
 * Loads the workspace's connected sources and polls while any sync is queued or running.
 * `onSynced` runs when a sync finishes, so the document list can pick up what it brought in.
 */
export function useSources(workspaceId: string, onSynced?: () => void) {
  const [sources, setSources] = useState<SourceInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const busyBefore = useRef(false);

  const refresh = useCallback(async () => {
    try {
      setSources(await listSources(workspaceId));
      setError(null);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [workspaceId]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount: state is set after the request resolves, not synchronously
    void refresh();
  }, [refresh]);

  const busy = sources?.some((s) => s.status === "queued" || s.status === "syncing") ?? false;
  useEffect(() => {
    if (busyBefore.current && !busy) onSynced?.();
    busyBefore.current = busy;
    if (!busy) return;
    const timer = setInterval(() => {
      void refresh();
      onSynced?.(); // documents appear while a sync is still running
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [busy, refresh, onSynced]);

  return { sources, error, refresh };
}
