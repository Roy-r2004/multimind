import { Link, useNavigate, useRouterState } from "@tanstack/react-router";
import { useEffect, useState, type ReactNode, useMemo } from "react";
import {
  BookOpen,
  Brain,
  ChevronDown,
  ClipboardList,
  FolderKanban,
  LayoutGrid,
  Library,
  LogOut,
  Bookmark,
  FileText,
  Map as MapIcon,
  MapPinned,
  Menu,
  MessageSquare,
  MessageSquareText,
  NotebookTabs,
  Settings,
  X,
} from "lucide-react";
import { BrandLogo } from "@/components/BrandLogo";
import { CinematicBackdrop } from "@/components/cinematic/PageChrome";
import { ScrapingDreamSky } from "@/components/scraping/ScrapingDreamSky";
import { ChatSidebarContent } from "@/components/sidebar/ChatSidebarContent";
import { ScrapingSidebarContent } from "@/components/sidebar/ScrapingSidebarContent";
import { useAuth } from "@/lib/auth";
import { useProtocolAccess } from "@/lib/protocols/queries";
import {
  groupContainsPath,
  isSidebarNavGroup,
  type SidebarNavEntry,
  type SidebarNavLeaf,
} from "@/lib/sidebarNav";
import { cn } from "@/lib/utils";

const NAV: SidebarNavEntry[] = [
  { to: "/model-sets", label: "Model Sets", icon: LayoutGrid },
  { to: "/projects", label: "Projects", icon: FolderKanban },
  {
    label: "Learning Hub",
    icon: Brain,
    children: [
      { to: "/brain", label: "Brain", icon: Brain },
      { to: "/playbooks", label: "My Playbooks", icon: NotebookTabs },
      { to: "/lessons", label: "Lessons", icon: BookOpen },
    ],
  },
  {
    label: "Saved Items",
    icon: Bookmark,
    children: [
      { to: "/saved-documents", label: "Saved Documents", icon: FileText },
      { to: "/saved-prompts", label: "Saved Prompts", icon: MessageSquareText },
      { to: "/saved-verdicts", label: "Saved Verdicts", icon: Bookmark },
    ],
  },
  { to: "/library", label: "Library", icon: Library },
];

// Shown only to people the backend allows (GET /protocol-builder/access).
const PROTOCOL_BUILDER_NAV: SidebarNavLeaf = {
  to: "/protocol-builder",
  label: "Protocol Builder",
  icon: ClipboardList,
};

const ALL_WORKSPACES = [
  { to: "/chat", label: "Chat Council", icon: MessageSquare },
  { to: "/maps", label: "Maps Census", icon: MapIcon },
  { to: "/maps/gosom", label: "Maps Census (Gosom)", icon: MapPinned },
];

// Orgs that don't get the Maps Census workspace. Every org shares one route
// tree and the same feature set otherwise; data is isolated by org_id.
const ORGS_WITHOUT_MAPS = new Set(["datacenter"]);

