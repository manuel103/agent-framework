"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import { useQuery } from "@tanstack/react-query";
import { MotionPage } from "@/components/motion-page";
import { Section } from "@/components/section";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/status-badge";
import { projectsApi, runsApi } from "@/lib/api";
import { RelativeTime } from "@/components/relative-time";

export default function DashboardPage() {
  const projects = useQuery({
    queryKey: ["projects"],
    queryFn: projectsApi.list,
  });
  const recentRuns = useQuery({
    queryKey: ["runs"],
    queryFn: runsApi.listAll,
    refetchInterval: 4_000,
  });

  return (
    <MotionPage>
      {/* Page header — masthead-like, with kicker + title + lede */}
      <header className="mb-14">
        <div className="font-mono text-[10.5px] uppercase tracking-[0.24em] text-accent">
          report · 001
        </div>
        <h1 className="mt-3 text-[34px] font-medium leading-[1.1] tracking-tight text-fg">
          autonomous repair,
          <br />
          <span className="text-fg-mute">in steady state.</span>
        </h1>
        <p className="mt-5 max-w-xl text-[13px] text-fg-mute">
          A console for failing CI runs. Diagnoses, patches, validates, opens
          the PR — and shows you every step it took to get there.
        </p>
        <div className="mt-7">
          <Link href="/projects/new">
            <Button>new project →</Button>
          </Link>
        </div>
      </header>

      <Section
        index={1}
        label="projects"
        trailing={
          projects.data ? `${projects.data.length} total` : undefined
        }
      >
        {projects.isLoading ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-28" />
            ))}
          </div>
        ) : !projects.data || projects.data.length === 0 ? (
          <EmptyState
            title="no projects"
            description="connect a repository to start running repairs"
            action={
              <Link href="/projects/new">
                <Button>new project →</Button>
              </Link>
            }
          />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {projects.data.map((project, idx) => (
              <motion.div
                key={project.id}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                transition={{
                  delay: idx * 0.04,
                  duration: 0.2,
                  ease: [0.23, 1, 0.32, 1],
                }}
              >
                <Link
                  href={`/projects/${project.id}`}
                  className="group/card block rounded-sm border border-fg-soft bg-surface px-5 py-4 transition-[border-color,background-color] duration-160 ease-out hover:border-fg hover:bg-[rgb(var(--surface))]/60"
                >
                  <div className="flex items-baseline justify-between gap-3">
                    <h3 className="truncate font-mono text-[13.5px] text-fg">
                      {project.name}
                    </h3>
                    <span
                      className="text-[10px] uppercase tracking-[0.16em] text-fg-faint transition-colors duration-160 ease-out group-hover/card:text-accent"
                      aria-hidden
                    >
                      →
                    </span>
                  </div>
                  <p className="mt-1 truncate font-mono text-[11px] text-fg-mute">
                    {project.repo_url.replace(/^https?:\/\//, "")}
                  </p>
                  <div className="mt-5 flex items-center justify-between font-mono text-[10.5px] uppercase tracking-[0.16em] text-fg-faint">
                    <span>{project.default_branch}</span>
                    <RelativeTime iso={project.created_at} />
                  </div>
                </Link>
              </motion.div>
            ))}
          </div>
        )}
      </Section>

      <Section
        index={2}
        label="recent runs"
        trailing={
          <Link
            href="/runs"
            className="hover:text-fg-dim transition-colors duration-160 ease-out"
          >
            view all →
          </Link>
        }
      >
        {recentRuns.isLoading ? (
          <div className="space-y-1.5">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-11" />
            ))}
          </div>
        ) : !recentRuns.data || recentRuns.data.length === 0 ? (
          <div className="rounded-sm border border-dashed border-fg-soft bg-surface px-5 py-10 text-center text-[11px] uppercase tracking-[0.18em] text-fg-faint">
            no runs yet
          </div>
        ) : (
          <ul className="overflow-hidden rounded-sm border border-fg-soft bg-surface">
            {recentRuns.data.slice(0, 8).map((run, idx) => (
              <motion.li
                key={run.id}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                transition={{
                  delay: idx * 0.03,
                  duration: 0.2,
                  ease: [0.23, 1, 0.32, 1],
                }}
                className="border-b border-fg-soft last:border-b-0"
              >
                <Link
                  href={`/runs/${run.id}`}
                  className="grid grid-cols-[auto_1fr_auto_auto] items-center gap-4 px-4 py-3 transition-colors duration-160 ease-out hover:bg-[rgb(var(--surface))]/70"
                >
                  <StatusBadge status={run.status} size="sm" />
                  <div className="min-w-0">
                    <p className="truncate text-[12.5px] text-fg-dim">
                      {run.final_diagnosis ?? run.test_command}
                    </p>
                    <p className="mt-0.5 truncate font-mono text-[10.5px] text-fg-faint">
                      {run.head_branch}
                      {run.attempt_count > 0 && (
                        <> · {run.attempt_count}× attempt</>
                      )}
                    </p>
                  </div>
                  <RelativeTime
                    iso={run.created_at}
                    className="hidden font-mono text-[10.5px] uppercase tracking-[0.16em] text-fg-faint tabular sm:block"
                  />
                  <span
                    aria-hidden
                    className="text-fg-faint transition-colors duration-160 ease-out hover:text-accent"
                  >
                    →
                  </span>
                </Link>
              </motion.li>
            ))}
          </ul>
        )}
      </Section>
    </MotionPage>
  );
}
