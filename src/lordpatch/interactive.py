"""Pure-stdlib interactive CLI for backup inspection, rollback, notes, and Git commits."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .errors import LordPatchError
from .logger import configure_console_encoding
from .patcher import (
    BackupInfo,
    build_git_commit_message,
    delete_backup,
    get_git_status_short,
    list_backups,
    rollback_backup,
    run_git_commit_and_push,
    update_backup_note,
)


def _colors_enabled() -> bool:
    """Return True only when stdout is an interactive TTY and NO_COLOR is unset."""
    if os.environ.get("NO_COLOR"):
        return False
    try:
        return bool(sys.stdout.isatty())
    except Exception:
        return False


def _style(text: str, code: str) -> str:
    """Apply an ANSI SGR style code when colors are enabled."""
    if not _colors_enabled():
        return text
    return f"\033[{code}m{text}\033[0m"


def _bold(text: str) -> str:
    return _style(text, "1")


def _dim(text: str) -> str:
    return _style(text, "2")


def _cyan(text: str) -> str:
    return _style(text, "36")


def _green(text: str) -> str:
    return _style(text, "32")


def _yellow(text: str) -> str:
    return _style(text, "33")


def _red(text: str) -> str:
    return _style(text, "31")


def _format_size(size_bytes: int) -> str:
    """Format byte size into a compact human-readable label."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.2f} MB"


def _truncate(text: str, max_len: int) -> str:
    """Collapse newlines and truncate long strings cleanly."""
    clean = " ".join(text.splitlines()).strip()
    if len(clean) <= max_len:
        return clean
    if max_len <= 3:
        return clean[:max_len]
    return clean[: max_len - 3].rstrip() + "..."


