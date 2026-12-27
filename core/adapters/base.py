from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class PathEditResult:
    changed: bool
    message: str
    backup_path: Path | None = None
    added: list[str] = field(default_factory=list)
    duplicates_removed: int = 0
    broadcast_ok: bool = True


class OSAdapter(ABC):
    @property
    @abstractmethod
    def os_name(self) -> str:
        """Return 'windows', 'macos', or 'linux'."""

    @abstractmethod
    def add_to_path(
        self,
        dirs: list[str],
        *,
        backup: bool = True,
        prepend: bool = False,
    ) -> PathEditResult:
        """Safely add directories to user PATH without duplicates."""

    @abstractmethod
    def set_env_var(
        self,
        name: str,
        value: str,
        *,
        backup: bool = True,
    ) -> PathEditResult:
        """Safely set a user-level environment variable."""

    @abstractmethod
    def list_backups(self) -> list[Path]:
        """List saved environment backups, newest first."""

    @abstractmethod
    def restore_backup(self, backup_path: Path) -> PathEditResult:
        """Restore a previously saved environment backup JSON."""

    def post_install_hook(
        self,
        tool_id: str,
        executable_path: str | None = None,
    ) -> list[str]:
        """Optional OS-specific follow-up step after installing a tool."""
        return []