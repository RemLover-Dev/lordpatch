"""Default configuration models for project dumping and patch management."""

from __future__ import annotations

from dataclasses import dataclass, field


BACKUP_DIR_NAME = ".patch_backups"


def _default_ignored_dirs() -> set[str]:
    return {
        ".git",
        "__pycache__",
        "venv",
        ".venv",
        "env",
        "node_modules",
        "build",
        "dist",
        "target",
        ".next",
        ".nuxt",
        ".astro",
        ".idea",
        ".vscode",
        "thumb_cache",
        "user_wallpapers",
        "release-artifacts",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "coverage",
        BACKUP_DIR_NAME,
    }


def _default_allowed_dot_dirs() -> set[str]:
    return {
        ".github",
    }


def _default_ignored_rel_paths() -> set[str]:
    return {
        "src-tauri/gen",
        "src-tauri/icons",
    }


def _default_ignored_files() -> set[str]:
    return {
        "royalDump.txt",
        "Gemini_Dump.txt",
        "Gemini_Dump.py",
        "apply_patch.py",
        "patch.json",
        "changes.patch",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "Cargo.lock",
        "poetry.lock",
        ".env",
        ".env.local",
        ".env.development",
        ".env.production",
        ".env.test",
    }


def _default_allowed_exact_names() -> set[str]:
    return {
        ".gitignore",
        ".env.example",
        ".env.template",
        "Dockerfile",
        "Makefile",
    }


def _default_ignored_suffixes() -> set[str]:
    return {
        ".min.js",
        ".min.css",
    }


def _default_valid_extensions() -> set[str]:
    return {
        ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs",
        ".html", ".css", ".scss", ".astro", ".vue", ".svelte",
        ".json", ".yaml", ".yml", ".toml", ".xml", ".sql",
        ".rs", ".go", ".java", ".c", ".cpp", ".h", ".hpp", ".cs",
        ".sh", ".ps1", ".md", ".txt",
    }


@dataclass
class DumpConfig:
    """Controls which files and directories are collected in a project dump."""

    output_filename: str = "royalDump.txt"
    max_file_size_bytes: int = 150 * 1024  # 150 KB per file
    max_part_size_bytes: int = 120 * 1024  # 120 KB target per dump part (<= 0 disables splitting)
    max_parts: int = 8  # Hard upper bound on split part files
    tree_only: bool = False
    ignored_dirs: set[str] = field(default_factory=_default_ignored_dirs)
    allowed_dot_dirs: set[str] = field(default_factory=_default_allowed_dot_dirs)
    ignored_rel_paths: set[str] = field(default_factory=_default_ignored_rel_paths)
    include_rel_paths: set[str] = field(default_factory=set)
    ignored_files: set[str] = field(default_factory=_default_ignored_files)
    ignored_suffixes: set[str] = field(default_factory=_default_ignored_suffixes)
    allowed_exact_names: set[str] = field(default_factory=_default_allowed_exact_names)
    valid_extensions: set[str] = field(default_factory=_default_valid_extensions)