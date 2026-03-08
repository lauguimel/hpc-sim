"""
Centralised SSH command execution with ControlMaster multiplexing.

All remote commands go through :class:`SSHExecutor`, providing:

* Consistent timeout handling
* Uniform error reporting
* Connection reuse via ``ControlMaster`` (avoids HPC rate-limiting)
"""

from __future__ import annotations

import subprocess
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from .config import HPCConfig

# Default timeouts (seconds)
TIMEOUT_DEFAULT = 30
TIMEOUT_BATCH = 120
TIMEOUT_MKDIR = 10
TIMEOUT_CLEANUP = 300

# ControlMaster options — first connection creates a master socket;
# subsequent connections reuse it (no new TCP handshake).
_CM_OPTS = (
    "-o ControlMaster=auto "
    "-o ControlPath=/tmp/hpc_foam_cm_%r@%h:%p "
    "-o ControlPersist=120s"
)


class SSHExecutor:
    """Execute commands on a remote host via SSH.

    Args:
        username: SSH username.
        host: SSH hostname.
        default_timeout: Default timeout in seconds for single commands.

    Example::

        ssh = SSHExecutor("maitreje", "aqua.qut.edu.au")
        result = ssh.run("qstat -u maitreje")
        print(result.stdout)
    """

    def __init__(
        self,
        username: str,
        host: str,
        default_timeout: int = TIMEOUT_DEFAULT,
    ) -> None:
        self.username = username
        self.host = host
        self.default_timeout = default_timeout

    @classmethod
    def from_config(cls, config: HPCConfig) -> SSHExecutor:
        """Create an executor from an :class:`HPCConfig`."""
        return cls(username=config.username, host=config.hpc_host)

    @property
    def target(self) -> str:
        """SSH target string ``user@host``."""
        return f"{self.username}@{self.host}"

    @property
    def rsync_transport(self) -> str:
        """SSH transport string for ``rsync -e``."""
        return f"ssh {_CM_OPTS}"

    # ------------------------------------------------------------------ #
    # Command execution
    # ------------------------------------------------------------------ #

    def run(
        self,
        command: str,
        timeout: Optional[int] = None,
        check: bool = False,
    ) -> subprocess.CompletedProcess:
        """Execute a single command on the remote host.

        Args:
            command: Shell command to run remotely.
            timeout: SSH timeout in seconds (``None`` → default).
            check: Raise :class:`subprocess.CalledProcessError` on failure.

        Returns:
            :class:`subprocess.CompletedProcess` with *stdout*, *stderr*,
            *returncode*.
        """
        t = timeout if timeout is not None else self.default_timeout
        ssh_cmd = f"ssh {_CM_OPTS} {self.target} '{command}'"
        return subprocess.run(
            ssh_cmd, shell=True, capture_output=True, text=True, timeout=t,
        )

    def run_script(
        self,
        script: str,
        timeout: Optional[int] = None,
    ) -> subprocess.CompletedProcess:
        """Execute a multi-line bash script via SSH stdin pipe.

        More efficient than multiple :meth:`run` calls for batch operations.

        Args:
            script: Bash script content (passed via stdin).
            timeout: SSH timeout in seconds (``None`` → ``TIMEOUT_BATCH``).
        """
        t = timeout if timeout is not None else TIMEOUT_BATCH
        ssh_cmd = f"ssh {_CM_OPTS} {self.target} 'bash -s'"
        return subprocess.run(
            ssh_cmd, input=script, shell=True,
            capture_output=True, text=True, timeout=t,
        )

    # ------------------------------------------------------------------ #
    # Convenience helpers
    # ------------------------------------------------------------------ #

    def mkdir_p(self, path: str, timeout: Optional[int] = None) -> bool:
        """Create a remote directory (``mkdir -p``)."""
        t = timeout or TIMEOUT_MKDIR
        try:
            return self.run(f"mkdir -p {path}", timeout=t).returncode == 0
        except subprocess.TimeoutExpired:
            return False

    def rm_rf(self, path: str, timeout: Optional[int] = None) -> bool:
        """Recursively remove a remote path (``rm -rf``)."""
        t = timeout or TIMEOUT_CLEANUP
        try:
            return self.run(f"rm -rf {path}", timeout=t).returncode == 0
        except subprocess.TimeoutExpired:
            return False

    def file_exists(self, path: str, timeout: Optional[int] = None) -> bool:
        """Check whether a remote path exists."""
        t = timeout or self.default_timeout
        try:
            r = self.run(f"test -e {path} && echo YES || echo NO", timeout=t)
            return "YES" in r.stdout
        except subprocess.TimeoutExpired:
            return False

    def ls_time_dirs(self, path: str) -> list[str]:
        """List OpenFOAM time directories (numeric names) under *path*.

        Returns a sorted list of directory names (ascending float order).
        """
        cmd = (
            f"ls -d {path}/[0-9]* 2>/dev/null "
            "| xargs -I{{}} basename {{}} "
            "| sort -n"
        )
        r = self.run(cmd)
        if r.returncode != 0 or not r.stdout.strip():
            return []
        return r.stdout.strip().splitlines()
