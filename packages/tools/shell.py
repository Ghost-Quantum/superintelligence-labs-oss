"""Sandboxed shell tool: allowlisted commands, no shell interpretation.

Hard rules:
- ``shell=False`` always; arguments are passed as a list, so shell
  metacharacters (``;``, ``|``, ``$()``) are inert text.
- Only commands in the allowlist may run (default: echo/pwd/date).
- Fixed timeout and output cap; working directory is pinned.
This is a local convenience tool, not a security boundary for
untrusted code — keep the allowlist tiny.
"""
from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

from packages.core.safety import redact

DEFAULT_ALLOWED = frozenset({"echo", "pwd", "date"})
_MAX_OUTPUT_CHARS = 4000


class SandboxError(ValueError):
    """Raised when a command is not allowed in the sandbox."""


class SandboxShell:
    def __init__(
        self,
        allowed: frozenset[str] | set[str] | None = None,
        cwd: str | Path | None = None,
        timeout_seconds: float = 5.0,
    ) -> None:
        self.allowed = frozenset(allowed) if allowed is not None else DEFAULT_ALLOWED
        self.cwd = str(cwd) if cwd is not None else None
        self.timeout_seconds = timeout_seconds

    def run(self, command: str) -> str:
        argv = shlex.split(command)
        if not argv:
            raise SandboxError("empty command")
        program = Path(argv[0]).name
        if program not in self.allowed or argv[0] != program:
            raise SandboxError(
                f"command not allowed in sandbox: {argv[0]!r} "
                f"(allowed: {', '.join(sorted(self.allowed))})"
            )
        try:
            proc = subprocess.run(
                argv,
                shell=False,
                cwd=self.cwd,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise SandboxError(
                f"command timed out after {self.timeout_seconds}s: {program}"
            ) from None
        output = (proc.stdout or "") + (proc.stderr or "")
        return redact(output.strip()[:_MAX_OUTPUT_CHARS])
