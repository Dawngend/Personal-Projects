"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import styles from "./app-shell.module.css";

const TABS = [
  { href: "/", label: "Today", icon: "◎" },
  { href: "/decks", label: "Decks", icon: "▦" },
  { href: "/notes", label: "Notes", icon: "¶" },
  { href: "/search", label: "Search", icon: "⌕" },
  { href: "/decks/new", label: "Upload", icon: "↑" },
];

/** The tab that owns this page, or null when no tab does (for example a module reviewer). */
export function currentTab(pathname: string) {
  if (pathname === "/") return "/";
  if (pathname.startsWith("/decks/new")) return "/decks/new";
  if (pathname.startsWith("/decks")) return "/decks";
  if (pathname.startsWith("/notes")) return "/notes";
  if (pathname.startsWith("/search")) return "/search";
  return null;
}

function AppNav({ pathname }: { pathname: string }) {
  const current = currentTab(pathname);
  return (
    <nav className={styles.nav} aria-label="Main">
      <ul>
        {TABS.map((tab) => (
          <li key={tab.href}>
            <Link href={tab.href} aria-current={tab.href === current ? "page" : undefined}>
              <span aria-hidden="true">{tab.icon}</span>
              {tab.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  // A study session gets the whole screen so nothing covers the answer buttons.
  if (pathname.startsWith("/study/")) return children;
  return (
    <div className={styles.shell}>
      <AppNav pathname={pathname} />
      <div className={styles.content}>{children}</div>
    </div>
  );
}
