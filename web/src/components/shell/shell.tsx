"use client";

import {
  AudioLines,
  BookOpen,
  ChevronDown,
  ChevronRight,
  Clock3,
  Files,
  House,
  LayoutGrid,
  LogOut,
  Menu,
  NotebookPen,
  PanelLeft,
  Plus,
  Settings,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Brand, Failure } from "@/components/ui";
import { formatDuration, useUsage } from "@/hooks/sessions";
import { useProfile, useWorkspaces } from "@/hooks/workspaces";
import { CallBanner } from "@/providers/call";
import { useSDK } from "@/providers/services";
import { workspacePath } from "@/sdk/workspaces";

const childrenLinks = [
  { label: "Overview", path: "", icon: LayoutGrid },
  { label: "Sources", path: "/sources", icon: Files },
  { label: "Sessions", path: "/sessions", icon: AudioLines },
  { label: "Notes", path: "/notes", icon: NotebookPen },
];

function Allowance() {
  const usage = useUsage();
  if (!usage.data) return null;
  return (
    <Link
      href="/settings?view=usage"
      className="meta ml-auto hidden items-center gap-2 hover:underline md:flex"
    >
      <Clock3 size={17} />
      {formatDuration(usage.data.remaining_seconds)} left
    </Link>
  );
}

function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const items = useWorkspaces();
  const data = items.data?.pages.flatMap((page) => page.items);
  const [disclosed, setDisclosed] = useState<
    Record<string, { open: boolean; path: string }>
  >({});
  return (
    <nav aria-label="Learner navigation" className="rail-nav">
      <Link
        className="button secondary mb-4"
        onClick={onNavigate}
        href="/workspaces/new"
      >
        <Plus size={18} />
        New workspace
      </Link>
      <Link
        className="nav-item"
        href="/"
        aria-current={pathname === "/" ? "page" : undefined}
        onClick={onNavigate}
      >
        <House size={18} />
        Home
      </Link>
      <p className="eyebrow mt-5 border-t border-rule px-2 pt-5 pb-2">
        Workspaces
      </p>
      {items.isPending && (
        <output className="meta px-2">Loading workspaces…</output>
      )}
      {items.error && !data && (
        <Failure error={items.error} retry={() => void items.refetch()} />
      )}
      {data?.length === 0 && <p className="meta px-2">No workspaces yet</p>}
      {data?.map((workspace) => {
        const id = workspace.workspace_id;
        const path = workspacePath(id);
        const current = pathname === path || pathname.startsWith(`${path}/`);
        const choice = disclosed[id];
        const open =
          choice?.path === pathname
            ? choice.open
            : current || choice?.open === true;
        return (
          <div key={id}>
            <button
              type="button"
              className={`nav-item w-full text-left ${current ? "font-semibold text-board" : ""}`}
              aria-expanded={open}
              onClick={() =>
                setDisclosed({
                  ...disclosed,
                  [id]: { open: !open, path: pathname },
                })
              }
            >
              {open ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
              <BookOpen size={18} />
              <span className="min-w-0 [overflow-wrap:anywhere]">
                {workspace.title}
              </span>
            </button>
            {open && (
              <div className="ml-7 border-l border-rule pl-2">
                {childrenLinks.map(({ label, path: child, icon: Icon }) => (
                  <Link
                    key={child}
                    href={`${path}${child}`}
                    className="nav-item"
                    aria-current={
                      (
                        child
                          ? pathname.startsWith(`${path}${child}`)
                          : pathname === path
                      )
                        ? "page"
                        : undefined
                    }
                    onClick={onNavigate}
                  >
                    <Icon size={17} />
                    {label}
                  </Link>
                ))}
              </div>
            )}
          </div>
        );
      })}
      {items.hasNextPage && (
        <button
          type="button"
          className="nav-item"
          disabled={items.isFetchingNextPage}
          onClick={() => void items.fetchNextPage()}
        >
          {items.isFetchingNextPage ? "Loading…" : "More workspaces"}
        </button>
      )}
    </nav>
  );
}

function AccountFooter({ onNavigate }: { onNavigate?: () => void }) {
  const { auth } = useSDK();
  const profile = useProfile();
  const pathname = usePathname();
  const usage = useUsage();
  const name = profile.data?.display_name;
  const initial = name ? Array.from(name)[0]?.toLocaleUpperCase() : "";
  return (
    <footer className="mt-auto grid gap-3">
      <Link
        className="nav-item"
        href="/settings"
        aria-current={pathname === "/settings" ? "page" : undefined}
        onClick={onNavigate}
      >
        <Settings size={18} /> Settings
      </Link>
      <div className="flex items-center gap-3 border-t border-rule pt-4">
        <div
          aria-hidden="true"
          className="grid size-11 shrink-0 place-items-center rounded-full bg-selected font-bold text-board"
        >
          {initial || <BookOpen size={18} />}
        </div>
        <div className="min-w-0 grow">
          <strong className="block text-board">{name ?? "Your account"}</strong>
          {usage.data && <p className="meta">{usage.data.plan_name} plan</p>}
        </div>
        <button
          type="button"
          className="icon-button"
          aria-label="Sign out"
          title="Sign out"
          onClick={() => void auth.logout()}
        >
          <LogOut size={19} />
        </button>
      </div>
    </footer>
  );
}

