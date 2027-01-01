import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "../components/nav/app-shell";

const location = vi.hoisted(() => ({ pathname: "/" }));
vi.mock("next/navigation", () => ({ usePathname: () => location.pathname }));

function renderAt(pathname: string) {
  location.pathname = pathname;
  return renderToStaticMarkup(
    <AppShell>
      <p>Page</p>
    </AppShell>,
  );
}

function currentLink(html: string) {
  return html.match(/<a[^>]*aria-current="page"[^>]*>.*?<\/a>/)?.[0] ?? "";
}

describe("App navigation", () => {
  it.each([
    ["/", "Today"],
    ["/decks", "Decks"],
    ["/notes", "Notes"],
    ["/search", "Search"],
    ["/decks/new", "Upload"],
  ])("links %s to its page and marks the %s tab as current", (path, label) => {
    const html = renderAt(path);
    expect(html).toContain(`href="${path}"`);
    const link = currentLink(html);
    expect(link).toContain(`href="${path}"`);
    expect(link).toContain(label);
    expect(html.match(/aria-current/g)).toHaveLength(1);
  });

  it("keeps the section marked on pages inside it", () => {
    expect(currentLink(renderAt("/decks/7"))).toContain('href="/decks"');
    expect(currentLink(renderAt("/notes/3"))).toContain('href="/notes"');
  });

  it("hides the bar during a study session", () => {
    const html = renderAt("/study/abc123");
    expect(html).toContain("Page");
    expect(html).not.toContain("<nav");
  });
});
