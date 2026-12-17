"""Atomic JSON patch applicator, backup/rollback manager, and Git commit helper."""

from __future__ import annotations

import datetime
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import BACKUP_DIR_NAME
from .errors import (
    GitApplyError,
    GitCommandError,
    LordPatchError,
    PatchFormatError,
    PatchValidationError,
    PathSecurityError,
    RollbackError,
)
from .logger import get_logger


@dataclass(frozen=True)
class BackupInfo:
    """Metadata describing a stored rollback snapshot."""

    snapshot_id: str
    created_at: str
    description: str
    user_note: str
    commit_message: str
    patch_file: str
    operations: list[str]
    files: dict[str, dict[str, Any]]
    file_count: int
    size_bytes: int
    path: Path


def normalize_rel_path(raw_path: str) -> str:
    """Convert a relative path to clean POSIX form without leading './'."""
    normalized = raw_path.strip().replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def safe_resolve(base_dir: Path, rel_path: str) -> Path:
    """Resolve a relative path and ensure it stays strictly inside base_dir."""
    if not rel_path or not rel_path.strip():
        raise PathSecurityError("Target file path cannot be empty.")

    candidate = Path(rel_path)
    if candidate.is_absolute():
        raise PathSecurityError(
            f"Absolute paths are forbidden in patches: '{rel_path}'",
            hint="Use a path relative to the project root (e.g., 'src/App.tsx').",
        )

    base_resolved = base_dir.resolve()
    target_resolved = (base_resolved / candidate).resolve()

    if not target_resolved.is_relative_to(base_resolved):
        raise PathSecurityError(
            f"Path traversal detected outside project root: '{rel_path}'",
            hint="Remove '..' segments that point outside the project directory.",
        )

    if target_resolved == base_resolved:
        raise PathSecurityError(
            f"Target path resolves to the project root directory itself: '{rel_path}'"
        )

    return target_resolved


def _replace_nth(text: str, old: str, new: str, occurrence: int) -> str:
    """Replace the 1-based Nth occurrence of `old` with `new`."""
    start = 0
    idx = -1
    for _ in range(occurrence):
        idx = text.find(old, start)
        if idx == -1:
            raise ValueError(f"Occurrence #{occurrence} not found.")
        start = idx + len(old)
    return text[:idx] + new + text[idx + len(old) :]


def _collapse_ws(value: str) -> str:
    """Collapse all whitespace sequences into single spaces for diagnostic hints."""
    return re.sub(r"\s+", " ", value).strip()


def _parse_created_at(snapshot_id: str, raw_created_at: Any) -> str:
    """Return a clean human-readable timestamp from manifest or legacy snapshot_id."""
    if isinstance(raw_created_at, str) and raw_created_at.strip():
        return raw_created_at.strip()
    try:
        dt = datetime.datetime.strptime(snapshot_id, "%Y%m%d_%H%M%S_%f")
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return snapshot_id


def _compute_dir_size_bytes(directory: Path) -> int:
    """Sum file sizes recursively under `directory`."""
    if not directory.exists():
        return 0
    total = 0
    for item in directory.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                continue
    return total


def _build_backup_info(entry: Path, manifest: dict[str, Any]) -> BackupInfo:
    """Construct a BackupInfo from a parsed manifest dict (supporting legacy manifests)."""
    snapshot_id = str(manifest.get("snapshot_id") or entry.name)
    created_at = _parse_created_at(snapshot_id, manifest.get("created_at"))
    description = str(manifest.get("description") or "Untitled patch")
    user_note = str(manifest.get("user_note") or "").strip()
    raw_commit_msg = str(manifest.get("commit_message") or "").strip()
    commit_message = raw_commit_msg or user_note or description
    patch_file = str(manifest.get("patch_file") or "")

    raw_ops = manifest.get("operations")
    operations = (
        [str(item) for item in raw_ops if isinstance(item, str)]
        if isinstance(raw_ops, list)
        else []
    )

    raw_files = manifest.get("files")
    files_map: dict[str, dict[str, Any]] = (
        {
            str(k): (v if isinstance(v, dict) else {"existed": bool(v)})
            for k, v in raw_files.items()
        }
        if isinstance(raw_files, dict)
        else {}
    )

    size_bytes = _compute_dir_size_bytes(entry / "files")

    return BackupInfo(
        snapshot_id=snapshot_id,
        created_at=created_at,
        description=description,
        user_note=user_note,
        commit_message=commit_message,
        patch_file=patch_file,
        operations=operations,
        files=files_map,
        file_count=len(files_map),
        size_bytes=size_bytes,
        path=entry,
    )