def _confirm(prompt_text: str, *, default: bool = False) -> bool:
    """Ask a safe [y/N] or [Y/n] confirmation question."""
    suffix = "[Y/n]" if default else "[y/N]"
    try:
        answer = input(f"{prompt_text} {suffix}: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    if not answer:
        return default
    return answer in {"y", "yes"}


def render_backups_table(backups: list[BackupInfo]) -> str:
    """Render stored backups newest-first as a clean, terminal-friendly table."""
    if not backups:
        return _dim("No rollback snapshots found in .patch_backups/.")

    newest_first = list(reversed(backups))
    headers = ("#", "Snapshot ID", "Created At", "Files", "Size", "Commit Message / Note")

    rows: list[tuple[str, str, str, str, str, str]] = []
    for idx, item in enumerate(newest_first, start=1):
        prefix = "[note] " if item.user_note else ""
        msg = _truncate(prefix + item.commit_message, 44)
        rows.append(
            (
                str(idx),
                item.snapshot_id,
                item.created_at,
                str(item.file_count),
                _format_size(item.size_bytes),
                msg,
            )
        )

    widths = [
        max(len(headers[col]), max(len(row[col]) for row in rows))
        for col in range(len(headers))
    ]

    def _fmt_row(values: tuple[str, ...]) -> str:
        return (
            f" {values[0]:>{widths[0]}} | "
            f"{values[1]:<{widths[1]}} | "
            f"{values[2]:<{widths[2]}} | "
            f"{values[3]:>{widths[3]}} | "
            f"{values[4]:>{widths[4]}} | "
            f"{values[5]}"
        )

    separator = (
        f"-{'-' * widths[0]}-+-"
        f"{'-' * widths[1]}-+-"
        f"{'-' * widths[2]}-+-"
        f"{'-' * widths[3]}-+-"
        f"{'-' * widths[4]}-+-"
        f"{'-' * widths[5]}"
    )

    lines = [_bold(_fmt_row(headers)), _dim(separator)]
    for row in rows:
        lines.append(_fmt_row(row))
    return "\n".join(lines)


def render_backup_details(backup: BackupInfo) -> str:
    """Render full metadata, operations, and affected file restore actions for one snapshot."""
    lines = [
        _bold(_cyan(f"=== Snapshot Details: {backup.snapshot_id} ===")),
        f"  Created At         : {backup.created_at}",
        f"  Patch File         : {backup.patch_file or '(not recorded)'}",
        f"  Patch Description  : {backup.description}",
        f"  User Note          : {backup.user_note or '(none)'}",
        f"  Effective Git Msg  : {_green(backup.commit_message)}",
        f"  Backup Size        : {_format_size(backup.size_bytes)} ({backup.file_count} file(s))",
        f"  Snapshot Path      : {backup.path}",
    ]

    if backup.operations:
        lines.append("")
        lines.append(_bold("  Recorded Operations:"))
        for op in backup.operations:
            lines.append(f"    {op}")

    lines.append("")
    lines.append(_bold("  Rollback Plan (Affected Files):"))
    if not backup.files:
        lines.append("    (no files recorded)")
    else:
        for rel_path in sorted(backup.files.keys()):
            existed = bool(backup.files[rel_path].get("existed"))
            tag = _yellow("[RESTORE ORIGINAL]") if existed else _red("[REMOVE CREATED]  ")
            lines.append(f"    {tag} {rel_path}")

    return "\n".join(lines)


def prompt_for_patch_note(default_description: str) -> str:
    """Prompt the user interactively for an optional patch note / Git commit message."""
    configure_console_encoding()
    print()
    print(_dim(f"Default patch description: {default_description}"))
    print(_cyan("Optional note / Git commit message (press Enter to use default):"))
    try:
        note = input("> ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""
    return note


def _parse_index_selection(expr: str, total: int) -> list[int]:
    """Parse '1', '2', '1-3', '1,3,5', or 'all' into unique 1-based indices."""
    cleaned = expr.strip().lower()
    if not cleaned:
        return [1]
    if cleaned == "all":
        return list(range(1, total + 1))

    selected: list[int] = []
    seen: set[int] = set()
    for token in cleaned.split(","):
        part = token.strip()
        if not part:
            continue
        if "-" in part:
            bounds = part.split("-", 1)
            if len(bounds) != 2 or not bounds[0].strip().isdigit() or not bounds[1].strip().isdigit():
                raise LordPatchError(f"Invalid range syntax: '{part}'. Use e.g. '1-3'.")
            start, end = int(bounds[0].strip()), int(bounds[1].strip())
            if start > end:
                start, end = end, start
            if start < 1 or end > total:
                raise LordPatchError(f"Selection '{part}' is out of range (1..{total}).")
            for num in range(start, end + 1):
                if num not in seen:
                    seen.add(num)
                    selected.append(num)
        elif part.isdigit():
            num = int(part)
            if num < 1 or num > total:
                raise LordPatchError(f"Selection #{num} is out of range (1..{total}).")
            if num not in seen:
                seen.add(num)
                selected.append(num)
        else:
            raise LordPatchError(f"Invalid selection token: '{part}'.")

    if not selected:
        raise LordPatchError("No snapshots selected.")
    return selected


def _pick_index(arg_text: str, total: int, prompt_label: str) -> int | None:
    """Resolve a 1-based snapshot number either from inline argument or interactive prompt."""
    raw = arg_text.strip()
    if not raw:
        try:
            raw = input(f"{prompt_label} [1..{total}, blank to cancel]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if not raw:
            return None

    if not raw.isdigit():
        raise LordPatchError(f"Expected a snapshot number (1..{total}), got '{raw}'.")
    idx = int(raw)
    if idx < 1 or idx > total:
        raise LordPatchError(f"Snapshot #{idx} is out of range (1..{total}).")
    return idx


def _handle_git_assistant(base_dir: Path, newest_first: list[BackupInfo]) -> None:
    """Interactive Git commit message generator & optional commit/push assistant."""
    total = len(newest_first)
    print()
    print(_bold(_cyan("--- Git Commit & Push Assistant ---")))
    print("Select snapshot(s): Enter for latest (#1), a number (e.g. 2), range (1-3), list (1,3), or 'all'.")
    try:
        sel_raw = input("Snapshots [1]: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return

    indices = _parse_index_selection(sel_raw, total)
    chosen = [newest_first[i - 1] for i in indices]
    subject, body = build_git_commit_message(chosen)

    print()
    print(_bold("Generated Commit Subject:"))
    print(f"  {_green(subject)}")
    try:
        override = input("Override subject (press Enter to keep): ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return
    if override:
        subject = override

    print()
    print(_bold("=== Git Commit Message Preview ==="))
    print(subject)
    if body.strip():
        print()
        print(body)
    print(_dim("=================================="))

    git_status = ""
    git_available = True
    try:
        git_status = get_git_status_short(base_dir)
    except LordPatchError as exc:
        git_available = False
        print(_yellow(f"Git status unavailable: {exc.format_diagnostic()}"))

    if git_available:
        print()
        print(_bold("Current `git status --short`:"))
        print(git_status if git_status else _dim("  (working tree clean)"))

    print()
    print("Choose Git action:")
    print("  (1) Print commit message only")
    print("  (2) Stage all (`git add -A`) & `git commit`")
    print("  (3) Stage all (`git add -A`), `git commit` & `git push`")
    print("  (0) Cancel")

    try:
        action = input("Action [1/2/3/0]: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return

    if action in {"", "0"}:
        print(_dim("Cancelled."))
        return
    if action == "1":
        print()
        print(subject)
        if body.strip():
            print()
            print(body)
        return
    if action not in {"2", "3"}:
        raise LordPatchError(f"Unknown Git action '{action}'. Choose 1, 2, 3, or 0.")

    if not git_available:
        raise LordPatchError("Cannot run Git commit/push because this directory is not a valid Git repository.")

    do_push = action == "3"
    confirm_label = (
        "Confirm `git add -A`, `git commit`, and `git push`?"
        if do_push
        else "Confirm `git add -A` and `git commit`?"
    )
    if not _confirm(_yellow(confirm_label), default=False):
        print(_dim("Git action aborted."))
        return

    output = run_git_commit_and_push(base_dir, subject, body, stage_all=True, push=do_push)
    print(_green("Git operation succeeded."))
    if output:
        print(output)


def run_backup_manager(base_dir: Path) -> int:
    """Launch the interactive backup, rollback, note editor, and Git assistant CLI."""
    configure_console_encoding()
    resolved = base_dir.resolve()

    if not sys.stdin.isatty():
        raise LordPatchError(
            "Interactive backup manager requires an interactive terminal (TTY).",
            hint="Use non-interactive flags instead: `lordpatch backups`, `lordpatch rollback --latest`, or `lordpatch git-msg`.",
        )

    while True:
        backups = list_backups(resolved)
        newest_first = list(reversed(backups))

        print()
        print(_bold(_cyan("lordpatch Backup & Rollback Manager")))
        print(_dim(f"Project root: {resolved}"))
        print()
        print(render_backups_table(backups))
        print()

        if not newest_first:
            print(_dim("Apply a patch first (`lordpatch apply patch.json`) to create snapshots."))
            return 0

        print(_bold("Commands:"))
        print("  <#> or i <#>  Inspect snapshot details & file list")
        print("  r [#]         Rollback selected snapshot")
        print("  n [#]         Edit / add note (Git commit description)")
        print("  g             Git Commit & Push assistant")
        print("  d [#]         Delete a backup snapshot")
        print("  q             Quit")
        print()

        try:
            raw_cmd = input("lordpatch> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0

        if not raw_cmd:
            continue

        parts = raw_cmd.split(None, 1)
        cmd = parts[0].lower()
        rest = parts[1] if len(parts) > 1 else ""

        try:
            if cmd in {"q", "quit", "exit"}:
                return 0

            if cmd.isdigit():
                idx = _pick_index(cmd, len(newest_first), "Inspect snapshot #")
                if idx is not None:
                    print()
                    print(render_backup_details(newest_first[idx - 1]))
                continue

            if cmd in {"i", "inspect", "show"}:
                idx = _pick_index(rest, len(newest_first), "Inspect snapshot #")
                if idx is not None:
                    print()
                    print(render_backup_details(newest_first[idx - 1]))
                continue

            if cmd in {"r", "rollback"}:
                idx = _pick_index(rest, len(newest_first), "Rollback snapshot #")
                if idx is None:
                    continue
                target = newest_first[idx - 1]
                print()
                print(render_backup_details(target))
                if idx > 1:
                    newer_count = idx - 1
                    print()
                    print(
                        _yellow(
                            f"WARNING: {newer_count} newer snapshot(s) were applied after '{target.snapshot_id}'. "
                            "Rolling back an older snapshot will overwrite affected files without reverting unrelated newer snapshots."
                        )
                    )
                keep = _confirm("Keep backup snapshot after rollback?", default=False)
                if not _confirm(_red(f"Confirm rollback of '{target.snapshot_id}'?"), default=False):
                    print(_dim("Rollback cancelled."))
                    continue
                restored = rollback_backup(resolved, snapshot_id=target.snapshot_id, keep_backup=keep)
                print(
                    _green(
                        f"Rollback complete: reverted '{restored.snapshot_id}' ({restored.commit_message})."
                    )
                )
                continue

            if cmd in {"n", "note", "edit"}:
                idx = _pick_index(rest, len(newest_first), "Edit note for snapshot #")
                if idx is None:
                    continue
                target = newest_first[idx - 1]
                print(f"Current patch description: {target.description}")
                print(f"Current user note        : {target.user_note or '(none)'}")
                try:
                    new_note = input("New note / Git commit message (blank to clear note & use patch description): ")
                except (EOFError, KeyboardInterrupt):
                    print()
                    continue
                updated = update_backup_note(resolved, target.snapshot_id, new_note)
                print(_green(f"Updated snapshot '{updated.snapshot_id}' -> {updated.commit_message}"))
                continue

            if cmd in {"g", "git"}:
                _handle_git_assistant(resolved, newest_first)
                continue

            if cmd in {"d", "del", "delete"}:
                idx = _pick_index(rest, len(newest_first), "Delete snapshot #")
                if idx is None:
                    continue
                target = newest_first[idx - 1]
                if not _confirm(
                    _red(f"Permanently delete backup '{target.snapshot_id}' ({target.commit_message})?"),
                    default=False,
                ):
                    print(_dim("Deletion cancelled."))
                    continue
                deleted = delete_backup(resolved, target.snapshot_id)
                print(_green(f"Deleted backup snapshot '{deleted.snapshot_id}'."))
                continue

            print(_yellow(f"Unknown command '{raw_cmd}'. Use <#>, i, r, n, g, d, or q."))
        except LordPatchError as exc:
            print(_red(f"Error: {exc.format_diagnostic()}"))
