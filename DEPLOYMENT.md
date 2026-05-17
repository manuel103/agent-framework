# Deployment

The system is three long-running processes plus two stateful dependencies:

| Process    | What it does                                                       |
| ---------- | ------------------------------------------------------------------ |
| **api**    | FastAPI HTTP server. Webhooks, REST, frontend backend.             |
| **worker** | Celery worker. Runs the repair pipeline; needs Docker socket.      |
| **migrate**| One-shot. `alembic upgrade head`. Blocks api/worker on success.    |
| postgres   | All persistent state (projects, runs, run_steps).                  |
| redis      | Celery broker + result backend.                                    |

The same Docker image runs both `api` and `worker` — they differ only in
the entrypoint command.

## Quick start (compose, prod-like)

```bash
cp .env.example .env
# fill in ANTHROPIC_API_KEY, GITHUB_APP_* or GITHUB_TOKEN, GITHUB_WEBHOOK_SECRET, API_KEY
docker-compose --profile app up --build
```

The `migrate` service runs `alembic upgrade head` once, exits, and only
then are `api` and `worker` started. `api` is reachable at
`http://localhost:8000`.

## Dev loop (compose for deps only, processes on host)

```bash
docker-compose up -d postgres redis
.venv/bin/alembic upgrade head
CELERY_BROKER_URL=redis://localhost:6380/0 \
  .venv/bin/celery -A api.celery_app worker --loglevel=info &
CELERY_BROKER_URL=redis://localhost:6380/0 \
  .venv/bin/uvicorn api.main:app --reload
```

Or omit `CELERY_BROKER_URL` entirely — the dispatcher falls back to
spawning a thread per run. Convenient for tight iteration, lossy on
crash.

## Secrets

### GitHub App private key

Generate the `.pem` once in the App's settings page. Two ways to ship
it to the worker:

  - **Inline PEM** via `GITHUB_APP_PRIVATE_KEY` env var. Newlines must be
    preserved — most secret stores handle this; raw `.env` files need
    `\n` literals depending on parser.
  - **File path** via `GITHUB_APP_PRIVATE_KEY_PATH`, with the file
    mounted in (e.g. compose `secrets:` or a k8s `Secret` mounted as a
    volume). Easier to rotate.

The two are mutually exclusive — set whichever fits your secret-store
ergonomics.

### Anthropic / GitHub / API keys

Plain env vars. Don't commit `.env`. The `api` and `worker` services in
`docker-compose.yml` read it via `env_file:` — never bake secrets into
the image.

## Docker socket exposure

The `worker` service mounts `/var/run/docker.sock`. **This grants
effective root on the host** to anything running inside the worker.
Acceptable trade-offs:

  - **Single-tenant / trusted operator**: fine, simplest path.
  - **Multi-tenant SaaS**: not fine. Run workers on dedicated hosts,
    use Firecracker / gVisor / Kata containers, or move the workspace
    runtime to ephemeral VMs.

The API container does *not* need socket access — it only enqueues.

## Scaling

  - **More throughput**: `docker-compose --profile app up --scale worker=N`.
    Each worker runs `--concurrency=1` (one repair at a time) since
    pipelines are CPU/disk-heavy. Add replicas, not concurrency.
  - **Admission control**: per-project `max_concurrent_runs` and
    `monthly_token_budget` are the per-project caps. Set via
    `POST /projects` or `PATCH /projects/{id}`.

## Health & observability

  - `GET /health` — process aliveness. Exposed in compose via the
    `api` healthcheck.
  - **Langfuse**: set `LANGFUSE_PUBLIC_KEY` + `LANGFUSE_SECRET_KEY` to
    light up per-pipeline traces. Inert when keys are empty.
  - **Logs**: structured `logging` to stdout — pick them up with
    whatever ships container logs in your environment.

## Migrations

  - Author with `alembic revision -m "<slug>"` (or `--autogenerate`).
  - Versions live in `alembic/versions/` and use `batch_alter_table`
    so SQLite-based tests keep working.
  - `migrate` service in compose runs `alembic upgrade head`. For
    non-compose deploys, run that same command before the api/worker
    boot.
  - `tests/test_migrations.py` catches model/migration drift in CI.