class VirtualPatcher:
    """Applies patch operations in memory first, then commits atomically with backups."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir.resolve()
        self.logger = get_logger()
        # In-memory staged file states: rel_path -> None (deleted) or dict(text, eol, bom)
        self.state: dict[str, dict[str, Any] | None] = {}
        # Original disk bytes captured before first touch: rel_path -> bytes | None
        self.originals: dict[str, bytes | None] = {}

    def _load(self, rel_path: str, *, op_index: int, op_type: str) -> dict[str, Any] | None:
        """Load a file into the virtual staging area, preserving EOL style and UTF-8 BOM."""
        if rel_path in self.state:
            return self.state[rel_path]

        abs_path = safe_resolve(self.base_dir, rel_path)
        if not abs_path.exists():
            self.originals[rel_path] = None
            self.state[rel_path] = None
            return None

        if abs_path.is_dir():
            raise PatchValidationError(
                "Target path is a directory, not a file.",
                op_index=op_index,
                op_type=op_type,
                file_path=rel_path,
            )

        try:
            raw = abs_path.read_bytes()
        except OSError as exc:
            raise PatchValidationError(
                f"Unable to read file from disk: {exc}",
                op_index=op_index,
                op_type=op_type,
                file_path=rel_path,
            ) from exc

        self.originals[rel_path] = raw
        has_bom = raw.startswith(b"\xef\xbb\xbf")

        try:
            decoded = raw[3:].decode("utf-8") if has_bom else raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PatchValidationError(
                f"File is not valid UTF-8 text: {exc}",
                op_index=op_index,
                op_type=op_type,
                file_path=rel_path,
                hint="Only UTF-8 text files can be modified with JSON patches.",
            ) from exc

        eol = "\r\n" if "\r\n" in decoded else "\n"
        entry = {
            "text": decoded.replace("\r\n", "\n"),
            "eol": eol,
            "bom": has_bom,
        }
        self.state[rel_path] = entry
        self.logger.debug("Loaded '%s' (eol=%r, bom=%s)", rel_path, eol, has_bom)
        return entry

    def stage_operations(self, operations: list[dict[str, Any]]) -> list[str]:
        """Validate and stage all operations in memory without touching disk."""
        summary: list[str] = []

        for idx, item in enumerate(operations, start=1):
            if not isinstance(item, dict):
                raise PatchValidationError(
                    "Each operation must be a JSON object.",
                    op_index=idx,
                )

            op = item.get("op")
            raw_path = item.get("path")
            if not isinstance(op, str) or not op:
                raise PatchValidationError(
                    "Missing or invalid 'op' field.",
                    op_index=idx,
                    hint="Allowed operations: create, overwrite, edit, delete, rename.",
                )
            if not isinstance(raw_path, str) or not raw_path.strip():
                raise PatchValidationError(
                    "Missing or invalid 'path' field.",
                    op_index=idx,
                    op_type=op,
                )

            rel_path = normalize_rel_path(raw_path)

            if op == "create":
                self._stage_create(idx, rel_path, item)
                summary.append(f"[CREATE]    {rel_path}")
            elif op == "overwrite":
                self._stage_overwrite(idx, rel_path, item)
                summary.append(f"[OVERWRITE] {rel_path}")
            elif op == "edit":
                edit_count = self._stage_edit(idx, rel_path, item)
                summary.append(f"[EDIT]      {rel_path} ({edit_count} edit(s))")
            elif op == "delete":
                self._stage_delete(idx, rel_path)
                summary.append(f"[DELETE]    {rel_path}")
            elif op == "rename":
                to_path = self._stage_rename(idx, rel_path, item)
                summary.append(f"[RENAME]    {rel_path} -> {to_path}")
            else:
                raise PatchValidationError(
                    f"Unknown operation type '{op}'.",
                    op_index=idx,
                    op_type=op,
                    file_path=rel_path,
                    hint="Supported operations are: create, overwrite, edit, delete, rename.",
                )

        return summary

    def _stage_create(self, idx: int, rel_path: str, item: dict[str, Any]) -> None:
        existing = self._load(rel_path, op_index=idx, op_type="create")
        if existing is not None:
            raise PatchValidationError(
                "File already exists on disk.",
                op_index=idx,
                op_type="create",
                file_path=rel_path,
                hint="Use 'overwrite' to replace the entire file, or 'edit' for targeted changes.",
            )
        content = item.get("content")
        if not isinstance(content, str):
            raise PatchValidationError(
                "Field 'content' must be a string.",
                op_index=idx,
                op_type="create",
                file_path=rel_path,
            )
        self.state[rel_path] = {
            "text": content.replace("\r\n", "\n"),
            "eol": "\n",
            "bom": False,
        }

    def _stage_overwrite(self, idx: int, rel_path: str, item: dict[str, Any]) -> None:
        existing = self._load(rel_path, op_index=idx, op_type="overwrite")
        content = item.get("content")
        if not isinstance(content, str):
            raise PatchValidationError(
                "Field 'content' must be a string.",
                op_index=idx,
                op_type="overwrite",
                file_path=rel_path,
            )
        self.state[rel_path] = {
            "text": content.replace("\r\n", "\n"),
            "eol": existing["eol"] if existing else "\n",
            "bom": existing["bom"] if existing else False,
        }

    def _stage_edit(self, idx: int, rel_path: str, item: dict[str, Any]) -> int:
        existing = self._load(rel_path, op_index=idx, op_type="edit")
        if existing is None:
            raise PatchValidationError(
                "File does not exist.",
                op_index=idx,
                op_type="edit",
                file_path=rel_path,
                hint="Verify the file path or run `lordpatch dump` to refresh the project snapshot.",
            )

        edits = item.get("edits")
        if not isinstance(edits, list) or not edits:
            raise PatchValidationError(
                "Field 'edits' must be a non-empty list.",
                op_index=idx,
                op_type="edit",
                file_path=rel_path,
            )

        text: str = existing["text"]
        for e_idx, edit in enumerate(edits, start=1):
            if not isinstance(edit, dict):
                raise PatchValidationError(
                    "Each edit entry must be a JSON object with 'find' and 'replace'.",
                    op_index=idx,
                    op_type="edit",
                    file_path=rel_path,
                    edit_index=e_idx,
                )

            find_str = edit.get("find")
            replace_str = edit.get("replace")
            occurrence = edit.get("occurrence")

            if not isinstance(find_str, str) or not find_str:
                raise PatchValidationError(
                    "Field 'find' must be a non-empty string.",
                    op_index=idx,
                    op_type="edit",
                    file_path=rel_path,
                    edit_index=e_idx,
                )
            if not isinstance(replace_str, str):
                raise PatchValidationError(
                    "Field 'replace' must be a string.",
                    op_index=idx,
                    op_type="edit",
                    file_path=rel_path,
                    edit_index=e_idx,
                )

            find_norm = find_str.replace("\r\n", "\n")
            replace_norm = replace_str.replace("\r\n", "\n")
            count = text.count(find_norm)

            if count == 0:
                preview = find_norm[:120].replace("\n", "\\n")
                hint = (
                    "The file may have been modified since the last dump. "
                    "Run `lordpatch dump` to regenerate `royalDump.txt` and retry."
                )
                if _collapse_ws(find_norm) and _collapse_ws(find_norm) in _collapse_ws(text):
                    hint = (
                        "A whitespace-normalized match exists in this file. "
                        "Check indentation (spaces vs tabs) or trailing spaces in the 'find' block."
                    )
                raise PatchValidationError(
                    f"Target snippet not found. Preview: {preview!r}",
                    op_index=idx,
                    op_type="edit",
                    file_path=rel_path,
                    edit_index=e_idx,
                    hint=hint,
                )

            if occurrence is None:
                if count > 1:
                    preview = find_norm[:120].replace("\n", "\\n")
                    raise PatchValidationError(
                        f"Ambiguous match: snippet matched {count} times. Preview: {preview!r}",
                        op_index=idx,
                        op_type="edit",
                        file_path=rel_path,
                        edit_index=e_idx,
                        hint="Add more surrounding context to 'find', or specify 'occurrence' (1-based int or 'all').",
                    )
                text = text.replace(find_norm, replace_norm, 1)
            elif occurrence == "all":
                text = text.replace(find_norm, replace_norm)
            elif isinstance(occurrence, int) and not isinstance(occurrence, bool) and 1 <= occurrence <= count:
                text = _replace_nth(text, find_norm, replace_norm, occurrence)
            else:
                raise PatchValidationError(
                    f"Invalid 'occurrence' value {occurrence!r} (matched {count} time(s)).",
                    op_index=idx,
                    op_type="edit",
                    file_path=rel_path,
                    edit_index=e_idx,
                    hint=f"Use an integer between 1 and {count}, or 'all'.",
                )

        existing["text"] = text
        return len(edits)

    def _stage_delete(self, idx: int, rel_path: str) -> None:
        existing = self._load(rel_path, op_index=idx, op_type="delete")
        if existing is None:
            raise PatchValidationError(
                "Cannot delete file because it does not exist.",
                op_index=idx,
                op_type="delete",
                file_path=rel_path,
            )
        self.state[rel_path] = None

    def _stage_rename(self, idx: int, rel_path: str, item: dict[str, Any]) -> str:
        raw_to = item.get("to")
        if not isinstance(raw_to, str) or not raw_to.strip():
            raise PatchValidationError(
                "Missing or invalid 'to' destination path.",
                op_index=idx,
                op_type="rename",
                file_path=rel_path,
            )
        to_path = normalize_rel_path(raw_to)

        src = self._load(rel_path, op_index=idx, op_type="rename")
        if src is None:
            raise PatchValidationError(
                "Source file does not exist.",
                op_index=idx,
                op_type="rename",
                file_path=rel_path,
            )
        dst = self._load(to_path, op_index=idx, op_type="rename")
        if dst is not None:
            raise PatchValidationError(
                f"Destination file '{to_path}' already exists.",
                op_index=idx,
                op_type="rename",
                file_path=rel_path,
            )

        self.state[to_path] = src
        self.state[rel_path] = None
        return to_path

    def commit(
        self,
        description: str,
        *,
        create_backup: bool = True,
        user_note: str = "",
        patch_file: str = "",
        operations: list[str] | None = None,
    ) -> Path | None:
        """Persist backup snapshot (optional) and write all staged changes to disk."""
        backup_root: Path | None = None

        if create_backup:
            now = datetime.datetime.now()
            snapshot_id = now.strftime("%Y%m%d_%H%M%S_%f")
            created_at = now.strftime("%Y-%m-%d %H:%M:%S")
            clean_note = user_note.strip()
            effective_commit_msg = clean_note or description

            backup_root = self.base_dir / BACKUP_DIR_NAME / snapshot_id
            files_backup_dir = backup_root / "files"
            files_backup_dir.mkdir(parents=True, exist_ok=True)

            manifest: dict[str, Any] = {
                "snapshot_id": snapshot_id,
                "created_at": created_at,
                "description": description,
                "user_note": clean_note,
                "commit_message": effective_commit_msg,
                "patch_file": patch_file,
                "operations": list(operations) if operations else [],
                "files": {},
            }

            for rel_path, original_bytes in self.originals.items():
                if original_bytes is not None:
                    dest = files_backup_dir / rel_path
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(original_bytes)
                    manifest["files"][rel_path] = {"existed": True}
                else:
                    manifest["files"][rel_path] = {"existed": False}

            (backup_root / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            self.logger.debug("Created rollback snapshot at '%s'", backup_root)

        # Write all staged file modifications to disk
        for rel_path, entry in self.state.items():
            abs_path = safe_resolve(self.base_dir, rel_path)
            if entry is None:
                if abs_path.exists():
                    abs_path.unlink()
                    self.logger.debug("Deleted '%s'", rel_path)
            else:
                abs_path.parent.mkdir(parents=True, exist_ok=True)
                final_text = entry["text"].replace("\n", entry["eol"])
                raw = final_text.encode("utf-8")
                if entry["bom"]:
                    raw = b"\xef\xbb\xbf" + raw
                abs_path.write_bytes(raw)
                self.logger.debug("Wrote '%s' (%d bytes)", rel_path, len(raw))

        return backup_root


def load_json_patch(patch_path: Path) -> tuple[str, list[dict[str, Any]]]:
    """Read and perform top-level schema validation on a JSON patch file."""
    if not patch_path.exists():
        raise PatchFormatError(
            f"Patch file not found: '{patch_path}'",
            hint="Provide a valid path (e.g., `lordpatch apply patch.json`).",
        )

    try:
        raw_text = patch_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PatchFormatError(f"Failed to read patch file '{patch_path}': {exc}") from exc

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise PatchFormatError(
            f"Invalid JSON syntax in '{patch_path}' at line {exc.lineno}, column {exc.colno}: {exc.msg}",
            hint="Ensure the patch file was copied completely without markdown code fences (```).",
        ) from exc

    if not isinstance(data, dict):
        raise PatchFormatError(
            f"Top-level JSON value in '{patch_path}' must be an object.",
            hint='Expected structure: {"description": "...", "operations": [...]}',
        )

    description = str(data.get("description") or "Untitled patch")
    operations = data.get("operations")
    if not isinstance(operations, list) or not operations:
        raise PatchFormatError(
            f"Patch file '{patch_path}' must contain a non-empty 'operations' array."
        )

    return description, operations


def list_backups(base_dir: Path) -> list[BackupInfo]:
    """Return all available rollback snapshots sorted chronologically (oldest to newest)."""
    backups_root = base_dir.resolve() / BACKUP_DIR_NAME
    if not backups_root.exists():
        return []

    results: list[BackupInfo] = []
    for entry in sorted(backups_root.iterdir()):
        manifest_path = entry / "manifest.json"
        if not entry.is_dir() or not manifest_path.exists():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(manifest, dict):
                results.append(_build_backup_info(entry, manifest))
        except Exception:
            continue

    return results


def get_backup_by_id(base_dir: Path, snapshot_id: str) -> BackupInfo:
    """Resolve a backup snapshot by exact ID or unique prefix."""
    query = snapshot_id.strip()
    if not query:
        raise RollbackError("Snapshot ID cannot be empty.")

    backups = list_backups(base_dir)
    if not backups:
        raise RollbackError(
            f"No backup snapshots found in '{base_dir.resolve() / BACKUP_DIR_NAME}'.",
            hint="Backups are created automatically when running `lordpatch apply` without `--no-backup`.",
        )

    exact = [b for b in backups if b.snapshot_id == query]
    if len(exact) == 1:
        return exact[0]

    prefix_matches = [b for b in backups if b.snapshot_id.startswith(query)]
    if len(prefix_matches) == 1:
        return prefix_matches[0]

    if len(prefix_matches) > 1:
        candidates = ", ".join(b.snapshot_id for b in prefix_matches[:5])
        raise RollbackError(
            f"Snapshot ID prefix '{query}' is ambiguous ({len(prefix_matches)} matches).",
            hint=f"Specify a longer prefix. Matching IDs: {candidates}",
        )

    available = ", ".join(b.snapshot_id for b in backups[-5:])
    raise RollbackError(
        f"Snapshot '{query}' not found.",
        hint=f"Recent available snapshot IDs: {available}",
    )


def update_backup_note(base_dir: Path, snapshot_id: str, user_note: str) -> BackupInfo:
    """Update `user_note` and recompute `commit_message` inside a snapshot's manifest.json."""
    target = get_backup_by_id(base_dir, snapshot_id)
    manifest_path = target.path / "manifest.json"

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RollbackError(f"Corrupted backup manifest in '{target.path}': {exc}") from exc

    description = str(manifest.get("description") or target.description or "Untitled patch")
    clean_note = user_note.strip()
    manifest["user_note"] = clean_note
    manifest["commit_message"] = clean_note or description
    manifest.setdefault("snapshot_id", target.snapshot_id)
    manifest.setdefault("created_at", target.created_at)
    manifest.setdefault("patch_file", target.patch_file)
    manifest.setdefault("operations", list(target.operations))

    try:
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError as exc:
        raise RollbackError(f"Failed to update backup manifest '{manifest_path}': {exc}") from exc

    return _build_backup_info(target.path, manifest)


