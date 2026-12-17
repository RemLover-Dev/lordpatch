"""Structured exception hierarchy for lordpatch with actionable error diagnostics."""

from __future__ import annotations


class LordPatchError(Exception):
    """Base exception for all lordpatch operational and validation errors."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def format_diagnostic(self) -> str:
        """Return a clean multi-line diagnostic string suitable for CLI logs."""
        if self.hint:
            return f"{self.message}\n  Hint: {self.hint}"
        return self.message


class PathSecurityError(LordPatchError):
    """Raised when a target path is invalid, absolute, or escapes the project root."""


class DumpError(LordPatchError):
    """Raised when generating a project context dump fails."""


class PatchFormatError(LordPatchError):
    """Raised when a patch file cannot be read or does not match the expected schema."""


class PatchValidationError(LordPatchError):
    """Raised when one or more patch operations fail pre-commit validation."""

    def __init__(
        self,
        message: str,
        *,
        op_index: int | None = None,
        op_type: str | None = None,
        file_path: str | None = None,
        edit_index: int | None = None,
        hint: str | None = None,
    ) -> None:
        self.op_index = op_index
        self.op_type = op_type
        self.file_path = file_path
        self.edit_index = edit_index

        parts: list[str] = []
        if op_index is not None:
            op_label = f"Operation #{op_index}"
            if op_type:
                op_label += f" ({op_type})"
            parts.append(op_label)
        if file_path:
            parts.append(f"file='{file_path}'")
        if edit_index is not None:
            parts.append(f"edit #{edit_index}")

        prefix = f"[{' | '.join(parts)}] " if parts else ""
        super().__init__(f"{prefix}{message}", hint=hint)


class GitApplyError(LordPatchError):
    """Raised when applying a unified diff via `git apply` fails."""


class RollbackError(LordPatchError):
    """Raised when restoring a backup snapshot fails."""


class GitCommandError(LordPatchError):
    """Raised when Git status, staging, commit, or push operations fail."""