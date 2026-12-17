"""Project tree and source code aggregator for AI context handoff."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .config import DumpConfig
from .errors import DumpError
from .logger import get_logger

FileBlock = tuple[str, str, int]  # (rel_path, formatted_block_text, utf8_byte_length)


@dataclass(frozen=True)
class DumpStats:
    """Summary metrics produced after generating a project dump."""

    output_path: Path
    included_files: int
    skipped_large_files: int
    skipped_unreadable_files: int
    skipped_secret_files: int
    total_size_bytes: int
    output_paths: tuple[Path, ...] = ()
    part_count: int = 1
    capped_at_max_parts: bool = False
    largest_files: tuple[tuple[str, int], ...] = ()
    tree_only: bool = False


def _normalize_rel_filter(raw_path: str) -> str:
    """Normalize a user-supplied relative path/prefix to clean POSIX form."""
    normalized = raw_path.strip().replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized.strip("/")


def _matches_rel_prefix(rel_path: str, prefixes: set[str]) -> bool:
    """Return True if `rel_path` equals or is nested under any normalized prefix."""
    if rel_path in prefixes:
        return True
    return any(rel_path.startswith(f"{prefix}/") for prefix in prefixes)


def _pack_blocks(
    blocks: list[FileBlock],
    limit: int,
    part1_overhead: int,
    other_overhead: int,
) -> list[list[FileBlock]]:
    """Pack file blocks contiguously without splitting any individual file."""
    chunks: list[list[FileBlock]] = []
    current_chunk: list[FileBlock] = []
    current_bytes = part1_overhead

    for block in blocks:
        byte_len = block[2]
        sep = 1 if current_chunk else 0
        if not current_chunk:
            current_chunk.append(block)
            current_bytes += byte_len
        elif current_bytes + sep + byte_len <= limit:
            current_chunk.append(block)
            current_bytes += sep + byte_len
        else:
            chunks.append(current_chunk)
            current_chunk = [block]
            current_bytes = other_overhead + byte_len

    if current_chunk:
        chunks.append(current_chunk)

    return chunks


class ProjectDumper:
    """Walks a project root and writes a structured tree + source dump."""

    def __init__(self, root_dir: Path, config: DumpConfig | None = None) -> None:
        self.root_dir = root_dir.resolve()
        self.config = config or DumpConfig()
        self.logger = get_logger()

    def _is_secret_env_file(self, filename: str) -> bool:
        """Block real .env files while allowing safe templates like .env.example."""
        if filename in self.config.allowed_exact_names:
            return False
        return filename == ".env" or filename.startswith(".env.")

    @staticmethod
    def _part_filename_spec(output_path: Path) -> tuple[str, str, re.Pattern[str], re.Pattern[str]]:
        """Return (stem, suffix, target_part_regex, default_part_regex)."""
        stem = output_path.stem
        suffix = output_path.suffix or ".txt"
        part_pattern = re.compile(rf"^{re.escape(stem)}_part\d+{re.escape(suffix)}$")
        default_part_pattern = re.compile(r"^royalDump_part\d+\.txt$")
        return stem, suffix, part_pattern, default_part_pattern

    @staticmethod
    def _is_generated_dump_file(
        filename: str,
        output_name: str,
        part_pattern: re.Pattern[str],
        default_part_pattern: re.Pattern[str],
    ) -> bool:
        """Return True if `filename` is a generated dump, part dump, or recovery dump."""
        if filename == output_name or filename == "royalDump_missing.txt":
            return True
        return bool(part_pattern.match(filename) or default_part_pattern.match(filename))

    def _cleanup_stale_dumps(
        self,
        output_path: Path,
        part_pattern: re.Pattern[str],
        *,
        remove_single_output: bool,
    ) -> None:
        """Remove stale part dumps (and stale unsplit dump when switching to multi-part)."""
        parent_dir = output_path.parent
        if not parent_dir.exists():
            return

        try:
            for entry in parent_dir.iterdir():
                if entry.is_file() and part_pattern.match(entry.name):
                    entry.unlink()
                    self.logger.debug("Removed stale dump part: %s", entry.name)
            if remove_single_output and output_path.exists() and output_path.is_file():
                output_path.unlink()
                self.logger.debug("Removed stale single dump: %s", output_path.name)
        except OSError as exc:
            raise DumpError(
                f"Failed to clean up stale dump files in '{parent_dir}': {exc}",
                hint="Close any program locking previous dump files and verify directory write permissions.",
            ) from exc

    def _partition_blocks(
        self,
        file_blocks: list[FileBlock],
        tree_text: str,
        max_part_bytes: int,
        max_parts: int,
    ) -> tuple[list[list[FileBlock]], bool]:
        """Partition blocks into 1..max_parts contiguous chunks, balancing when capped."""
        part_map_estimate = (
            sum(len(f"  - {rel_path}\n".encode("utf-8")) for rel_path, _, _ in file_blocks)
            + max_parts * 40
            + 64
        )
        header_estimate = 260
        footer_estimate = 48
        part1_overhead = (
            header_estimate
            + len(f"PROJECT STRUCTURE:\n==================\n{tree_text}\n\n".encode("utf-8"))
            + part_map_estimate
            + 64
            + footer_estimate
        )
        other_overhead = header_estimate + 64 + footer_estimate

        chunks = _pack_blocks(file_blocks, max_part_bytes, part1_overhead, other_overhead)
        if len(chunks) <= max_parts:
            return chunks, False

        lo = max_part_bytes + 1
        hi = part1_overhead + sum(block[2] + 1 for block in file_blocks)
        while lo < hi:
            mid = (lo + hi) // 2
            candidate = _pack_blocks(file_blocks, mid, part1_overhead, other_overhead)
            if len(candidate) <= max_parts:
                hi = mid
            else:
                lo = mid + 1

        balanced_chunks = _pack_blocks(file_blocks, lo, part1_overhead, other_overhead)
        return balanced_chunks, True

    def generate(self) -> DumpStats:
        """Scan the project directory and write single or multi-part dump file(s)."""
        if not self.root_dir.exists() or not self.root_dir.is_dir():
            raise DumpError(
                f"Project root directory does not exist or is not a directory: '{self.root_dir}'"
            )

        output_path = Path(self.config.output_filename)
        if not output_path.is_absolute():
            output_path = (self.root_dir / output_path).resolve()

        output_name = output_path.name
        stem, suffix, part_pattern, default_part_pattern = self._part_filename_spec(output_path)

        ignored_rel_paths = {
            norm for p in self.config.ignored_rel_paths if (norm := _normalize_rel_filter(p))
        }
        include_rel_paths = {
            norm for p in self.config.include_rel_paths if (norm := _normalize_rel_filter(p))
        }
        ignored_suffixes = tuple(
            sfx.lower() for sfx in self.config.ignored_suffixes if sfx
        )

        tree_lines: list[str] = []
        file_blocks: list[FileBlock] = []
        included_file_sizes: list[tuple[str, int]] = []

        included_count = 0
        skipped_large = 0
        skipped_unreadable = 0
        skipped_secret = 0

        self.logger.info("Scanning project root: %s", self.root_dir)

        def _on_walk_error(err: OSError) -> None:
            self.logger.warning("Cannot access directory during scan: %s", err)

        for root, dirs, files in os.walk(self.root_dir, onerror=_on_walk_error):
            rel_root = os.path.relpath(root, self.root_dir)
            rel_root_posix = "." if rel_root == "." else rel_root.replace(os.sep, "/")

            # Filter subdirectories in-place so os.walk skips ignored branches
            kept_dirs: list[str] = []
            for dirname in sorted(dirs):
                if dirname in self.config.ignored_dirs:
                    self.logger.debug("Skipping ignored directory: %s/%s", rel_root_posix, dirname)
                    continue
                if dirname.endswith(".egg-info"):
                    self.logger.debug("Skipping egg-info directory: %s/%s", rel_root_posix, dirname)
                    continue
                if dirname.startswith(".") and dirname not in self.config.allowed_dot_dirs:
                    self.logger.debug("Skipping hidden directory: %s/%s", rel_root_posix, dirname)
                    continue

                rel_child = dirname if rel_root_posix == "." else f"{rel_root_posix}/{dirname}"
                if _matches_rel_prefix(rel_child, ignored_rel_paths):
                    self.logger.debug("Skipping excluded relative path: %s", rel_child)
                    continue
                kept_dirs.append(dirname)

            dirs[:] = kept_dirs
            files.sort()

            level = 0 if rel_root == "." else rel_root.count(os.sep) + 1
            indent = "    " * level
            folder_name = self.root_dir.name if rel_root == "." else os.path.basename(root)
            tree_lines.append(f"{indent}[DIR] {folder_name}/")

            subindent = "    " * (level + 1)
            for filename in files:
                if self._is_secret_env_file(filename):
                    skipped_secret += 1
                    self.logger.debug(
                        "Skipping sensitive env file: %s/%s", rel_root_posix, filename
                    )
                    continue

                if self._is_generated_dump_file(
                    filename, output_name, part_pattern, default_part_pattern
                ) or filename in self.config.ignored_files:
                    self.logger.debug("Skipping ignored file: %s/%s", rel_root_posix, filename)
                    continue

                if ignored_suffixes and filename.lower().endswith(ignored_suffixes):
                    self.logger.debug(
                        "Skipping ignored suffix file: %s/%s", rel_root_posix, filename
                    )
                    continue

                rel_file = filename if rel_root_posix == "." else f"{rel_root_posix}/{filename}"
                if ignored_rel_paths and _matches_rel_prefix(rel_file, ignored_rel_paths):
                    self.logger.debug("Skipping excluded relative file: %s", rel_file)
                    continue

                tree_lines.append(f"{subindent}{filename}")

                if self.config.tree_only:
                    continue

                if include_rel_paths and not _matches_rel_prefix(rel_file, include_rel_paths):
                    continue

                ext = os.path.splitext(filename)[1].lower()
                if (
                    ext not in self.config.valid_extensions
                    and filename not in self.config.allowed_exact_names
                ):
                    continue

                filepath = Path(root) / filename
                rel_path = filepath.relative_to(self.root_dir).as_posix()

                try:
                    file_size = filepath.stat().st_size
                except OSError as exc:
                    skipped_unreadable += 1
                    self.logger.warning("Failed to stat file '%s': %s", rel_path, exc)
                    block_text = f"\n=== {rel_path} ===\n[SKIPPED - stat error: {exc}]"
                    file_blocks.append((rel_path, block_text, len(block_text.encode("utf-8"))))
                    continue

                if file_size > self.config.max_file_size_bytes:
                    skipped_large += 1
                    limit_kb = self.config.max_file_size_bytes // 1024
                    self.logger.warning(
                        "Skipping oversized file '%s' (%d KB > %d KB limit)",
                        rel_path,
                        file_size // 1024,
                        limit_kb,
                    )
                    block_text = (
                        f"\n=== {rel_path} ===\n"
                        f"[SKIPPED - file too large ({file_size // 1024} KB > {limit_kb} KB)]"
                    )
                    file_blocks.append((rel_path, block_text, len(block_text.encode("utf-8"))))
                    continue

                try:
                    text = filepath.read_text(encoding="utf-8")
                    body = text.rstrip()
                    block_text = f"\n=== {rel_path} ===\n{body}"
                    file_blocks.append((rel_path, block_text, len(block_text.encode("utf-8"))))
                    included_file_sizes.append((rel_path, file_size))
                    included_count += 1
                except UnicodeDecodeError:
                    skipped_unreadable += 1
                    self.logger.warning(
                        "Skipping non-UTF-8 or binary file: '%s'", rel_path
                    )
                    block_text = f"\n=== {rel_path} ===\n[SKIPPED - binary or non-UTF-8 file]"
                    file_blocks.append((rel_path, block_text, len(block_text.encode("utf-8"))))
                except OSError as exc:
                    skipped_unreadable += 1
                    self.logger.warning("Failed to read file '%s': %s", rel_path, exc)
                    block_text = f"\n=== {rel_path} ===\n[SKIPPED - read error: {exc}]"
                    file_blocks.append((rel_path, block_text, len(block_text.encode("utf-8"))))

        tree_text = "\n".join(tree_lines)

        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise DumpError(
                f"Failed to create output directory '{output_path.parent}': {exc}",
                hint="Verify write permissions for the target output directory.",
            ) from exc

        if self.config.tree_only:
            self._cleanup_stale_dumps(output_path, part_pattern, remove_single_output=False)
            tree_payload = (
                "DUMP MODE: TREE ONLY (no file contents included)\n"
                "TIP: Send this file to @royalblueprint to get a focused `lordpatch dump --include-path ...` command.\n"
                "==================\n"
                "PROJECT STRUCTURE:\n"
                "==================\n"
                f"{tree_text}\n\n"
                "--- END OF DUMP ---\n"
            )
            try:
                with output_path.open("w", encoding="utf-8", newline="\n") as out:
                    out.write(tree_payload)
            except OSError as exc:
                raise DumpError(
                    f"Failed to write tree-only dump file '{output_path}': {exc}",
                    hint="Verify write permissions and ensure the file is not locked by another program.",
                ) from exc

            total_bytes = output_path.stat().st_size
            return DumpStats(
                output_path=output_path,
                included_files=0,
                skipped_large_files=0,
                skipped_unreadable_files=0,
                skipped_secret_files=skipped_secret,
                total_size_bytes=total_bytes,
                output_paths=(output_path,),
                part_count=1,
                capped_at_max_parts=False,
                largest_files=(),
                tree_only=True,
            )

        largest_files = tuple(
            sorted(included_file_sizes, key=lambda item: (-item[1], item[0]))[:5]
        )

        contents_text = "\n".join(block_text for _, block_text, _ in file_blocks)
        single_payload = (
            "PROJECT STRUCTURE:\n==================\n"
            f"{tree_text}\n\n\n"
            "FILE CONTENTS:\n==================\n"
            f"{contents_text}\n\n"
            "--- END OF DUMP ---\n"
        )
        single_payload_bytes = len(single_payload.encode("utf-8"))

        max_parts = max(1, self.config.max_parts)
        max_part_bytes = self.config.max_part_size_bytes

        chunks: list[list[FileBlock]] = []
        capped_at_max_parts = False

        if (
            max_part_bytes > 0
            and max_parts > 1
            and single_payload_bytes > max_part_bytes
            and len(file_blocks) > 1
        ):
            chunks, capped_at_max_parts = self._partition_blocks(
                file_blocks, tree_text, max_part_bytes, max_parts
            )

        if len(chunks) <= 1:
            self._cleanup_stale_dumps(output_path, part_pattern, remove_single_output=False)
            try:
                with output_path.open("w", encoding="utf-8", newline="\n") as out:
                    out.write(single_payload)
            except OSError as exc:
                raise DumpError(
                    f"Failed to write dump file '{output_path}': {exc}",
                    hint="Verify write permissions and ensure the file is not locked by another program.",
                ) from exc

            total_bytes = output_path.stat().st_size
            return DumpStats(
                output_path=output_path,
                included_files=included_count,
                skipped_large_files=skipped_large,
                skipped_unreadable_files=skipped_unreadable,
                skipped_secret_files=skipped_secret,
                total_size_bytes=total_bytes,
                output_paths=(output_path,),
                part_count=1,
                capped_at_max_parts=False,
                largest_files=largest_files,
                tree_only=False,
            )

        part_count = len(chunks)
        self._cleanup_stale_dumps(output_path, part_pattern, remove_single_output=True)

        part_map_lines: list[str] = []
        for idx, part_chunk in enumerate(chunks, start=1):
            part_map_lines.append(f"Part {idx}/{part_count} ({len(part_chunk)} files):")
            for rel_path, _, _ in part_chunk:
                part_map_lines.append(f"  - {rel_path}")
        part_map_text = "\n".join(part_map_lines)

        written_paths: list[Path] = []
        total_bytes = 0

        for idx, part_chunk in enumerate(chunks, start=1):
            part_path = output_path.parent / f"{stem}_part{idx}{suffix}"
            header = (
                f"DUMP PART: {idx}/{part_count}\n"
                f"PART FILES: {len(part_chunk)} file(s)\n"
                "NOTE: Full PROJECT STRUCTURE and PART MAP are in Part 1. "
                f"Confirm footer `--- END OF DUMP PART {idx}/{part_count} ---` to verify completeness.\n"
                "==================\n"
            )
            sections: list[str] = [header]
            if idx == 1:
                sections.append(
                    "PROJECT STRUCTURE:\n==================\n"
                    f"{tree_text}\n\n"
                    "PART MAP:\n==================\n"
                    f"{part_map_text}\n\n"
                )
            chunk_contents = "\n".join(block_text for _, block_text, _ in part_chunk)
            sections.append(
                f"FILE CONTENTS (PART {idx}/{part_count}):\n==================\n"
                f"{chunk_contents}\n\n"
                f"--- END OF DUMP PART {idx}/{part_count} ---\n"
            )
            payload = "".join(sections)

            try:
                with part_path.open("w", encoding="utf-8", newline="\n") as out:
                    out.write(payload)
            except OSError as exc:
                raise DumpError(
                    f"Failed to write dump part file '{part_path}': {exc}",
                    hint="Verify write permissions and ensure the file is not locked by another program.",
                ) from exc

            written_paths.append(part_path)
            total_bytes += part_path.stat().st_size

        return DumpStats(
            output_path=written_paths[0],
            included_files=included_count,
            skipped_large_files=skipped_large,
            skipped_unreadable_files=skipped_unreadable,
            skipped_secret_files=skipped_secret,
            total_size_bytes=total_bytes,
            output_paths=tuple(written_paths),
            part_count=part_count,
            capped_at_max_parts=capped_at_max_parts,
            largest_files=largest_files,
            tree_only=False,
        )