def delete_backup(base_dir: Path, snapshot_id: str) -> BackupInfo:
    """Permanently delete a stored backup snapshot directory and return its info."""
    target = get_backup_by_id(base_dir, snapshot_id)
    try:
        shutil.rmtree(target.path)
    except OSError as exc:
        raise RollbackError(
            f"Failed to remove backup snapshot '{target.snapshot_id}': {exc}"
        ) from exc
    return target


def rollback_backup(
    base_dir: Path,
    snapshot_id: str | None = None,
    *,
    keep_backup: bool = False,
) -> BackupInfo:
    """Restore the latest (or specified) backup snapshot and optionally keep its folder."""
    logger = get_logger()
    base_resolved = base_dir.resolve()
    backups = list_backups(base_resolved)

    if not backups:
        raise RollbackError(
            f"No backup snapshots found in '{base_resolved / BACKUP_DIR_NAME}'.",
            hint="Backups are created automatically when running `lordpatch apply` without `--no-backup`.",
        )

    target = get_backup_by_id(base_resolved, snapshot_id) if snapshot_id else backups[-1]

    manifest_path = target.path / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RollbackError(f"Corrupted backup manifest in '{target.path}': {exc}") from exc

    files_dir = target.path / "files"
    files_map: dict[str, Any] = manifest.get("files", {})

    for rel_path, info in files_map.items():
        abs_path = safe_resolve(base_resolved, rel_path)
        if info.get("existed"):
            src = files_dir / rel_path
            if not src.exists():
                raise RollbackError(
                    f"Backup payload missing for '{rel_path}' inside snapshot '{target.snapshot_id}'."
                )
            abs_path.parent.mkdir(parents=True, exist_ok=True)
            abs_path.write_bytes(src.read_bytes())
            logger.info("Restored: %s", rel_path)
        else:
            if abs_path.exists():
                abs_path.unlink()
                logger.info("Removed newly created file: %s", rel_path)

    if not keep_backup:
        shutil.rmtree(target.path, ignore_errors=True)
    return target


