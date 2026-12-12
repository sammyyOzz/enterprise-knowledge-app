"use client";

import { useAuth } from "@/lib/auth";

/** The workspace the signed-in user is currently working in. */
export function useWorkspace() {
  const { workspaceId, me } = useAuth();
  const workspace = me?.workspaces.find((w) => w.id === workspaceId) ?? null;
  return { workspaceId, workspace };
}

/** For pages rendered inside the Shell, which only renders them once a workspace is available. */
export function useRequiredWorkspace(): string {
  const { workspaceId } = useWorkspace();
  if (!workspaceId) throw new Error("No workspace available");
  return workspaceId;
}