function Breadcrumb() {
  const pathname = usePathname();
  const items = useWorkspaces();
  const [, root, id, tab, session, live] = pathname.split("/");
  const workspace = items.data?.pages
    .flatMap((page) => page.items)
    .find((item) => item.workspace_id === id);
  const current =
    root !== "workspaces"
      ? root === "settings"
        ? "Settings"
        : "Home"
      : id === "new"
        ? "New workspace"
        : live === "live"
          ? "Live session"
          : tab === "sessions" && session
            ? session === "new"
              ? "Set up session"
              : "Session review"
            : tab
              ? ({
                  settings: "Edit workspace",
                  sources: session === "new" ? "Add source" : "Sources",
                  sessions: "Sessions",
                  notes: "Notes",
                }[tab] ?? "Workspace")
              : "Overview";
  return (
    <div className="hidden min-w-0 items-center gap-3 text-sm text-secondary sm:flex">
      {workspace && (
        <>
          <Link
            href={workspacePath(workspace.workspace_id)}
            className="truncate hover:underline"
          >
            {workspace.title}
          </Link>
          <ChevronRight size={14} />
        </>
      )}
      <strong className="shrink-0 text-board">{current}</strong>
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const drawer = useRef<HTMLDialogElement>(null);
  const drawerButton = useRef<HTMLButtonElement>(null);
  const pathname = usePathname();
  useEffect(() => {
    if (!pathname) return;
    drawer.current?.close();
  }, [pathname]);
  useEffect(() => {
    if (drawerOpen && !drawer.current?.open) drawer.current?.showModal();
  }, [drawerOpen]);
  useEffect(() => {
    const desktop = matchMedia("(min-width: 1024px)");
    function closeOnDesktop() {
      if (desktop.matches) drawer.current?.close();
    }
    desktop.addEventListener("change", closeOnDesktop);
    return () => desktop.removeEventListener("change", closeOnDesktop);
  }, []);
  return (
    <div className={`shell${collapsed ? " collapsed" : ""}`}>
      <a
        className="sr-only focus:not-sr-only focus:fixed focus:z-50 focus:bg-surface focus:p-4"
        href="#main"
      >
        Skip to content
      </a>
      <aside className="rail" id="desktop-rail">
        <div className="mt-1 mb-4 px-1">
          <Brand />
        </div>
        <Navigation />
        <AccountFooter />
      </aside>
      <dialog
        ref={drawer}
        className="drawer"
        id="navigation-drawer"
        aria-labelledby="drawer-title"
        onClose={() => {
          setDrawerOpen(false);
          drawerButton.current?.focus();
        }}
      >
        {drawerOpen && (
          <div className="flex min-h-full flex-col gap-5">
            <div className="mb-3 flex items-center justify-between gap-2">
              <h2 id="drawer-title" className="sr-only">
                Navigation
              </h2>
              <Brand />
              <button
                type="button"
                aria-label="Close navigation"
                className="icon-button"
                onClick={() => drawer.current?.close()}
              >
                <X size={21} />
              </button>
            </div>
            <Navigation onNavigate={() => drawer.current?.close()} />
            <AccountFooter onNavigate={() => drawer.current?.close()} />
          </div>
        )}
      </dialog>
      <div className="shell-body">
        <header className="topbar">
          <button
            ref={drawerButton}
            type="button"
            className="icon-button lg:hidden"
            aria-label="Open navigation"
            aria-controls="navigation-drawer"
            aria-expanded={drawerOpen}
            onClick={() => {
              setDrawerOpen(true);
            }}
          >
            <Menu size={22} />
          </button>
          <button
            type="button"
            className="icon-button max-lg:hidden"
            aria-label={collapsed ? "Show sidebar" : "Hide sidebar"}
            aria-controls="desktop-rail"
            aria-expanded={!collapsed}
            onClick={() => setCollapsed(!collapsed)}
          >
            <PanelLeft size={20} />
          </button>
          <div className="sm:hidden">
            <Brand />
          </div>
          {collapsed && (
            <div className="max-lg:hidden">
              <Brand />
            </div>
          )}
          <Breadcrumb />
          <Allowance />
        </header>
        <main id="main" className="main-content" tabIndex={-1}>
          <CallBanner />
          {children}
        </main>
      </div>
    </div>
  );
}