export function AppShell({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const path = useRouterState({ select: (s) => s.location.pathname });
  const navigate = useNavigate();
  const { session, signOut } = useAuth();
  const initials = session?.user.full_name?.slice(0, 1).toUpperCase() ?? "?";

  const orgSlug = session?.organization.slug ?? "";
  const showMaps = !ORGS_WITHOUT_MAPS.has(orgSlug);
  const WORKSPACES = useMemo(
    () => (showMaps ? ALL_WORKSPACES : ALL_WORKSPACES.filter((w) => !w.to.startsWith("/maps"))),
    [showMaps],
  );

  const protocolAccess = useProtocolAccess();
  const showProtocolBuilder = protocolAccess.data?.allowed === true;
  const navEntries = useMemo(() => {
    if (!showProtocolBuilder) return NAV;
    // Right after Projects: it is a workspace tool, not a saved-items list.
    const projectsIndex = NAV.findIndex(
      (entry) => !isSidebarNavGroup(entry) && entry.to === "/projects",
    );
    return [
      ...NAV.slice(0, projectsIndex + 1),
      PROTOCOL_BUILDER_NAV,
      ...NAV.slice(projectsIndex + 1),
    ];
  }, [showProtocolBuilder]);

  const isScraping = path.startsWith("/scraping");
  const isMaps = path.startsWith("/maps");
  const isGosomMaps = path === "/maps/gosom";

  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(() => {
    const initial = new Set<string>();
    for (const entry of NAV) {
      if (isSidebarNavGroup(entry) && groupContainsPath(entry, path)) {
        initial.add(entry.label);
      }
    }
    return initial;
  });

  useEffect(() => {
    for (const entry of NAV) {
      if (isSidebarNavGroup(entry) && groupContainsPath(entry, path)) {
        setExpandedGroups((prev) =>
          prev.has(entry.label) ? prev : new Set(prev).add(entry.label),
        );
      }
    }
  }, [path]);

  function toggleGroup(label: string) {
    setExpandedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(label)) {
        next.delete(label);
      } else {
        next.add(label);
      }
      return next;
    });
  }

  function closeSidebar() {
    setOpen(false);
  }

  return (
    <div className="relative flex min-h-screen w-full text-foreground">
      {isScraping ? (
        <ScrapingDreamSky intensity="calm" className="fixed inset-0 -z-10" />
      ) : (
        <CinematicBackdrop />
      )}

      <header className="fixed top-0 right-0 left-0 z-30 flex h-14 items-center justify-between border-b border-border bg-sidebar/95 px-4 shadow-sm backdrop-blur-md md:hidden">
        <button onClick={() => setOpen(true)} className="p-2 -ml-2">
          <Menu className="size-5" />
        </button>
        <Link
          to={isScraping ? "/scraping" : "/chat"}
          className="flex items-center gap-2 font-display text-lg font-semibold"
        >
          <BrandLogo className="size-6" /> MultiAI
        </Link>
        <div className="w-8" />
      </header>

      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex h-full min-h-0 w-72 flex-col border-r border-border bg-sidebar/95 shadow-sm backdrop-blur-md transition-transform md:sticky md:top-0 md:h-screen md:translate-x-0",
          open ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className="flex h-14 shrink-0 items-center justify-between border-b border-border px-4">
          <Link
            to={isScraping ? "/scraping" : "/chat"}
            onClick={closeSidebar}
            className="flex items-center gap-2 font-display font-semibold"
          >
            <BrandLogo className="size-7" />
            MultiAI
          </Link>
          <button onClick={closeSidebar} className="p-2 md:hidden">
            <X className="size-4" />
          </button>
        </div>

        <nav className="shrink-0 space-y-1 px-3 py-3">
          {WORKSPACES.map((n) => {
            const active =
              n.to === "/scraping"
                ? isScraping
                : n.to === "/maps/gosom"
                  ? isGosomMaps
                  : n.to === "/maps"
                    ? isMaps && !isGosomMaps
                    : !isScraping && !isMaps;
            return (
              <Link
                key={n.to}
                to={n.to}
                onClick={closeSidebar}
                className={cn(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition",
                  active
                    ? "bg-accent font-medium text-foreground"
                    : "text-sidebar-foreground/80 hover:bg-accent",
                )}
              >
                <n.icon className="size-4" /> {n.label}
              </Link>
            );
          })}
        </nav>

        <nav className="shrink-0 space-y-0.5 px-3 pb-1">
          {navEntries.map((n) => {
            if (isSidebarNavGroup(n)) {
              const expanded = expandedGroups.has(n.label);
              const active = groupContainsPath(n, path);
              return (
                <div key={n.label}>
                  <button
                    type="button"
                    onClick={() => toggleGroup(n.label)}
                    aria-expanded={expanded}
                    className={cn(
                      "flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm transition",
                      active
                        ? "bg-accent font-medium text-foreground"
                        : "text-sidebar-foreground/80 hover:bg-accent",
                    )}
                  >
                    <n.icon className="size-4" />
                    <span className="flex-1 text-left">{n.label}</span>
                    <ChevronDown
                      className={cn(
                        "size-4 transition-transform duration-200",
                        expanded && "rotate-180",
                      )}
                    />
                  </button>
                  <div
                    className={cn(
                      "overflow-hidden transition-all duration-200",
                      expanded ? "max-h-96 opacity-100" : "max-h-0 opacity-0",
                    )}
                  >
                    <div className="space-y-0.5 pt-0.5 pl-4">
                      {n.children.map((child) => (
                        <Link
                          key={child.to}
                          to={child.to}
                          onClick={closeSidebar}
                          className={cn(
                            "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition",
                            path.startsWith(child.to)
                              ? "bg-accent font-medium text-foreground"
                              : "text-sidebar-foreground/80 hover:bg-accent",
                          )}
                        >
                          <child.icon className="size-4" /> {child.label}
                        </Link>
                      ))}
                    </div>
                  </div>
                </div>
              );
            }
            return (
              <Link
                key={n.to}
                to={n.to}
                onClick={closeSidebar}
                className={cn(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition",
                  path.startsWith(n.to)
                    ? "bg-accent font-medium text-foreground"
                    : "text-sidebar-foreground/80 hover:bg-accent",
                )}
              >
                <n.icon className="size-4" /> {n.label}
              </Link>
            );
          })}
        </nav>

        {isScraping ? (
          <ScrapingSidebarContent onNavigate={closeSidebar} />
        ) : isMaps ? null : (
          <ChatSidebarContent onNavigate={closeSidebar} />
        )}

        <div className="shrink-0 border-t border-border px-3 py-2">
          <Link
            to="/settings"
            onClick={closeSidebar}
            className="flex items-center gap-3 rounded-lg px-3 py-1.5 text-sm hover:bg-accent"
          >
            <Settings className="size-4" /> Settings
          </Link>
          <div className="mt-1 flex items-center gap-2.5 rounded-lg px-2 py-1.5">
            <div className="grid size-8 place-items-center rounded-full bg-primary/15 text-sm font-semibold text-primary">
              {initials}
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-medium">
                {session?.user.full_name ?? "Guest"}
              </div>
              <div className="truncate text-xs text-muted-foreground">{session?.user.email}</div>
            </div>
            <button
              onClick={() => {
                signOut();
                void navigate({ to: "/login" });
              }}
              className="rounded-lg p-2 text-muted-foreground hover:bg-accent hover:text-foreground"
              title="Sign out"
            >
              <LogOut className="size-4" />
            </button>
          </div>
        </div>
      </aside>

      {open && (
        <div onClick={closeSidebar} className="fixed inset-0 z-30 bg-foreground/25 md:hidden" />
      )}

      <main className="relative min-w-0 flex-1 pt-14 md:pt-0">{children}</main>
    </div>
  );
}
