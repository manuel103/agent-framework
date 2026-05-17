"use client";

import Link from "next/link";
import { use } from "react";
import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { MotionPage } from "@/components/motion-page";
import { Section } from "@/components/section";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/status-badge";
import { NewRunForm } from "@/components/new-run-form";
import { EmptyState } from "@/components/empty-state";
import { WebhookSetupCard } from "@/components/webhook-setup-card";
import { projectsApi } from "@/lib/api";
import { RelativeTime } from "@/components/relative-time";

export default function ProjectPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);

  const project = useQuery({
    queryKey: ["project", id],
    queryFn: () => projectsApi.get(id),
  });
  const runs = useQuery({
    queryKey: ["project", id, "runs"],
    queryFn: () => projectsApi.listRuns(id),
    refetchInterval: 3_000,
  });

  if (project.isLoading) {
    return (
      <MotionPage>
        <Skeleton className="h-5 w-32" />
        <Skeleton className="mt-6 h-12 w-2/3" />
        <Skeleton className="mt-8 h-72" />
      </MotionPage>
    );
  }

  if (!project.data) {
    return (
      <MotionPage>
        <EmptyState title="project not found" />
      </MotionPage>
    );
  }

  const p = project.data;

  return (
    <MotionPage>
      <Link
        href="/"
        className="font-mono text-[10.5px] uppercase tracking-[0.2em] text-fg-mute transition-colors duration-160 ease-out hover:text-fg-dim"
      >
        ← dashboard
      </Link>

      <header className="mt-7 flex flex-wrap items-end justify-between gap-5">
        <div>
          <div className="font-mono text-[10.5px] uppercase tracking-[0.22em] text-accent">
            project
          </div>
          <h1 className="mt-2 text-[32px] font-medium tracking-tight text-fg">
            {p.name}
          </h1>
          <a
            href={p.repo_url}
            target="_blank"
            rel="noopener noreferrer"
            className="mt-2 inline-flex font-mono text-[12px] text-fg-mute transition-colors duration-160 ease-out hover:text-fg-dim"
          >
            ↗ {p.repo_url.replace(/^https?:\/\//, "")}
          </a>
        </div>
        <div className="text-right font-mono text-[10.5px] uppercase tracking-[0.18em] text-fg-faint">
          <div>
            branch · <span className="text-fg-dim">{p.default_branch}</span>
          </div>
          <div className="mt-1">
            created <RelativeTime iso={p.created_at} />
          </div>
        </div>
      </header>

      <Section
        index={1}
        label="auto-repair"
        trailing={p.auto_repair_enabled ? "enabled" : "disabled"}
      >
        <WebhookSetupCard project={p} />
      </Section>

      <Section index={2} label="start a run">
        <div className="rounded-sm border border-fg-soft bg-surface p-6">
          <NewRunForm projectId={p.id} defaultBranch={p.default_branch} />
        </div>
      </Section>

      <Section
        index={3}
        label="run history"
        trailing={
          runs.data ? `${runs.data.length} total` : undefined
        }
      >
        {runs.isLoading ? (
          <div className="space-y-1.5">
            {[0, 1].map((i) => (
              <Skeleton key={i} className="h-11" />
            ))}
          </div>
        ) : !runs.data || runs.data.length === 0 ? (
          <div className="rounded-sm border border-dashed border-fg-soft bg-surface px-5 py-10 text-center text-[11px] uppercase tracking-[0.18em] text-fg-faint">
            no runs yet
          </div>
        ) : (
          <ul className="overflow-hidden rounded-sm border border-fg-soft bg-surface">
            {runs.data.map((run, idx) => (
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
                      [{run.run_type === "feature_implementation" ? "feature" : "repair"}]
                      {" · "}
                      {run.head_branch}
                      {run.attempt_count > 0 && (
                        <> · {run.attempt_count}× attempt</>
                      )}
                    </p>
                  </div>
                  {run.pr_number != null && run.pr_url ? (
                    <a
                      href={run.pr_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      onClick={(e) => e.stopPropagation()}
                      className="font-mono text-[10.5px] uppercase tracking-[0.16em] text-accent hover:underline"
                    >
                      pr · {run.pr_number}
                    </a>
                  ) : (
                    <span />
                  )}
                  <RelativeTime
                    iso={run.created_at}
                    className="hidden font-mono text-[10.5px] uppercase tracking-[0.16em] text-fg-faint tabular sm:block"
                  />
                </Link>
              </motion.li>
            ))}
          </ul>
        )}
      </Section>
    </MotionPage>
  );
}