def apply_git_patch(base_dir: Path, patch_path: Path, *, dry_run: bool = False) -> None:
    """Validate and apply a standard unified diff (.patch/.diff) via `git apply`."""
    logger = get_logger()
    if shutil.which("git") is None:
        raise GitApplyError(
            "Git executable not found in PATH.",
            hint="Install Git or use JSON patch format (`patch.json`) which does not require Git.",
        )

    if not patch_path.exists():
        raise GitApplyError(f"Diff file not found: '{patch_path}'")

    check_cmd = ["git", "apply", "--check", "--ignore-whitespace", str(patch_path)]
    logger.debug("Running check command: %s", " ".join(check_cmd))
    check_res = subprocess.run(
        check_cmd,
        cwd=base_dir,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    if check_res.returncode != 0:
        details = (check_res.stderr or check_res.stdout).strip()
        raise GitApplyError(
            f"`git apply --check` failed (no files were modified):\n{details}",
            hint="Ensure your working tree matches the dump used to generate this diff.",
        )

    if dry_run:
        return

    apply_cmd = ["git", "apply", "--ignore-whitespace", str(patch_path)]
    logger.debug("Running apply command: %s", " ".join(apply_cmd))
    apply_res = subprocess.run(
        apply_cmd,
        cwd=base_dir,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    if apply_res.returncode != 0:
        details = (apply_res.stderr or apply_res.stdout).strip()
        raise GitApplyError(f"`git apply` failed:\n{details}")


def _ensure_git_repo(base_dir: Path) -> None:
    """Verify Git is installed and `base_dir` is inside a valid Git working tree."""
    if shutil.which("git") is None:
        raise GitCommandError(
            "Git executable not found in PATH.",
            hint="Install Git and ensure `git` is accessible from your terminal.",
        )

    probe = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=base_dir,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if probe.returncode != 0 or probe.stdout.strip().lower() != "true":
        raise GitCommandError(
            f"Directory is not inside a Git repository: '{base_dir}'",
            hint="Initialize a repository with `git init` or pass `--root` pointing to a Git repo.",
        )


def build_git_commit_message(backups: list[BackupInfo]) -> tuple[str, str]:
    """Build a structured (subject, body) Git commit message from one or more snapshots."""
    if not backups:
        raise LordPatchError(
            "No backup snapshots provided to build a Git commit message.",
            hint="Apply at least one patch first with `lordpatch apply patch.json`.",
        )

    ordered = sorted(backups, key=lambda b: b.snapshot_id)

    if len(ordered) == 1:
        item = ordered[0]
        raw_lines = [line.rstrip() for line in item.commit_message.splitlines()]
        subject = next((line.strip() for line in raw_lines if line.strip()), "") or item.description
        extra_note_lines = raw_lines[1:] if len(raw_lines) > 1 else []

        body_parts: list[str] = []
        if any(line.strip() for line in extra_note_lines):
            body_parts.append("\n".join(extra_note_lines).strip())

        meta_lines: list[str] = []
        if item.patch_file:
            meta_lines.append(f"Patch file: {item.patch_file}")
        if item.user_note and item.description and item.description.strip() != subject:
            meta_lines.append(f"Patch description: {item.description}")
        meta_lines.append(f"Snapshot ID: {item.snapshot_id}")
        body_parts.append("\n".join(meta_lines))

        if item.operations:
            ops_block = "Operations:\n" + "\n".join(f"- {op}" for op in item.operations)
            body_parts.append(ops_block)
        elif item.files:
            files_block = "Affected files:\n" + "\n".join(
                f"- {rel}" for rel in sorted(item.files.keys())
            )
            body_parts.append(files_block)

        return subject, "\n\n".join(part for part in body_parts if part)

    # Multiple snapshots combined in chronological order
    first_lines: list[str] = []
    for item in ordered:
        line = next(
            (ln.strip() for ln in item.commit_message.splitlines() if ln.strip()),
            item.description,
        )
        first_lines.append(line)

    unique_subjects = list(dict.fromkeys(first_lines))
    if len(unique_subjects) == 1:
        subject = unique_subjects[0]
    else:
        subject = f"Apply {len(ordered)} lordpatch updates: {first_lines[-1]}"

    entries: list[str] = []
    for idx, item in enumerate(ordered, start=1):
        title_line = first_lines[idx - 1]
        lines = [f"- [{item.snapshot_id}] {title_line}"]
        if item.user_note and item.description and item.description.strip() != title_line:
            lines.append(f"  Patch description: {item.description}")
        if item.operations:
            for op in item.operations:
                lines.append(f"  * {op}")
        elif item.files:
            for rel in sorted(item.files.keys()):
                lines.append(f"  * {rel}")
        entries.append("\n".join(lines))

    body = "Included lordpatch snapshots:\n\n" + "\n\n".join(entries)
    return subject, body


def get_git_status_short(base_dir: Path) -> str:
    """Return `git status --short` output for `base_dir`."""
    resolved = base_dir.resolve()
    _ensure_git_repo(resolved)

    res = subprocess.run(
        ["git", "status", "--short"],
        cwd=resolved,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        details = (res.stderr or res.stdout).strip()
        raise GitCommandError(f"`git status --short` failed:\n{details}")
    return res.stdout.strip()


def run_git_commit_and_push(
    base_dir: Path,
    subject: str,
    body: str,
    *,
    stage_all: bool = True,
    push: bool = False,
) -> str:
    """Stage changes (optional), commit with subject/body safely, and optionally push."""
    logger = get_logger()
    resolved = base_dir.resolve()
    _ensure_git_repo(resolved)

    clean_subject = subject.strip()
    if not clean_subject:
        raise GitCommandError("Git commit subject cannot be empty.")

    outputs: list[str] = []

    if stage_all:
        logger.debug("Running: git add -A")
        add_res = subprocess.run(
            ["git", "add", "-A"],
            cwd=resolved,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if add_res.returncode != 0:
            details = (add_res.stderr or add_res.stdout).strip()
            raise GitCommandError(f"`git add -A` failed:\n{details}")

    commit_cmd = ["git", "commit", "-m", clean_subject]
    if body.strip():
        commit_cmd.extend(["-m", body.strip()])

    logger.debug("Running: git commit -m <subject> ...")
    commit_res = subprocess.run(
        commit_cmd,
        cwd=resolved,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if commit_res.returncode != 0:
        details = (commit_res.stderr or commit_res.stdout).strip()
        raise GitCommandError(
            f"`git commit` failed:\n{details}",
            hint="Verify there are staged changes and that git user.name / user.email are configured.",
        )

    commit_out = (commit_res.stdout or commit_res.stderr).strip()
    if commit_out:
        outputs.append(commit_out)

    if push:
        logger.debug("Running: git push")
        push_res = subprocess.run(
            ["git", "push"],
            cwd=resolved,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if push_res.returncode != 0:
            details = (push_res.stderr or push_res.stdout).strip()
            raise GitCommandError(
                f"`git push` failed (your local commit succeeded):\n{details}",
                hint="Check remote upstream configuration or network/authentication settings.",
            )
        push_out = (push_res.stdout or push_res.stderr).strip()
        if push_out:
            outputs.append(push_out)

    return "\n".join(outputs)
