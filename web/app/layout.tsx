import type { Metadata } from "next";
import { IBM_Plex_Mono, IBM_Plex_Sans } from "next/font/google";
import "./globals.css";
import { Providers } from "./providers";
import { Nav } from "@/components/nav";

const mono = IBM_Plex_Mono({
  subsets: ["latin"],
  weight: ["300", "400", "500", "600"],
  variable: "--font-mono",
  display: "swap",
});

const sans = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-sans",
  display: "swap",
});

export const metadata: Metadata = {
  title: "CI Repair · Instrument Panel",
  description: "Autonomous CI repair — diagnose, patch, ship.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    // `suppressHydrationWarning` on <body> tolerates attributes injected by
    // browser extensions (ColorZilla's `cz-shortcut-listen`, Grammarly, etc.)
    // before React hydrates. Scoped to this one node — real mismatches inside
    // the tree still error.
    <html lang="en" className={`dark ${mono.variable} ${sans.variable}`}>
      <body className="min-h-dvh" suppressHydrationWarning>
        <Providers>
          <div className="flex min-h-dvh flex-col">
            <Nav />
            {/* The main content sits in a narrow, deliberately offset column.
                The grid background + horizon line live on <body>; this column
                anchors readable text width without going full bleed. */}
            <main className="flex-1">
              <div className="mx-auto w-full max-w-[1100px] px-8 pb-24 pt-16">
                {children}
              </div>
            </main>
          </div>
        </Providers>
      </body>
    </html>
  );
}
