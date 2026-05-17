"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Toggle } from "@/components/ui/toggle";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { ApiError, projectsApi } from "@/lib/api";
import type { Project } from "@/lib/types";

/**
 * Surfaces the auto-repair controls + the URL the user must paste into
 * GitHub's webhook settings. Dirty-state tracked locally; only saved
 * fields are sent on submit (via the PATCH endpoint).
 */
export function WebhookSetupCard({ project }: { project: Project }) {
  const qc = useQueryClient();
  const [enabled, setEnabled] = useState(project.auto_repair_enabled);
  const [cmd, setCmd] = useState(project.default_test_command ?? "");
  const [error, setError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<number | null>(null);

  const dirty =
    enabled !== project.auto_repair_enabled ||
    cmd !== (project.default_test_command ?? "");

  const mutation = useMutation({
    mutationFn: () =>
      projectsApi.patch(project.id, {
        auto_repair_enabled: enabled,
        default_test_command: cmd.trim() ? cmd.trim() : null,
      }),
    onSuccess: (updated) => {
      qc.setQueryData(["project", project.id], updated);
      qc.invalidateQueries({ queryKey: ["projects"] });
      setSavedAt(Date.now());
    },
    onError: (e) => setError((e as ApiError).message),
  });

  const webhookUrl = useWebhookUrl();
  const fullName =
    project.github_full_name ??
    project.repo_url.replace(/^https?:\/\/(www\.)?github\.com\//, "");

  return (
    <div className="overflow-hidden rounded-sm border border-fg-soft bg-surface">
      <div className="grid gap-6 p-5 md:grid-cols-2">
        <Field id="auto-toggle" label="auto-repair on ci failure">
          <div className="flex items-center gap-3">
            <Toggle
              id="auto-toggle"
              checked={enabled}
              onCheckedChange={setEnabled}
              label="enable auto-repair"
            />
            <span className="text-[11px] text-fg-mute">
              fires on webhook · failure · timed_out
            </span>
          </div>
        </Field>
        <Field
          id="default-test-cmd"
          label="default test command"
          hint="required for auto-trigger"
        >
          <Input
            id="default-test-cmd"
            placeholder="pytest tests/"
            value={cmd}
            onChange={(e) => setCmd(e.target.value)}
          />
        </Field>
      </div>

      <div className="flex items-center justify-between gap-3 border-t border-fg-soft px-5 py-3">
        <span className="text-[10.5px] uppercase tracking-[0.18em] text-fg-faint">
          {error ? (
            <span className="text-[rgb(var(--fail))]">err · {error}</span>
          ) : savedAt ? (
            "saved"
          ) : dirty ? (
            "unsaved changes"
          ) : (
            "in sync"
          )}
        </span>
        <Button
          size="sm"
          disabled={!dirty || mutation.isPending}
          onClick={() => {
            setError(null);
            mutation.mutate();
          }}
        >
          {mutation.isPending ? "saving…" : "save →"}
        </Button>
      </div>

      <div className="grid gap-5 border-t border-fg-soft bg-[rgb(var(--bg))]/40 p-5 md:grid-cols-[1fr_auto]">
        <div className="space-y-2">
          <div className="text-[10.5px] uppercase tracking-[0.22em] text-accent">
            webhook · github setup
          </div>
          <p className="text-[12px] text-fg-mute">
            in your repo (or org) → settings → webhooks → add webhook:
          </p>
          <dl className="grid grid-cols-[120px_1fr] gap-x-3 gap-y-1.5 font-mono text-[11.5px]">
            <KV k="payload url" v={webhookUrl} mono />
            <KV k="content type" v="application/json" />
            <KV k="secret" v="$GITHUB_WEBHOOK_SECRET" mono dim />
            <KV k="events" v="just · workflow runs" />
            <KV
              k="bound repo"
              v={fullName}
              mono
              accent={!project.github_full_name}
            />
          </dl>
          {!project.github_full_name && (
            <p className="text-[11px] text-[rgb(var(--warn))]">
              note · this project's repo url isn't a recognized github URL, so
              the webhook will never match. update the project's repo_url to a
              github URL.
            </p>
          )}
        </div>
        <div className="flex items-end">
          <CopyButton text={webhookUrl} />
        </div>
      </div>
    </div>
  );
}

function useWebhookUrl(): string {
  if (typeof window === "undefined") return "";
  return `${window.location.origin}/api/webhooks/github`;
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

function KV({
  k,
  v,
  mono,
  dim,
  accent,
}: {
  k: string;
  v: string;
  mono?: boolean;
  dim?: boolean;
  accent?: boolean;
}) {
  return (
    <>
      <dt className="text-[10.5px] uppercase tracking-[0.16em] text-fg-faint">
        {k}
      </dt>
      <dd
        className={`break-all ${mono ? "font-mono" : ""} ${
          accent
            ? "text-[rgb(var(--warn))]"
            : dim
              ? "text-fg-mute"
              : "text-fg-dim"
        }`}
      >
        {v}
      </dd>
    </>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      onClick={() => {
        navigator.clipboard.writeText(text);
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      }}
    >
      {copied ? "copied" : "copy url"}
    </Button>
  );
}
