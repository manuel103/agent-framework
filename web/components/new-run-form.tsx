"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, projectsApi } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { RunType } from "@/lib/types";

const MODE_COPY: Record<RunType, {
  label: string;
  inputLabel: string;
  inputHint: string;
  placeholder: string;
  submit: string;
  note: string;
}> = {
  ci_repair: {
    label: "ci repair",
    inputLabel: "ci log",
    inputHint: "paste the failing output",
    placeholder: "",
    submit: "repair →",
    note: "optional · extra context for the debugger",
  },
  feature_implementation: {
    label: "feature",
    inputLabel: "feature spec",
    inputHint: "what to build · prose is fine",
    placeholder:
      "Add an /export endpoint that streams CSV. Should accept a project_id query param and return all runs for that project as CSV.",
    submit: "implement →",
    note: "optional · extra context for the planner",
  },
};

export function NewRunForm({
  projectId,
  defaultBranch,
}: {
  projectId: string;
  defaultBranch: string;
}) {
  const router = useRouter();
  const qc = useQueryClient();
  const [mode, setMode] = useState<RunType>("ci_repair");
  const [headBranch, setHeadBranch] = useState("");
  const [testCommand, setTestCommand] = useState("pytest tests/");
  const [ciLog, setCiLog] = useState("");
  const [featureSpec, setFeatureSpec] = useState("");
  const [userTask, setUserTask] = useState("");
  const [error, setError] = useState<string | null>(null);

  const copy = MODE_COPY[mode];

  const mutation = useMutation({
    mutationFn: () =>
      projectsApi.createRun(projectId, {
        head_branch: headBranch || undefined,
        test_command: testCommand,
        ci_log: mode === "ci_repair" ? ciLog : undefined,
        feature_spec: mode === "feature_implementation" ? featureSpec : undefined,
        user_task: userTask || null,
      }),
    onSuccess: (run) => {
      qc.invalidateQueries({ queryKey: ["project", projectId, "runs"] });
      qc.invalidateQueries({ queryKey: ["runs"] });
      router.push(`/runs/${run.id}`);
    },
    onError: (err) => setError((err as ApiError).message),
  });

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setError(null);
        if (!testCommand.trim()) {
          setError("Test command is required.");
          return;
        }
        if (mode === "ci_repair" && !ciLog.trim()) {
          setError("CI log is required for repair runs.");
          return;
        }
        if (mode === "feature_implementation" && !featureSpec.trim()) {
          setError("Feature spec is required for feature runs.");
          return;
        }
        mutation.mutate();
      }}
      className="space-y-6"
    >
      <ModeSelector mode={mode} onChange={setMode} disabled={mutation.isPending} />

      <div className="grid gap-5 sm:grid-cols-2">
        <Field id="head_branch" label="head branch" hint={`defaults to ${defaultBranch}`}>
          <Input
            id="head_branch"
            placeholder={defaultBranch}
            value={headBranch}
            onChange={(e) => setHeadBranch(e.target.value)}
          />
        </Field>

        <Field id="test_command" label="test command" hint="must exit 0 on success">
          <Input
            id="test_command"
            placeholder="pytest tests/foo.py"
            value={testCommand}
            onChange={(e) => setTestCommand(e.target.value)}
            required
          />
        </Field>
      </div>

      <AnimatePresence mode="wait" initial={false}>
        <motion.div
          key={mode}
          initial={{ opacity: 0, filter: "blur(4px)" }}
          animate={{ opacity: 1, filter: "blur(0px)" }}
          exit={{ opacity: 0, filter: "blur(4px)" }}
          transition={{ duration: 0.18, ease: [0.23, 1, 0.32, 1] }}
        >
          <Field id="run_input" label={copy.inputLabel} hint={copy.inputHint}>
            {mode === "ci_repair" ? (
              <Textarea
                id="run_input"
                rows={9}
                value={ciLog}
                onChange={(e) => setCiLog(e.target.value)}
                required
              />
            ) : (
              <Textarea
                id="run_input"
                rows={9}
                placeholder={copy.placeholder}
                value={featureSpec}
                onChange={(e) => setFeatureSpec(e.target.value)}
                required
              />
            )}
          </Field>
        </motion.div>
      </AnimatePresence>

      <Field id="user_task" label="operator note" hint={copy.note}>
        <Textarea
          id="user_task"
          rows={3}
          value={userTask}
          onChange={(e) => setUserTask(e.target.value)}
        />
      </Field>

      {error && (
        <p className="rounded-sm border border-[rgb(var(--fail))]/30 bg-[rgb(var(--fail))]/5 px-3 py-2 text-[12px] text-[rgb(var(--fail))]">
          err · {error}
        </p>
      )}

      <div className="flex items-center gap-3">
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending ? "queuing…" : copy.submit}
        </Button>
      </div>
    </form>
  );
}

function ModeSelector({
  mode,
  onChange,
  disabled,
}: {
  mode: RunType;
  onChange: (next: RunType) => void;
  disabled?: boolean;
}) {
  return (
    <div className="space-y-2">
      <div className="flex items-baseline justify-between">
        <Label>mode</Label>
        <span className="text-[10px] uppercase tracking-[0.16em] text-fg-faint">
          what kind of run
        </span>
      </div>
      <div
        role="radiogroup"
        aria-label="run mode"
        className="inline-flex rounded-sm border border-fg p-0.5 font-mono text-[11px] uppercase tracking-[0.18em]"
      >
        {(["ci_repair", "feature_implementation"] as const).map((value) => {
          const active = mode === value;
          return (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={active}
              disabled={disabled}
              onClick={() => onChange(value)}
              className={cn(
                "px-3 py-1 transition-colors duration-160 ease-out active:scale-[0.97]",
                active
                  ? "bg-[rgb(var(--accent))]/15 text-[rgb(var(--accent))]"
                  : "text-fg-faint hover:text-fg",
                disabled && "cursor-not-allowed opacity-50"
              )}
            >
              {MODE_COPY[value].label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function Field({
  id,
  label,
  hint,
  children,
}: {
  id: string;
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-2">
      <div className="flex items-baseline justify-between">
        <Label htmlFor={id}>{label}</Label>
        {hint && (
          <span className="text-[10px] uppercase tracking-[0.16em] text-fg-faint">
            {hint}
          </span>
        )}
      </div>
      {children}
    </div>
  );
}
