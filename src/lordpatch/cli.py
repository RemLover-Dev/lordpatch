"""Command-line interface for lordpatch."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .config import DumpConfig
from .dumper import ProjectDumper
from .errors import LordPatchError
from .interactive import (
    prompt_for_patch_note,
    render_backup_details,
    render_backups_table,
    run_backup_manager,
)
from .logger import configure_console_encoding, setup_logger
from .patcher import (
    BackupInfo,
    VirtualPatcher,
    apply_git_patch,
    build_git_commit_message,
    get_backup_by_id,
    get_git_status_short,
    list_backups,
    load_json_patch,
    rollback_backup,
    run_git_commit_and_push,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lordpatch",
        description="Generate clean royalDump.txt context dumps, apply atomic patches, manage backups, and prepare Git commits.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"lordpatch {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- dump ---
    dump_cmd = subparsers.add_parser(
        "dump",
        help="Aggregate project tree and source files into royalDump.txt.",
    )
    dump_cmd.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Project root directory (default: current working directory).",
    )
    dump_cmd.add_argument(
        "-o",
        "--output",
        default="royalDump.txt",
        help="Output dump file path (default: royalDump.txt).",
    )
    dump_cmd.add_argument(
        "--max-kb",
        type=int,
        default=150,
        help="Maximum size per file in KB before skipping (default: 150).",
    )
    dump_cmd.add_argument(
        "--max-part-kb",
        type=int,
        default=120,
        help="Target max size per dump file in KB before auto-splitting; 0 disables splitting (default: 120).",
    )
    dump_cmd.add_argument(
        "--max-parts",
        type=int,
        default=8,
        help="Hard maximum number of split dump files (default: 8).",
    )
    dump_cmd.add_argument(
        "--tree-only",
        action="store_true",
        help="Export only PROJECT STRUCTURE without file contents for fast two-stage discovery.",
    )
    dump_cmd.add_argument(
        "--include-path",
        action="append",
        default=[],
        help="Optional relative file path or directory prefix to include in FILE CONTENTS while keeping full PROJECT STRUCTURE (repeatable).",
    )
    dump_cmd.add_argument(
        "--exclude-dir",
        action="append",
        default=[],
        help="Additional directory name to exclude (repeatable).",
    )
    dump_cmd.add_argument(
        "--exclude-path",
        action="append",
        default=[],
        help="Additional relative path to exclude, e.g. 'assets/raw' (repeatable).",
    )
    dump_cmd.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose debug logging.",
    )

    # --- apply ---
    apply_cmd = subparsers.add_parser(
        "apply",
        help="Validate and atomically apply a patch.json or unified .patch/.diff file.",
    )
    apply_cmd.add_argument(
        "patch_file",
        nargs="?",
        default="patch.json",
        help="Path to the patch file (default: patch.json).",
    )
    apply_cmd.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Project root directory (default: current working directory).",
    )
    apply_cmd.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate patch operations without modifying any files on disk.",
    )
    apply_cmd.add_argument(
        "--no-backup",
        action="store_true",
        help="Skip creating a rollback snapshot in .patch_backups/.",
    )
    apply_cmd.add_argument(
        "-m",
        "--message",
        default=None,
        help="Custom note / Git commit message saved in backup metadata.",
    )
    apply_cmd.add_argument(
        "-y",
        "--no-prompt",
        action="store_true",
        help="Skip interactive note prompt when -m/--message is omitted.",
    )
    apply_cmd.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose debug logging.",
    )

    # --- backups ---
    backups_cmd = subparsers.add_parser(
        "backups",
        help="List, inspect, or interactively manage stored rollback snapshots.",
    )
    backups_cmd.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Project root directory (default: current working directory).",
    )
    backups_cmd.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help="Launch the interactive backup & rollback manager.",
    )
    backups_cmd.add_argument(
        "--detail",
        metavar="ID",
        default=None,
        help="Display detailed information for a specific snapshot ID (exact or prefix).",
    )
    backups_cmd.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Output stored backups as machine-readable JSON.",
    )
    backups_cmd.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose debug logging.",
    )

    # --- rollback ---
    rollback_cmd = subparsers.add_parser(
        "rollback",
        help="Restore files from a backup snapshot (opens interactive CLI by default in a TTY).",
    )
    rollback_cmd.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Project root directory (default: current working directory).",
    )
    rollback_cmd.add_argument(
        "--id",
        dest="snapshot_id",
        default=None,
        help="Specific snapshot ID (or unique prefix) to restore immediately.",
    )
    rollback_cmd.add_argument(
        "--latest",
        action="store_true",
        help="Immediately roll back the most recent snapshot without opening the interactive UI.",
    )
    rollback_cmd.add_argument(
        "--keep",
        action="store_true",
        help="Keep the backup snapshot directory after rollback.",
    )
    rollback_cmd.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help="Force opening the interactive backup manager.",
    )
    rollback_cmd.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose debug logging.",
    )

    # --- ui ---
    ui_cmd = subparsers.add_parser(
        "ui",
        aliases=["manager", "history"],
        help="Launch the interactive backup, rollback, note editor, and Git assistant CLI.",
    )
    ui_cmd.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Project root directory (default: current working directory).",
    )
    ui_cmd.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose debug logging.",
    )

    # --- git-msg ---
    git_cmd = subparsers.add_parser(
        "git-msg",
        aliases=["git"],
        help="Build a Git commit message from saved backup notes and optionally commit/push.",
    )
    git_cmd.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Project root directory (default: current working directory).",
    )
    git_cmd.add_argument(
        "--id",
        dest="snapshot_id",
        default=None,
        help="Generate message for a specific snapshot ID (or prefix).",
    )
    git_cmd.add_argument(
        "--last",
        type=int,
        default=1,
        help="Combine the last N snapshots (default: 1).",
    )
    git_cmd.add_argument(
        "--all",
        dest="use_all",
        action="store_true",
        help="Combine all stored backup snapshots.",
    )
    git_cmd.add_argument(
        "--commit",
        action="store_true",
        help="Stage all changes (`git add -A`) and run `git commit` after preview & confirmation.",
    )
    git_cmd.add_argument(
        "--push",
        action="store_true",
        help="Implies --commit and also runs `git push` after preview & confirmation.",
    )
    git_cmd.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Skip interactive confirmation prompt for --commit / --push.",
    )
    git_cmd.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose debug logging.",
    )

    return parser


def _handle_dump(args: argparse.Namespace) -> int:
    logger = setup_logger(verbose=args.verbose)
    max_parts = max(1, args.max_parts)
    max_part_bytes = 0 if args.max_part_kb <= 0 else args.max_part_kb * 1024

    config = DumpConfig(
        output_filename=args.output,
        max_file_size_bytes=max(1, args.max_kb) * 1024,
        max_part_size_bytes=max_part_bytes,
        max_parts=max_parts,
        tree_only=args.tree_only,
    )
    config.ignored_dirs.update(args.exclude_dir)
    config.ignored_rel_paths.update(args.exclude_path)
    config.include_rel_paths.update(args.include_path)

    dumper = ProjectDumper(args.root, config)
    stats = dumper.generate()

    if stats.tree_only:
        logger.info(
            "Tree-only dump written successfully: %s (%.1f KB)",
            stats.output_path,
            stats.total_size_bytes / 1024,
        )
    elif stats.part_count == 1:
        logger.info("Dump written successfully: %s", stats.output_path)
    else:
        logger.info("Dump split into %d part(s) (max %d):", stats.part_count, max_parts)
        for part_path in stats.output_paths:
            part_kb = part_path.stat().st_size / 1024
            logger.info("  - %s (%.1f KB)", part_path.name, part_kb)

    if stats.capped_at_max_parts:
        logger.warning(
            "Project exceeded %d x %d KB target; balanced across hard cap of %d part(s). "
            "Use --exclude-dir, --exclude-path, --include-path, or --tree-only for smaller parts.",
            max_parts,
            args.max_part_kb,
            max_parts,
        )

    if not stats.tree_only and (stats.part_count > 1 or args.verbose) and stats.largest_files:
        top_files = ", ".join(
            f"{rel} ({size / 1024:.1f} KB)" for rel, size in stats.largest_files
        )
        logger.info("Top largest files: %s", top_files)

    logger.info(
        "Summary: %d file(s) included | %.1f KB total | %d oversized | %d unreadable | %d secret env skipped",
        stats.included_files,
        stats.total_size_bytes / 1024,
        stats.skipped_large_files,
        stats.skipped_unreadable_files,
        stats.skipped_secret_files,
    )
    return 0


def _handle_apply(args: argparse.Namespace) -> int:
    logger = setup_logger(verbose=args.verbose)
    root_dir = args.root.resolve()

    patch_path = Path(args.patch_file)
    if not patch_path.is_absolute():
        patch_path = (root_dir / patch_path).resolve()

    if patch_path.suffix.lower() in {".patch", ".diff"}:
        apply_git_patch(root_dir, patch_path, dry_run=args.dry_run)
        if args.dry_run:
            logger.info("Dry-run passed: unified diff is clean and ready to apply.")
        else:
            logger.info("Unified diff applied successfully: %s", patch_path.name)
        return 0

    description, operations = load_json_patch(patch_path)
    patcher = VirtualPatcher(root_dir)
    summary = patcher.stage_operations(operations)

    logger.info("Patch: %s", description)
    for line in summary:
        logger.info("  %s", line)

    if args.dry_run:
        logger.info("Dry-run passed: all %d operation(s) validated; no files modified.", len(operations))
        return 0

    user_note = args.message if args.message is not None else ""
    if not args.no_backup and args.message is None and not args.no_prompt and sys.stdin.isatty():
        user_note = prompt_for_patch_note(description)

    backup_path = patcher.commit(
        description,
        create_backup=not args.no_backup,
        user_note=user_note,
        patch_file=patch_path.name,
        operations=summary,
    )
    effective_commit_msg = user_note.strip() or description

    logger.info("Applied %d operation(s) successfully.", len(operations))
    if backup_path is not None:
        logger.info("Backup saved: %s", backup_path.relative_to(root_dir))
        logger.info("Commit message: %s", effective_commit_msg)
        logger.info("Next steps: `lordpatch backups` | `lordpatch rollback` | `lordpatch git-msg`")
    return 0


def _backup_to_json_dict(item: BackupInfo) -> dict[str, object]:
    return {
        "snapshot_id": item.snapshot_id,
        "created_at": item.created_at,
        "description": item.description,
        "user_note": item.user_note,
        "commit_message": item.commit_message,
        "patch_file": item.patch_file,
        "operations": item.operations,
        "files": item.files,
        "file_count": item.file_count,
        "size_bytes": item.size_bytes,
        "path": str(item.path),
    }


def _handle_backups(args: argparse.Namespace) -> int:
    setup_logger(verbose=args.verbose)
    configure_console_encoding()

    if args.interactive:
        return run_backup_manager(args.root)

    if args.detail:
        item = get_backup_by_id(args.root, args.detail)
        print(render_backup_details(item))
        return 0

    backups = list_backups(args.root)
    if args.as_json:
        payload = [_backup_to_json_dict(item) for item in reversed(backups)]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(render_backups_table(backups))
    return 0


def _handle_rollback(args: argparse.Namespace) -> int:
    logger = setup_logger(verbose=args.verbose)

    use_direct = bool(args.snapshot_id or args.latest or (not sys.stdin.isatty() and not args.interactive))
    if not use_direct:
        return run_backup_manager(args.root)

    restored = rollback_backup(
        args.root,
        snapshot_id=args.snapshot_id,
        keep_backup=args.keep,
    )
    logger.info(
        "Rollback complete: reverted snapshot '%s' (%s).",
        restored.snapshot_id,
        restored.commit_message,
    )
    if args.keep:
        logger.info("Backup snapshot retained at: %s", restored.path)
    return 0


def _handle_ui(args: argparse.Namespace) -> int:
    setup_logger(verbose=args.verbose)
    return run_backup_manager(args.root)


def _handle_git_msg(args: argparse.Namespace) -> int:
    logger = setup_logger(verbose=args.verbose)
    configure_console_encoding()
    root_dir = args.root.resolve()

    backups = list_backups(root_dir)
    if not backups:
        logger.info("No backup snapshots found in .patch_backups/. Apply a patch first.")
        return 0

    if args.snapshot_id:
        selected = [get_backup_by_id(root_dir, args.snapshot_id)]
    elif args.use_all:
        selected = backups
    else:
        count = max(1, args.last)
        selected = backups[-count:]

    subject, body = build_git_commit_message(selected)

    print("=== Git Commit Message Preview ===")
    print(subject)
    if body.strip():
        print()
        print(body)
    print("==================================")

    do_push = bool(args.push)
    do_commit = bool(args.commit or do_push)
    if not do_commit:
        return 0

    status = get_git_status_short(root_dir)
    print()
    print("Current `git status --short`:")
    print(status if status else "  (working tree clean)")

    if not args.yes:
        if not sys.stdin.isatty():
            raise LordPatchError(
                "Confirmation required for --commit/--push in a non-interactive terminal.",
                hint="Re-run with `-y` / `--yes` to confirm non-interactively.",
            )
        prompt_text = (
            "Confirm `git add -A`, `git commit`, and `git push`? [y/N]: "
            if do_push
            else "Confirm `git add -A` and `git commit`? [y/N]: "
        )
        answer = input(prompt_text).strip().lower()
        if answer not in {"y", "yes"}:
            logger.info("Git commit/push cancelled by user.")
            return 0

    output = run_git_commit_and_push(root_dir, subject, body, stage_all=True, push=do_push)
    logger.info("Git %s completed successfully.", "commit & push" if do_push else "commit")
    if output:
        print(output)
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "dump":
            return _handle_dump(args)
        if args.command == "apply":
            return _handle_apply(args)
        if args.command == "backups":
            return _handle_backups(args)
        if args.command == "rollback":
            return _handle_rollback(args)
        if args.command in {"ui", "manager", "history"}:
            return _handle_ui(args)
        if args.command in {"git-msg", "git"}:
            return _handle_git_msg(args)
        parser.error(f"Unknown command: {args.command}")
        return 2
    except LordPatchError as exc:
        logger = setup_logger(verbose=getattr(args, "verbose", False))
        logger.error("Operation aborted (no partial writes committed):\n%s", exc.format_diagnostic())
        return 1
    except KeyboardInterrupt:
        print("\n[WARN ] Interrupted by user.")
        return 130
