import Link from "next/link";
import { MotionPage } from "@/components/motion-page";
import { NewProjectForm } from "@/components/new-project-form";

export default function NewProjectPage() {
  return (
    <MotionPage>
      <Link
        href="/"
        className="font-mono text-[10.5px] uppercase tracking-[0.2em] text-fg-mute transition-colors duration-160 ease-out hover:text-fg-dim"
      >
        ← dashboard
      </Link>

      <div className="mx-auto mt-10 max-w-xl">
        <div className="mb-6 font-mono text-[10.5px] uppercase tracking-[0.22em] text-accent">
          §00 · new project
        </div>
        <h1 className="text-[28px] font-medium leading-tight tracking-tight text-fg">
          connect a repository.
        </h1>
        <p className="mt-4 text-[13px] text-fg-mute">
          point at a GitHub repo. the agent will clone, diagnose, patch,
          validate, and open a PR on a fresh branch.
        </p>

        <div className="mt-10 rounded-sm border border-fg-soft bg-surface p-6">
          <NewProjectForm />
        </div>
      </div>
    </MotionPage>
  );
}
