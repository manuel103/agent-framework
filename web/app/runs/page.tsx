"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { MotionPage } from "@/components/motion-page";
import { StatusBadge } from "@/components/status-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/empty-state";
import { runsApi } from "@/lib/api";
import { RelativeTime } from "@/components/relative-time";

export default function RunsPage() {
  const runs = useQuery({
    queryKey: ["runs"],
    queryFn: runsApi.listAll,
    refetchInterval: 3_000,
  });

  return (
    <MotionPage>
      <header className="mb-10">
        <div className="font-mono text-[10.5px] uppercase tracking-[0.22em] text-accent">
          §00 · index
        </div>
        <h1 className="mt-3 text-[32px] font-medium tracking-tight text-fg">
          run log.
        </h1>
        <p className="mt-3 text-[13px] text-fg-mute">
          every repair attempt across every project, newest first.
        </p>
      </header>

      {runs.isLoading ? (
        <div className="space-y-1.5">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-11" />
          ))}
        </div>
      ) : !runs.data || runs.data.length === 0 ? (
        <EmptyState
          title="no runs yet"
          description="start one from a project's page"
        />
      ) : (
        <ul className="overflow-hidden rounded-sm border border-fg-soft bg-surface">
          {runs.data.map((run, idx) => (
            <motion.li
              key={run.id}
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{
                delay: idx * 0.02,
                duration: 0.18,
                ease: [0.23, 1, 0.32, 1],
              }}
              className="border-b border-fg-soft last:border-b-0"
            >
              <Link
                href={`/runs/${run.id}`}
                className="grid grid-cols-[40px_auto_1fr_auto_auto] items-center gap-4 px-4 py-3 transition-colors duration-160 ease-out hover:bg-[rgb(var(--surface))]/70"
              >
                <span className="font-mono text-[10.5px] text-fg-faint tabular">
                  {String(runs.data.length - idx).padStart(3, "0")}
                </span>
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
                  <span className="font-mono text-[10.5px] uppercase tracking-[0.16em] text-accent">
                    pr · {run.pr_number}
                  </span>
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
    </MotionPage>
  );
}
