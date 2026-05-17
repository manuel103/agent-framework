from __future__ import annotations

import logging
import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING

from workspace_runtime.exceptions import ImageMissingError
from workspace_runtime.exceptions import RuntimeError as WSError
from workspace_runtime.models import Workspace, WorkspaceState
from workspace_runtime.safety import CommandSafety, default_safety
from workspace_runtime.workspace import WorkspaceHandle, make_workspace_id

if TYPE_CHECKING:
    from docker import DockerClient

log = logging.getLogger(__name__)

DEFAULT_IMAGE = "agent-framework/workspace-base:latest"
DEFAULT_WORKDIR = "/workspace/repo"


@dataclass
class WorkspaceLimits:
    mem_limit: str = "2g"
    nano_cpus: int = 2_000_000_000  # 2 CPUs
    pids_limit: int = 512


class WorkspaceRuntime:
    """Manages ephemeral Docker-backed workspaces for agent runs."""

    def __init__(
        self,
        *,
        docker_client: DockerClient | None = None,
        image: str = DEFAULT_IMAGE,
        safety: CommandSafety | None = None,
        limits: WorkspaceLimits | None = None,
        network_mode: str = "bridge",
    ) -> None:
        if docker_client is None:
            import docker  # local import keeps the module importable without docker installed

            docker_client = docker.from_env()
        self._client = docker_client
        self._image = image
        self._safety = safety or default_safety()
        self._limits = limits or WorkspaceLimits()
        self._network_mode = network_mode

    # ----- public API ----------------------------------------------------

    def create_workspace(
        self,
        repo_url: str,
        branch: str,
        *,
        git_token: str | None = None,
        clone_timeout: float = 300.0,
        mounts: dict[str, str] | None = None,
    ) -> WorkspaceHandle:
        """Spin up an ephemeral workspace and clone the repo into it.

        `mounts` maps absolute host paths → absolute container paths, mounted
        read-only. Intended for seeding local fixture repos in tests and for
        air-gapped/private-repo workflows where credentials shouldn't enter
        the container. Production agent runs should leave this unset.
        """
        self._ensure_image()
        workspace_id = make_workspace_id()
        container_name = f"agent-workspace-{workspace_id}"
        log.info("creating workspace %s for %s@%s", workspace_id, repo_url, branch)

        volumes = None
        if mounts:
            volumes = {
                host: {"bind": container, "mode": "ro"}
                for host, container in mounts.items()
            }

        container = self._client.containers.run(
            self._image,
            name=container_name,
            command=["sleep", "infinity"],
            detach=True,
            auto_remove=False,
            tty=False,
            network_mode=self._network_mode,
            mem_limit=self._limits.mem_limit,
            nano_cpus=self._limits.nano_cpus,
            pids_limit=self._limits.pids_limit,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            working_dir="/workspace",
            volumes=volumes,
            labels={
                "agent-framework.workspace-id": workspace_id,
                "agent-framework.repo-url": repo_url,
                "agent-framework.branch": branch,
            },
        )

        model = Workspace(
            id=workspace_id,
            container_id=container.id,
            repo_url=repo_url,
            branch=branch,
            workdir=DEFAULT_WORKDIR,
            state=WorkspaceState.CREATING,
        )
        handle = WorkspaceHandle(
            runtime=self,
            container=container,
            model=model,
            safety=self._safety,
        )

        try:
            self._clone_and_snapshot(handle, repo_url, branch, git_token, clone_timeout)
        except Exception:
            handle.destroy()
            raise

        handle.model.state = WorkspaceState.READY
        log.info(
            "workspace %s ready (base=%s)", workspace_id, handle.model.base_commit
        )
        return handle

    # ----- internals -----------------------------------------------------

    def _ensure_image(self) -> None:
        try:
            self._client.images.get(self._image)
        except Exception as exc:  # docker.errors.ImageNotFound, etc.
            raise ImageMissingError(
                f"workspace image {self._image!r} not found locally. "
                f"Build it with: docker build -t {self._image} -f docker/workspace.Dockerfile ."
            ) from exc

    def _clone_and_snapshot(
        self,
        handle: WorkspaceHandle,
        repo_url: str,
        branch: str,
        git_token: str | None,
        timeout: float,
    ) -> None:
        env = {}
        clone_url = repo_url
        if git_token:
            # Avoid leaking the token into git history or argv. Use a credential helper file
            # in /tmp scoped to this container only.
            env["GIT_ASKPASS"] = "/tmp/git-askpass.sh"
            handle._exec(  # noqa: SLF001 — runtime setup, intentional
                "printf '%s\\n' '#!/bin/sh' 'echo \"$GIT_TOKEN\"' > /tmp/git-askpass.sh "
                "&& chmod 700 /tmp/git-askpass.sh",
                timeout=10,
                workdir="/",
                env=None,
            )
            env["GIT_TOKEN"] = git_token
            # Rewrite https://github.com/foo/bar -> https://x-access-token@github.com/foo/bar
            if clone_url.startswith("https://") and "@" not in clone_url.split("//", 1)[1]:
                clone_url = clone_url.replace("https://", "https://x-access-token@", 1)

        clone_cmd = (
            f"git clone --depth 1 --branch {shlex.quote(branch)} "
            f"{shlex.quote(clone_url)} {shlex.quote(handle.model.workdir)}"
        )
        result = handle._exec(  # noqa: SLF001
            clone_cmd, timeout=timeout, workdir="/", env=env
        )
        if result.exit_code != 0:
            raise WSError(
                f"git clone failed (exit {result.exit_code}): {result.stderr.strip()}"
            )

        rev = handle._exec(  # noqa: SLF001
            "git rev-parse HEAD", timeout=15, workdir=None, env=None
        )
        if rev.exit_code != 0:
            raise WSError(f"failed to read base commit: {rev.stderr.strip()}")
        handle.model.base_commit = rev.stdout.strip()

    def cleanup_orphans(self) -> int:
        """Remove any leftover agent-workspace-* containers. Returns count removed."""
        removed = 0
        for container in self._client.containers.list(
            all=True, filters={"label": "agent-framework.workspace-id"}
        ):
            try:
                container.remove(force=True)
                removed += 1
            except Exception:
                log.exception("failed to remove orphan container %s", container.id)
        return removed
