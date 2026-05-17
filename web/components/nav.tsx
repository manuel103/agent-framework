"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

export function Nav() {
  const pathname = usePathname();

  const links: Array<{ href: string; label: string; key: string }> = [
    { key: "dashboard", href: "/", label: "Dashboard" },
    { key: "runs", href: "/runs", label: "Runs" },
  ];

  return (
    <header className="sticky top-0 z-10 h-14 border-b border-fg-soft bg-[rgb(var(--bg))]/85 backdrop-blur-md">
      <div className="mx-auto flex h-full max-w-[1100px] items-center justify-between px-8">
        <Link
          href="/"
          className="group flex items-baseline gap-3 transition-colors duration-160 ease-out hover:text-fg"
        >
          <span className="text-[11px] uppercase tracking-[0.2em] text-accent">
            ci&middot;repair
          </span>
          <span className="text-fg-faint text-[11px]">/</span>
          <span className="text-fg-mute text-[11px] uppercase tracking-[0.18em] group-hover:text-fg-dim">
            instrument panel
          </span>
        </Link>

        <nav className="flex items-center gap-1">
          {links.map((link) => {
            const active =
              link.href === "/"
                ? pathname === "/"
                : pathname.startsWith(link.href);
            return (
              <Link
                key={link.key}
                href={link.href}
                className={cn(
                  "relative px-3 py-1.5 text-[11px] uppercase tracking-[0.18em] transition-colors duration-160 ease-out",
                  active ? "text-fg" : "text-fg-mute hover:text-fg-dim"
                )}
              >
                {active && (
                  <span
                    aria-hidden
                    className="pointer-events-none absolute inset-x-3 -bottom-px h-px bg-accent"
                  />
                )}
                {link.label}
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
