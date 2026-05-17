"use client";

import Link from "next/link";
import { use, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import ReactMarkdown from "react-markdown";
import { MotionPage } from "@/components/motion-page";
import { Section } from "@/components/section";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/status-badge";
import { StepTimeline } from "@/components/step-timeline";
import { DiffViewer } from "@/components/diff-viewer";
import { TokenUsageRow } from "@/components/token-usage";
import { Badge } from "@/components/ui/badge";
import { ApiError, runsApi } from "@/lib/api";
import { RelativeTime } from "@/components/relative-time";
import { formatDuration, shortenSha } from "@/lib/format";
import type { RunStatus } from "@/lib/types";

const TERMINAL: RunStatus[] = [
  "success",
  "failed",
  "error",
  "max_iterations_reached",
];

export default function RunPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);

  const run = useQuery({
    queryKey: ["run", id],
    queryFn: () => runsApi.get(id),
    refetchInterval: (q) => {
      const data = q.state.data;
      if (!data) return 2_000;
      return TERMINAL.includes(data.status) ? false : 2_000;
    },
  });

  const steps = useQuery({
    queryKey: ["run", id, "steps"],
    queryFn: () => runsApi.steps(id),
    refetchInterval: (q) =>
      run.data && TERMINAL.includes(run.data.status) ? false : 3_000,
  });

  const diff = useQuery({
    queryKey: ["run", id, "diff"],
    queryFn: () => runsApi.diff(id),
    enabled: run.data ? TERMINAL.includes(run.data.status) : false,
  });

  const logs = useQuery({
    queryKey: ["run", id, "logs"],
    queryFn: () => runsApi.logs(id),
    // Feature runs have no CI log — the spec is on the run row itself.
    enabled: run.data?.run_type !== "feature_implementation",
  });

  const [logsOpen, setLogsOpen] = useState(false);

  const qc = useQueryClient();
  const router = useRouter();
  const [rerunError, setRerunError] = useState<string | null>(null);
  const rerun = useMutation({
    mutationFn: () => runsApi.rerun(id),
    onSuccess: (newRun) => {
      qc.invalidateQueries({ queryKey: ["runs"] });
      qc.invalidateQueries({
        queryKey: ["project", newRun.project_id, "runs"],
      });
      router.push(`/runs/${newRun.id}`);
    },
    onError: (err) => setRerunError((err as ApiError).message),
  });

  if (run.isLoading || !run.data) {
    return (
      <MotionPage>
        <Skeleton className="h-4 w-32" />
        <Skeleton className="mt-6 h-10 w-2/3" />
        <Skeleton className="mt-8 h-44" />
      </MotionPage>
    );
  }

  const r = run.data;
  let sec = 0;
  const nextSec = () => ++sec;

  return (
    <MotionPage>
      <Link
        href={`/projects/${r.project_id}`}
        className="font-mono text-[10.5px] uppercase tracking-[0.2em] text-fg-mute transition-colors duration-160 ease-out hover:text-fg-dim"
      >
        ← back to project
      </Link>

      {/* Masthead — like the dateline + headline of a report */}
      <header className="mt-7">
        <div className="flex items-center gap-3">
          <span className="font-mono text-[10.5px] uppercase tracking-[0.22em] text-accent">
            run · {r.id.slice(0, 6)}
          </span>
          <span className="text-fg-faint">·</span>
          <StatusBadge status={r.status} />
          <span className="font-mono text-[10px] uppercase tracking-[0.18em] text-fg-mute">
            [{r.run_type === "feature_implementation" ? "feature" : "repair"}]
          </span>
          {r.pr_number != null && r.pr_url && (
            <a
              href={r.pr_url}
              target="_blank"
              rel="noopener noreferrer"
              className="ml-1 inline-flex items-center gap-1 rounded-sm border border-[rgb(var(--accent))]/40 bg-[rgb(var(--accent))]/10 px-2 py-0.5 text-[10px] uppercase tracking-[0.16em] text-accent transition-colors duration-160 ease-out hover:bg-[rgb(var(--accent))]/20"
            >
              pr · {r.pr_number}
            </a>
          )}
          <button
            type="button"
            onClick={() => {
              setRerunError(null);
              rerun.mutate();
            }}
            disabled={rerun.isPending}
            title="Clone this run's inputs into a fresh queued run"
            className="ml-auto inline-flex items-center gap-1.5 rounded-sm border border-fg-soft px-2.5 py-1 font-mono text-[10.5px] uppercase tracking-[0.18em] text-fg-dim transition-[border-color,background-color,color] duration-160 ease-out hover:border-[rgb(var(--accent))]/50 hover:bg-[rgb(var(--accent))]/8 hover:text-accent active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {rerun.isPending ? "queuing…" : "rerun →"}
          </button>
        </div>
        {rerunError && (
          <p className="mt-3 rounded-sm border border-[rgb(var(--fail))]/30 bg-[rgb(var(--fail))]/5 px-3 py-2 text-[12px] text-[rgb(var(--fail))]">
            rerun · {rerunError}
          </p>
        )}

        <h1 className="mt-4 text-[26px] font-medium leading-tight tracking-tight text-fg">
          {r.final_diagnosis ?? r.test_command}
        </h1>

        <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-2 font-mono text-[10.5px] uppercase tracking-[0.16em] text-fg-faint">
          <span>
            branch · <span className="text-fg-dim">{r.head_branch}</span>
          </span>
          {r.head_sha && (
            <span>
              sha · <span className="text-fg-dim">{shortenSha(r.head_sha)}</span>
            </span>
          )}
          <span className="max-w-[24rem] truncate normal-case tracking-normal text-[11px]">
            cmd ·{" "}
            <code className="rounded-sm border border-fg-soft bg-[rgb(var(--bg))] px-1.5 py-0.5 text-fg-dim">
              {r.test_command}
            </code>
          </span>
          <span>
            t · <RelativeTime iso={r.created_at} />
          </span>
          {r.started_at && r.completed_at && (
            <span>
              ran ·{" "}
              <span className="text-fg-dim">
                {formatDuration(r.started_at, r.completed_at)}
              </span>
            </span>
          )}
        </div>
      </header>

      {r.tokens && (r.tokens.input > 0 || r.tokens.cache_read > 0) && (
        <div className="mt-8">
          <TokenUsageRow tokens={r.tokens} />
        </div>
      )}

      {r.error && (
        <div className="mt-7 rounded-sm border border-[rgb(var(--fail))]/30 bg-[rgb(var(--fail))]/5 p-4">
          <div className="mb-1 font-mono text-[10.5px] uppercase tracking-[0.22em] text-[rgb(var(--fail))]">
            err · pipeline
          </div>
          <pre className="whitespace-pre-wrap font-mono text-[12px] text-[rgb(var(--fail))]/85">
            {r.error}
          </pre>
        </div>
      )}

      {!TERMINAL.includes(r.status) && (
        <div className="mt-7 flex items-center gap-3 rounded-sm border border-[rgb(var(--accent))]/30 bg-[rgb(var(--accent))]/8 px-4 py-3 font-mono text-[12px] text-accent">
          <span className="caret-blink">▸</span>
          pipeline running · this page refreshes automatically
        </div>
      )}

      {r.final_diagnosis && (
        <Section
          index={nextSec()}
          label={r.run_type === "feature_implementation" ? "plan" : "diagnosis"}
        >
          <div className="rounded-sm border border-fg-soft bg-surface p-5">
            <p className="prose-sans text-fg">{r.final_diagnosis}</p>
            {r.final_fix_summary && (
              <p className="prose-sans mt-3 text-fg-dim">
                <span className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-accent">
                  {r.run_type === "feature_implementation" ? "impl · " : "fix · "}
                </span>
                {r.final_fix_summary}
              </p>
            )}
          </div>
        </Section>
      )}

      {r.audit_risks && r.audit_risks.length > 0 && (
        <Section
          index={nextSec()}
          label="security audit"
          trailing={
            r.audit_approved === false
              ? "blocked"
              : `${r.audit_risks.length} risk${r.audit_risks.length === 1 ? "" : "s"}`
          }
        >
          <div className="overflow-hidden rounded-sm border border-fg-soft bg-surface">
            <div className="flex items-center gap-3 border-b border-fg-soft px-4 py-3">
              <Badge variant={r.audit_approved === false ? "fail" : "ok"}>
                {r.audit_approved === false ? "blocked" : "approved"}
              </Badge>
              <span className="font-mono text-[11px] text-fg-mute">
                {r.audit_risks.length} risk{r.audit_risks.length === 1 ? "" : "s"} flagged
              </span>
            </div>
            <ul>
              {r.audit_risks.map((risk, i) => (
                <li
                  key={i}
                  className="grid grid-cols-[auto_120px_1fr] items-baseline gap-4 border-b border-fg-soft px-4 py-3 last:border-b-0"
                >
                  <Badge
                    variant={
                      risk.severity === "high"
                        ? "fail"
                        : risk.severity === "medium"
                          ? "warn"
                          : "muted"
                    }
                  >
                    {risk.severity}
                  </Badge>
                  <span className="font-mono text-[11px] text-fg-mute">
                    {risk.category}
                  </span>
                  <p className="text-[12.5px] text-fg-dim">{risk.detail}</p>
                </li>
              ))}
            </ul>
          </div>
        </Section>
      )}

      <Section index={nextSec()} label="pipeline">
        {steps.isLoading ? (
          <Skeleton className="h-40" />
        ) : steps.data ? (
          <StepTimeline steps={steps.data} />
        ) : null}
      </Section>

      {(r.status === "success" || r.attempt_count > 0) && (
        <Section index={nextSec()} label="diff">
          {diff.isLoading ? (
            <Skeleton className="h-40" />
          ) : diff.data ? (
            <DiffViewer diff={diff.data.diff} />
          ) : null}
        </Section>
      )}

      {r.documentation && (
        <Section index={nextSec()} label="pr description">
          <div className="rounded-sm border border-fg-soft bg-surface">
            <div className="border-b border-fg-soft px-5 py-4">
              <h3 className="text-[14px] font-medium text-fg">
                {r.documentation.pr_title}
              </h3>
            </div>
            <div className="prose-sans px-5 py-5 text-fg-dim [&_code]:rounded-sm [&_code]:border [&_code]:border-fg-soft [&_code]:bg-[rgb(var(--bg))] [&_code]:px-1 [&_code]:py-0.5 [&_code]:font-mono [&_code]:text-[12px] [&_code]:text-accent [&_h1]:mt-4 [&_h1]:text-[15px] [&_h1]:font-medium [&_h1]:text-fg [&_h2]:mt-5 [&_h2]:text-[14px] [&_h2]:font-medium [&_h2]:text-fg [&_h3]:mt-4 [&_h3]:text-[13px] [&_h3]:font-medium [&_h3]:text-fg [&_li]:my-1 [&_p]:my-3 [&_strong]:text-fg [&_ul]:list-disc [&_ul]:pl-5">
              <ReactMarkdown>{r.documentation.pr_description}</ReactMarkdown>
            </div>
          </div>
        </Section>
      )}

      {r.run_type === "feature_implementation" ? (
        <Section
          index={nextSec()}
          label="feature spec"
          trailing={
            <button
              onClick={() => setLogsOpen((v) => !v)}
              className="transition-colors duration-160 ease-out hover:text-fg-dim"
            >
              {logsOpen ? "[ - ]" : "[ + ]"}
            </button>
          }
        >
          {logsOpen && (
            <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded-sm border border-fg-soft bg-[rgb(var(--bg))] p-4 font-mono text-[11.5px] leading-[1.55] text-fg-dim">
              {r.feature_spec ?? ""}
            </pre>
          )}
        </Section>
      ) : (
        <Section
          index={nextSec()}
          label="original ci log"
          trailing={
            <button
              onClick={() => setLogsOpen((v) => !v)}
              className="transition-colors duration-160 ease-out hover:text-fg-dim"
            >
              {logsOpen ? "[ - ]" : "[ + ]"}
            </button>
          }
        >
          {logsOpen &&
            (logs.isLoading ? (
              <Skeleton className="h-40" />
            ) : (
              <pre className="max-h-96 overflow-auto rounded-sm border border-fg-soft bg-[rgb(var(--bg))] p-4 font-mono text-[11.5px] leading-[1.55] text-fg-dim">
                {logs.data?.ci_log ?? ""}
              </pre>
            ))}
        </Section>
      )}
    </MotionPage>
  );
}
