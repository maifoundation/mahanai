"""Optional Docker sandbox for shell commands (``mahanai --sandbox docker``).

When enabled, ``run_command`` executes inside a throw-away container with only
the current workspace mounted at ``/workspace``. Defaults are conservative:
no network, all capabilities dropped, no-new-privileges, non-root user,
memory/pid limits.

This is defence-in-depth for *shell commands only*. File tools (read/write/edit)
still operate on the host workspace, and a container is not a perfect boundary.
See SECURITY.md.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

DEFAULT_IMAGE = "python:3.12-slim"
CONTAINER_WORKDIR = "/workspace"

_mode: str | None = None  # session override (set from the CLI flag)


class SandboxError(RuntimeError):
    """Raised when the requested sandbox cannot be used."""


def set_sandbox_mode(mode: str | None) -> None:
    global _mode
    _mode = mode


def get_sandbox_mode() -> str:
    """``"docker"`` or ``"none"``. Precedence: CLI flag > MAHANAI_SANDBOX > config."""
    if _mode:
        return _mode
    env = os.environ.get("MAHANAI_SANDBOX", "").strip().lower()
    if env in ("docker", "none"):
        return env
    from mahanai.config import load_sandbox_mode

    return load_sandbox_mode()


def docker_available() -> bool:
    return shutil.which("docker") is not None


def require_docker() -> None:
    """Raise a clean, actionable error if Docker cannot be used."""
    if not docker_available():
        raise SandboxError(
            "Sandbox mode 'docker' was requested but the `docker` CLI was not found on PATH.\n"
            "  Install Docker (https://docs.docker.com/get-docker/) or run without --sandbox."
        )
    try:
        proc = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True, text=True, timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SandboxError(f"Could not talk to Docker: {e}") from e
    if proc.returncode != 0:
        raise SandboxError(
            "Docker is installed but its daemon is not reachable. Start Docker and retry.\n"
            f"  ({(proc.stderr or '').strip()[:200]})"
        )


def build_docker_argv(command: str, *, workspace: Path, cwd: Path) -> list[str]:
    """Build the ``docker run`` argv for *command*; *cwd* must be inside *workspace*."""
    workspace = workspace.resolve()
    cwd = cwd.resolve()
    try:
        rel = cwd.relative_to(workspace)
    except ValueError as e:
        raise SandboxError(f"cwd {cwd} is outside the sandboxed workspace {workspace}") from e
    workdir = CONTAINER_WORKDIR if str(rel) == "." else f"{CONTAINER_WORKDIR}/{rel.as_posix()}"
    image = os.environ.get("MAHANAI_SANDBOX_IMAGE", DEFAULT_IMAGE)
    network = os.environ.get("MAHANAI_SANDBOX_NETWORK", "none")
    argv = [
        "docker", "run", "--rm", "-i",
        "--network", network,
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--memory", os.environ.get("MAHANAI_SANDBOX_MEMORY", "1g"),
        "--pids-limit", "256",
        "-v", f"{workspace}:{CONTAINER_WORKDIR}",
        "-w", workdir,
    ]
    if hasattr(os, "getuid"):
        argv += ["--user", f"{os.getuid()}:{os.getgid()}"]
    argv += [image, "sh", "-c", command]
    return argv


def run_shell(
    command: str,
    *,
    workspace: Path,
    cwd: Path,
    timeout: int,
) -> subprocess.CompletedProcess[str]:
    """Run *command* on the host, or in Docker if sandbox mode is ``docker``.

    Host execution keeps the existing behaviour (``shell=True`` in *cwd*).
    """
    if get_sandbox_mode() == "docker":
        require_docker()
        return subprocess.run(
            build_docker_argv(command, workspace=workspace, cwd=cwd),
            capture_output=True, text=True, timeout=max(1, timeout),
        )
    return subprocess.run(
        command, shell=True, cwd=str(cwd),  # noqa: S602 - approved by the user first
        capture_output=True, text=True, timeout=max(1, timeout), env=os.environ.copy(),
    )
