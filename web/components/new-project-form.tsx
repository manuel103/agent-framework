"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Toggle } from "@/components/ui/toggle";
import { ApiError, projectsApi } from "@/lib/api";

export function NewProjectForm() {
  const router = useRouter();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [repoUrl, setRepoUrl] = useState("");
  const [branch, setBranch] = useState("main");
  const [autoRepair, setAutoRepair] = useState(false);
  const [testCmd, setTestCmd] = useState("");
  const [error, setError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () =>
      projectsApi.create({
        name: name.trim(),
        repo_url: repoUrl.trim(),
        default_branch: branch.trim() || "main",
        auto_repair_enabled: autoRepair,
        default_test_command: testCmd.trim() || null,
      }),
    onSuccess: (project) => {
      qc.invalidateQueries({ queryKey: ["projects"] });
      router.push(`/projects/${project.id}`);
    },
    onError: (err) => setError((err as ApiError).message),
  });

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setError(null);
        if (!name || !repoUrl) {
          setError("Name and repo URL are required.");
          return;
        }
        mutation.mutate();
      }}
      className="space-y-6"
    >
      <div className="space-y-2">
        <Label htmlFor="name">project name</Label>
        <Input
          id="name"
          placeholder="my-app"
          value={name}
          onChange={(e) => setName(e.target.value)}
          required
        />
      </div>

      <div className="space-y-2">
        <Label htmlFor="repo_url">repository url</Label>
        <Input
          id="repo_url"
          placeholder="https://github.com/owner/repo"
          value={repoUrl}
          onChange={(e) => setRepoUrl(e.target.value)}
          required
        />
      </div>

      <div className="space-y-2">
        <Label htmlFor="branch">default branch</Label>
        <Input
          id="branch"
          placeholder="main"
          value={branch}
          onChange={(e) => setBranch(e.target.value)}
        />
      </div>

      <div className="space-y-3 rounded-sm border border-fg-soft bg-[rgb(var(--bg))]/40 p-4">
        <div className="flex items-center justify-between">
          <div>
            <Label>auto-repair on ci failure</Label>
            <p className="mt-1 text-[10.5px] text-fg-mute">
              when on, a github webhook will queue a repair run automatically
            </p>
          </div>
          <Toggle
            checked={autoRepair}
            onCheckedChange={setAutoRepair}
            label="auto repair"
          />
        </div>
        {autoRepair && (
          <div className="space-y-2 border-t border-fg-soft pt-3">
            <Label htmlFor="default-test">default test command</Label>
            <Input
              id="default-test"
              placeholder="pytest tests/"
              value={testCmd}
              onChange={(e) => setTestCmd(e.target.value)}
              required={autoRepair}
            />
          </div>
        )}
      </div>

      {error && (
        <p className="rounded-sm border border-[rgb(var(--fail))]/30 bg-[rgb(var(--fail))]/5 px-3 py-2 text-[12px] text-[rgb(var(--fail))]">
          err · {error}
        </p>
      )}

      <div className="flex items-center gap-3 pt-2">
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending ? "creating…" : "create →"}
        </Button>
        <Button
          type="button"
          variant="ghost"
          onClick={() => router.back()}
          disabled={mutation.isPending}
        >
          cancel
        </Button>
      </div>
    </form>
  );
}
