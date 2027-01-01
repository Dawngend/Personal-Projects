import type { Metadata, Viewport } from "next";
import { AppShell } from "@/components/nav/app-shell";
import { QueryProvider } from "@/lib/query-provider";
import "./globals.css";
import "katex/dist/katex.min.css";

export const metadata: Metadata = {
  title: "AndyHub — Study workspace",
  description: "A focused study instrument for turning course material into active recall.",
};

// "cover" lets the tab bar read the phone's safe-area inset at the bottom edge.
export const viewport: Viewport = { viewportFit: "cover" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>
        <QueryProvider>
          <AppShell>{children}</AppShell>
        </QueryProvider>
      </body>
    </html>
  );
}
