"""lordpatch: Project context dumper (royalDump.txt), atomic patcher, interactive backup manager, and Git helper."""

from .config import DumpConfig
from .dumper import DumpStats, ProjectDumper
from .errors import (
    DumpError,
    GitApplyError,
    GitCommandError,
    LordPatchError,
    PatchFormatError,
    PatchValidationError,
    PathSecurityError,
    RollbackError,
)
from .interactive import run_backup_manager
from .patcher import (
    BackupInfo,
    VirtualPatcher,
    apply_git_patch,
    build_git_commit_message,
    delete_backup,
    get_backup_by_id,
    list_backups,
    rollback_backup,
    run_git_commit_and_push,
    update_backup_note,
)

__version__ = "2.0.0"

__all__ = [
    "__version__",
    "BackupInfo",
    "DumpConfig",
    "DumpError",
    "DumpStats",
    "GitApplyError",
    "GitCommandError",
    "LordPatchError",
    "PatchFormatError",
    "PatchValidationError",
    "PathSecurityError",
    "ProjectDumper",
    "RollbackError",
    "VirtualPatcher",
    "apply_git_patch",
    "build_git_commit_message",
    "delete_backup",
    "get_backup_by_id",
    "list_backups",
    "rollback_backup",
    "run_backup_manager",
    "run_git_commit_and_push",
    "update_backup_note",
]
