import { BellIcon, LogOutIcon, MenuIcon, MonitorIcon, MoonIcon, SunIcon } from "lucide-react";
import { type ComponentType, type RefObject, useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigationType } from "react-router";

import { useInboxCounts } from "@/api/mail";
import { useNotifications } from "@/api/notifications";
import { useLogout } from "@/auth/session";
import { useUser } from "@/auth/user";
import { Tag } from "@/components/common/Tag";
import { type NavCounter, navigationFor } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { type Theme, useTheme } from "@/lib/theme";
import { cn } from "@/lib/utils";

/** The mark from the app icon, drawn in the brand colour. */
function BrandMark() {
  return (
    <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-xs">
      <svg viewBox="0 0 64 64" className="size-5" aria-hidden="true">
        <path
          d="M18 26h28a3 3 0 0 1 3 3v15a3 3 0 0 1-3 3H18a3 3 0 0 1-3-3V29a3 3 0 0 1 3-3z"
          fill="none"
          stroke="currentColor"
          strokeWidth="4"
        />
        <path
          d="M25 26v-4a3 3 0 0 1 3-3h8a3 3 0 0 1 3 3v4M15 35h34"
          fill="none"
          stroke="currentColor"
          strokeWidth="4"
          strokeLinecap="round"
        />
      </svg>
    </span>
  );
}

function Brand({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <Link
      to="/"
      onClick={onNavigate}
      className="flex items-center gap-2.5 rounded-lg font-heading text-base font-semibold focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      <BrandMark />
      job-seeker
    </Link>
  );
}

function Bell({ onNavigate }: { onNavigate?: () => void }) {
  const notifications = useNotifications();
  const unread = notifications.data?.unread ?? 0;
  return (
    <NavLink
      to="/notifications"
      onClick={onNavigate}
      aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}
      className={({ isActive }) =>
        cn(
          "relative inline-flex size-9 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none",
          isActive && "bg-sidebar-accent text-sidebar-accent-foreground",
        )
      }
    >
      <BellIcon className="size-4" />
      {unread > 0 && (
        <span className="absolute top-0.5 right-0.5 min-w-4 rounded-full bg-destructive px-1 text-center text-[10px] leading-4 font-semibold text-background ring-2 ring-sidebar tabular-nums">
          {unread > 99 ? "99+" : unread}
        </span>
      )}
    </NavLink>
  );
}

/** Emails whose proposal waits for the person's approval or dismissal. */
function InboxCounter() {
  const pending = useInboxCounts().data?.pending ?? 0;
  if (pending === 0) return null;
  return (
    <>
      <span
        aria-hidden="true"
        className="ml-auto min-w-5 rounded-full bg-primary/10 px-1.5 text-center text-xs leading-5 font-semibold text-primary tabular-nums dark:bg-primary/15"
      >
        {pending > 99 ? "99+" : pending}
      </span>
      <span className="sr-only">, {pending} to review</span>
    </>
  );
}

const COUNTERS: Record<NavCounter, ComponentType> = {
  inbox: InboxCounter,
};

function NavCount({ counter }: { counter: NavCounter }) {
  const Counter = COUNTERS[counter];
  return <Counter />;
}

const THEMES: { value: Theme; label: string; icon: typeof SunIcon }[] = [
  { value: "light", label: "Light theme", icon: SunIcon },
  { value: "dark", label: "Dark theme", icon: MoonIcon },
  { value: "system", label: "Theme of this device", icon: MonitorIcon },
];

function ThemeSwitch() {
  const [theme, setTheme] = useTheme();
  return (
    <div role="group" aria-label="Theme" className="inline-flex rounded-lg bg-sidebar-accent/60 p-0.5">
      {THEMES.map(({ value, label, icon: Icon }) => (
        <button
          key={value}
          type="button"
          aria-label={label}
          title={label}
          aria-pressed={theme === value}
          onClick={() => setTheme(value)}
          className={cn(
            "inline-flex size-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none",
            theme === value && "bg-card text-foreground shadow-xs",
          )}
        >
          <Icon className="size-3.5" aria-hidden="true" />
        </button>
      ))}
    </div>
  );
}

function UserPanel() {
  const user = useUser();
  const logout = useLogout();
  return (
    <div className="flex flex-col gap-3 border-t border-sidebar-border p-3">
      <div className="flex min-w-0 items-center gap-2.5 px-1">
        <span
          aria-hidden="true"
          className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted font-heading text-sm font-semibold text-muted-foreground uppercase"
        >
          {user.email.charAt(0)}
        </span>
        <div className="flex min-w-0 flex-col">
          <span className="truncate text-sm font-medium" title={user.email}>
            {user.email}
          </span>
          {user.role === "demo" && (
            <span className="text-xs text-warning">Demo, read only</span>
          )}
        </div>
      </div>
      <div className="flex items-center justify-between gap-2">
        <ThemeSwitch />
        <Button
          variant="ghost"
          size="sm"
          className="text-muted-foreground"
          disabled={logout.isPending}
          onClick={() => logout.mutate()}
        >
          <LogOutIcon aria-hidden="true" />
          Sign out
        </Button>
      </div>
    </div>
  );
}

