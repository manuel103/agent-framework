import type {
  CreateProjectBody,
  CreateRunBody,
  Project,
  ProjectPatch,
  Run,
  RunListItem,
  RunStep,
} from "./types";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json", ...init.headers },
    ...init,
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* ignore */
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const projectsApi = {
  list: () => api<Project[]>("/projects"),
  get: (id: string) => api<Project>(`/projects/${id}`),
  create: (body: CreateProjectBody) =>
    api<Project>("/projects", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  patch: (id: string, body: ProjectPatch) =>
    api<Project>(`/projects/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  remove: (id: string) =>
    api<void>(`/projects/${id}`, { method: "DELETE" }),
  listRuns: (id: string) =>
    api<RunListItem[]>(`/projects/${id}/runs`),
  createRun: (id: string, body: CreateRunBody) =>
    api<Run>(`/projects/${id}/runs`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
};

export const runsApi = {
  listAll: () => api<RunListItem[]>("/runs"),
  get: (id: string) => api<Run>(`/runs/${id}`),
  steps: (id: string) => api<RunStep[]>(`/runs/${id}/steps`),
  diff: (id: string) => api<{ diff: string }>(`/runs/${id}/diff`),
  logs: (id: string) => api<{ ci_log: string }>(`/runs/${id}/logs`),
  // Clones the run's inputs into a fresh queued Run. Same project,
  // same prompt; new id, no output fields. Backend returns the new Run.
  rerun: (id: string) =>
    api<Run>(`/runs/${id}/rerun`, { method: "POST" }),
};
