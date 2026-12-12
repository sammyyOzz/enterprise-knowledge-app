"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { Icon, type IconName } from "@/components/Icon";
import { useAuth } from "@/lib/auth";
import { button } from "@/lib/ui";

const LINKS: { href: string; label: string; icon: IconName }[] = [
  { href: "/ask", label: "Ask", icon: "chat" },
  { href: "/knowledge", label: "Knowledge base", icon: "library" },
];
const PUBLIC_PATHS = ["/login", "/signup"];

export function Logo({ className = "size-7" }: { className?: string }) {
  // A page with one passage marked: the product's idea in a glyph.
  return (
    <span className={`grid shrink-0 place-items-center rounded-md bg-accent text-accent-ink ${className}`} aria-hidden>
      <svg viewBox="0 0 24 24" className="size-[62%]" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round">
        <path d="M6 6h12M6 10.5h7M6 15h12M6 19.5h5" />
        <path d="M15.5 10.5h2.5" stroke="var(--mark)" strokeWidth={3} />
      </svg>
    </span>
  );
}

function initials(name: string): string {
  const parts = name.replace(/@.*/, "").split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "?") + (parts[1]?.[0] ?? "")).toUpperCase();
}

export function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { status, me, workspaceId, setWorkspaceId, signOut } = useAuth();
  const isPublic = PUBLIC_PATHS.includes(pathname);

  useEffect(() => {
    if (status === "anonymous" && !isPublic) router.replace("/login");
    if (status === "authenticated" && isPublic) router.replace("/ask");
  }, [status, isPublic, router]);

  if (status === "loading") return null;
  if (isPublic) return status === "anonymous" ? <>{children}</> : null;
  if (status === "anonymous" || !me) return null; // redirecting to /login

  if (!workspaceId) {
    return (
      <div className="flex min-h-dvh items-center px-8 md:px-16">
        <div className="max-w-lg">
          <Logo className="size-9" />
          <h1 className="mt-6 text-2xl font-semibold tracking-tight">No workspace yet</h1>
          <p className="mt-2 text-muted">
            You&apos;re signed in as {me.user.email}, but you don&apos;t belong to a workspace. Ask an administrator
            to add you to one.
          </p>
          <button onClick={() => void signOut()} className={`${button.secondary} mt-6`}>
            <Icon name="logout" /> Sign out
          </button>
        </div>
      </div>
    );
  }

  const displayName = me.user.full_name ?? me.user.email;

  return (
    <div className="flex h-dvh flex-col md:flex-row">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-rule bg-paper px-3 md:h-dvh md:w-60 md:flex-col md:items-stretch md:gap-0 md:border-r md:border-b-0 md:px-3 md:py-4">
        <Link href="/ask" className="flex items-center gap-2.5 rounded-md md:px-2">
          <Logo />
          <span className="hidden min-w-0 sm:block">
            <span className="block truncate text-[15px] font-semibold leading-tight tracking-tight">Knowledge</span>
            <span className="block truncate text-xs text-muted">{me.organization.name}</span>
          </span>
        </Link>

        <div className="hidden md:mt-5 md:block md:px-2">
          <label htmlFor="workspace" className="text-[11px] font-medium tracking-wide text-faint uppercase">
            Workspace
          </label>
          {me.workspaces.length > 1 ? (
            <select
              id="workspace"
              value={workspaceId}
              onChange={(e) => setWorkspaceId(e.target.value)}
              className="mt-1 block h-8 w-full rounded-md border border-rule bg-surface px-2 text-[13.5px]"
            >
              {me.workspaces.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
          ) : (
            <p className="mt-1 truncate text-[13.5px] font-medium">{me.workspaces[0]?.name}</p>
          )}
        </div>

        {me.workspaces.length > 1 && (
          <select
            aria-label="Workspace"
            value={workspaceId}
            onChange={(e) => setWorkspaceId(e.target.value)}
            className="ml-auto h-8 max-w-36 min-w-0 rounded-md border border-rule bg-surface px-2 text-[13px] md:hidden"
          >
            {me.workspaces.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </select>
        )}

        <nav
          aria-label="Main"
          className={`flex gap-1 md:mt-5 md:ml-0 md:flex-col md:gap-0.5 ${me.workspaces.length > 1 ? "" : "ml-auto"}`}
        >
          {LINKS.map((link) => {
            const active = pathname.startsWith(link.href);
            return (
              <Link
                key={link.href}
                href={link.href}
                aria-current={active ? "page" : undefined}
                className={`flex h-9 items-center gap-2.5 rounded-md px-2.5 text-[14px] ${
                  active
                    ? "bg-surface font-medium text-ink shadow-[0_1px_2px_rgb(0_0_0/0.06)] ring-1 ring-rule"
                    : "text-muted hover:bg-surface/60 hover:text-ink"
                }`}
              >
                <Icon name={link.icon} className={`size-4.5 ${active ? "text-accent" : ""}`} />
                <span className="hidden sm:inline">{link.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="flex items-center gap-2 md:mt-auto md:border-t md:border-rule md:px-1 md:pt-3">
          <span
            className="hidden size-8 shrink-0 place-items-center rounded-full bg-accent-soft text-xs font-semibold text-accent md:grid"
            aria-hidden
          >
            {initials(displayName)}
          </span>
          <span className="hidden min-w-0 flex-1 md:block">
            <span className="block truncate text-[13.5px] font-medium">{displayName}</span>
            {me.user.full_name && <span className="block truncate text-xs text-muted">{me.user.email}</span>}
          </span>
          <button onClick={() => void signOut()} className={button.icon} aria-label="Sign out" title="Sign out">
            <Icon name="logout" className="size-4.5" />
          </button>
        </div>
      </header>

      <main className="min-h-0 min-w-0 flex-1 overflow-hidden bg-surface">{children}</main>
    </div>
  );
}