/** Brand, navigation and the signed-in person. The same on the desktop rail and in the phone's
 * drawer; `onNavigate` closes the drawer when a link is followed. */
function SidebarContent({ onNavigate, bell = true }: { onNavigate?: () => void; bell?: boolean }) {
  const user = useUser();
  return (
    <div className="flex h-full flex-col">
      <div className="flex h-16 shrink-0 items-center justify-between gap-2 px-4">
        <Brand onNavigate={onNavigate} />
        {bell && <Bell onNavigate={onNavigate} />}
      </div>
      <nav aria-label="Main" className="flex flex-1 flex-col gap-6 overflow-y-auto px-3 pt-2 pb-6">
        {navigationFor(user.role).map((group) => {
          const id = `nav-${group.label.toLowerCase()}`;
          return (
            <div key={group.label} className="flex flex-col gap-1">
              <span
                id={id}
                className="px-2.5 pb-1 text-xs font-medium text-muted-foreground"
              >
                {group.label}
              </span>
              <ul aria-labelledby={id} className="flex flex-col gap-0.5">
                {group.items.map(({ to, label, icon: Icon, end, counter }) => (
                  <li key={to}>
                    <NavLink
                      to={to}
                      end={end}
                      onClick={onNavigate}
                      className={({ isActive }) =>
                        cn(
                          "group/nav flex h-9 items-center gap-3 rounded-lg px-2.5 text-sm text-sidebar-foreground transition-colors hover:bg-sidebar-accent/70 hover:text-sidebar-accent-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none",
                          isActive && "bg-sidebar-accent font-medium text-sidebar-accent-foreground",
                        )
                      }
                    >
                      {({ isActive }) => (
                        <>
                          <Icon
                            aria-hidden="true"
                            className={cn(
                              "size-4 shrink-0 text-muted-foreground transition-colors group-hover/nav:text-sidebar-accent-foreground",
                              isActive && "text-sidebar-primary",
                            )}
                          />
                          {label}
                          {counter && <NavCount counter={counter} />}
                        </>
                      )}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </nav>
      <UserPanel />
    </div>
  );
}

/**
 * After a link opens another page: start it at the top, and move focus to it so a keyboard or
 * screen reader continues in the new content rather than in the navigation. Back and forward
 * are left to the browser, which puts the page back where it was.
 */
function useStartPagesAtTop(main: RefObject<HTMLElement | null>) {
  const { pathname } = useLocation();
  const navigation = useNavigationType();
  const previous = useRef(pathname);
  useEffect(() => {
    if (previous.current === pathname) return;
    previous.current = pathname;
    if (navigation === "POP") return;
    window.scrollTo(0, 0);
    main.current?.focus({ preventScroll: true });
  }, [pathname, navigation, main]);
}

export function AppShell() {
  const user = useUser();
  const [menuOpen, setMenuOpen] = useState(false);
  const main = useRef<HTMLElement>(null);
  // Set when the drawer closes because a link in it was followed.
  const followedLink = useRef(false);
  const close = () => {
    followedLink.current = true;
    setMenuOpen(false);
  };
  useStartPagesAtTop(main);

  return (
    <div className="flex min-h-svh">
      <a
        href="#main"
        className="sr-only z-50 rounded-lg bg-primary px-3 py-2 text-sm font-medium text-primary-foreground focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>

      <aside className="sticky top-0 hidden h-svh w-64 shrink-0 border-r border-sidebar-border bg-sidebar lg:block">
        <SidebarContent />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Phones and tablets: a bar with the menu, the brand and the bell. */}
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b bg-background px-3 lg:hidden">
          <Sheet open={menuOpen} onOpenChange={setMenuOpen}>
            <SheetTrigger asChild>
              <Button variant="ghost" size="icon-lg" aria-label="Open the menu">
                <MenuIcon />
              </Button>
            </SheetTrigger>
            <SheetContent
              side="left"
              aria-describedby={undefined}
              className="w-72 max-w-[85vw] gap-0 border-sidebar-border bg-sidebar p-0"
              onCloseAutoFocus={(event) => {
                // Closed by a link: focus belongs on the new page, not back on the menu button,
                // which is where the dialog would put it once its exit animation ends.
                if (!followedLink.current) return;
                followedLink.current = false;
                event.preventDefault();
                main.current?.focus({ preventScroll: true });
              }}
            >
              <SheetTitle className="sr-only">Menu</SheetTitle>
              <SidebarContent onNavigate={close} bell={false} />
            </SheetContent>
          </Sheet>
          <Brand />
          <div className="ml-auto flex items-center gap-2">
            {/* The sidebar says "Demo, read only"; here, in its closed drawer, nothing would. */}
            {user.role === "demo" && <Tag tone="warning">Read only</Tag>}
            <Bell />
          </div>
        </header>

        <main ref={main} id="main" tabIndex={-1} className="flex flex-1 flex-col outline-none">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
