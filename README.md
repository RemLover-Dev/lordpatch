# Complete Guide to `lordpatch` (v1.0.0)

`lordpatch` is a standalone command-line tool built exclusively with the Python 3.10+ standard library (zero external dependencies) to streamline AI-assisted development workflows across your projects:

1. **Clean, Safe Project Dumps (`dump`)**: Aggregates your directory tree and source code into `royalDump.txt` by default (or automatically splits into up to 8 parts for larger repositories), automatically excluding generated directories (including `*.egg-info`), filtering minified assets (`.min.js`/`.min.css`), and protecting `.env` secrets.
2. **Atomic Patching with Notes (`apply`)**: Validates all changes completely in memory before touching disk, preserves line endings (`CRLF`/`LF`) and UTF-8 BOM, creates automatic rollback snapshots, and records a custom note for every patch.
3. **Interactive Backup & Rollback Manager (`rollback` / `ui` / `backups -i`)**: View all snapshots in a clean table, inspect affected files, edit snapshot notes, delete old snapshots, or safely roll back with warnings when newer snapshots exist.
4. **Git Commit & Push Assistant (`git-msg` / `git`)**: Builds structured Git commit messages from one or more saved backup notes and optionally runs `git commit` and `git push` after showing a preview and asking for explicit confirmation.

---

## Installation & Setup

### 1. Installing `lordpatch`

**Prerequisite:** **Python 3.10 or newer** (no third-party packages required).

```bash
# Clone the repository and enter the project directory
git clone https://github.com/RemLover-Dev/lordpatch.git
cd lordpatch

# Install lordpatch
pip install -e .

# Verify installation
lordpatch --version
```

> **Note:** Whenever needed (or if Python's `Scripts` directory is not in your system `PATH`), you can always invoke `python -m lordpatch ...` instead of calling `lordpatch` directly.

### 2. Setting Up the AI Skills (`skills/`)

To make your AI assistant work seamlessly and accurately with `lordpatch`, two ready-to-use skill files are included in the `skills/` directory of this repository:

* **`skills/royalblueprint`**: Analyzes project dump files, designs the technical architecture for your changes, and generates complete, self-contained implementation prompts (single-part or multi-part) for `royalpatch`.
* **`skills/royalpatch`**: Takes an implementation prompt and project dump file(s) and produces a ready-to-download, schema-valid `patch.json` file (instead of pasting raw code blocks in chat).

**How to activate the skills:**
1. Take both **`royalblueprint`** and **`royalpatch`** from the `skills/` directory and send them **separately** to your AI assistant (such as Gemini or any tool that supports custom Skills).
2. With each file, ask your AI assistant to **save it as a separate skill**, for example:
   > "Please save this file as a separate skill for me."
3. Once both skills are saved, you can invoke them directly in any chat using `@royalblueprint` and `@royalpatch`.

---

## CLI Reference

### 1. Generate a Project Dump (`lordpatch dump`)

Collects your project directory structure and source files into `royalDump.txt` by default.

```bash
lordpatch dump [OPTIONS]
```

| Flag | Default | Description |
| --- | --- | --- |
| `--root PATH` | Current directory | Target project root directory |
| `-o`, `--output FILE` | `royalDump.txt` | Output dump filename or path |
| `--max-kb N` | `150` | Maximum allowed size per individual file (in KB) |
| `--max-part-kb N` | `120` | Target max size per dump file before auto-splitting; `0` disables splitting |
| `--max-parts N` | `8` | Hard maximum number of split dump files |
| `--tree-only` | Off | Outputs a lightweight file containing only `PROJECT STRUCTURE` (no file contents) for two-stage discovery |
| `--include-path REL_PATH` | — | Restricts `FILE CONTENTS` to specific relative file paths or directory prefixes while keeping the full project tree (repeatable) |
| `--exclude-dir NAME` | — | Additional directory name to exclude at all levels (repeatable) |
| `--exclude-path REL_PATH` | — | Specific relative path to exclude (repeatable) |
| `-v`, `--verbose` | Off | Shows detailed debug logs of skipped directories and files |

> **Auto-Splitting & Dump Integrity:** If the output exceeds `--max-part-kb` (default `120 KB`), `lordpatch` splits it into `royalDump_part1.txt` through `royalDump_partN.txt` (never more than 8 files) without cutting any individual source file in half. Part 1 includes a complete `PART MAP`, and every file ends with an integrity footer (`--- END OF DUMP PART k/N ---`, or `--- END OF DUMP ---` for single-file dumps). Stale dump files and minified assets (`.min.js`/`.min.css`) are cleaned up and filtered automatically. For very large repositories, start with `--tree-only` and send the tree to `@royalblueprint` to get an exact `--include-path` command.

**Examples:**

```bash
lordpatch dump
lordpatch dump -v
lordpatch dump --tree-only
lordpatch dump --max-part-kb 150 --max-parts 8
lordpatch dump --include-path src/lordpatch/dumper.py -o royalDump_missing.txt
lordpatch dump --exclude-dir public --max-kb 100 -o customDump.txt
```

---

### 2. Apply a Patch & Record Notes (`lordpatch apply`)

Supports `patch.json` (recommended) as well as unified `.patch` / `.diff` files (via `git apply`).

```bash
lordpatch apply [PATCH_FILE] [OPTIONS]
```

| Argument / Flag | Default | Description |
| --- | --- | --- |
| `PATCH_FILE` | `patch.json` | Path to the patch file |
| `--root PATH` | Current directory | Target project root directory |
| `--dry-run` | Off | Validates all operations without modifying any files on disk |
| `--no-backup` | Off | Skips creating a rollback snapshot in `.patch_backups/` |
| `-m`, `--message TEXT` | — | Custom note / Git commit message saved in snapshot metadata |
| `-y`, `--no-prompt` | Off | Skips the interactive note prompt when `-m` is omitted |
| `-v`, `--verbose` | Off | Enables verbose debug logging |

> When running `lordpatch apply patch.json` in an interactive terminal (without `-m`), `lordpatch` prompts you to enter an optional custom note / Git commit message, or simply press `Enter` to reuse the patch's default `description`.

**Examples:**

```bash
lordpatch apply patch.json --dry-run
lordpatch apply patch.json
lordpatch apply patch.json -m "fix: timeline laser sync and mobile alignment"
lordpatch apply patch.json -y
```

---

### 3. Interactive Backup & Rollback CLI (`ui` / `rollback` / `backups`)

Any of the following commands opens the interactive backup manager in your terminal:

```bash
lordpatch rollback
lordpatch ui
lordpatch backups -i
```

Commands available inside the interactive shell (`lordpatch>`):
* **`<#>` or `i <#>`**: Inspect full snapshot details, including timestamp, patch filename, user note, effective Git commit message, recorded operations, and the per-file rollback plan (`[RESTORE ORIGINAL]` or `[REMOVE CREATED]`).
* **`r [#]`**: Roll back the selected snapshot (with a warning if newer snapshots exist, an option to keep or remove the backup folder, and an explicit `y/N` confirmation).
* **`n [#]`**: Edit or add a custom note / Git commit message on an existing snapshot.
* **`g`**: Launch the interactive Git assistant to build a commit message from one or more snapshots (`1`, `1-3`, `1,3`, or `all`) and optionally run `git commit` and `git push`.
* **`d [#]`**: Permanently delete a specific backup snapshot after explicit confirmation.
* **`q`**: Quit.

Non-interactive commands for scripts and quick usage:

```bash
# Display the backups table
lordpatch backups

# Inspect a specific snapshot (full ID or unique prefix)
lordpatch backups --detail 20261204

# Output stored backups as JSON
lordpatch backups --json

# Directly roll back the latest or a specific snapshot (optionally keeping the backup folder)
lordpatch rollback --latest
lordpatch rollback --id 20261204 --keep
```

---

### 4. Generate Git Commit Messages & Push (`lordpatch git-msg`)

```bash
lordpatch git-msg [OPTIONS]
```

| Flag | Default | Description |
| --- | --- | --- |
| `--root PATH` | Current directory | Target Git repository root |
| `--id ID` | — | Build a commit message for a single specific snapshot ID (or prefix) |
| `--last N` | `1` | Combine notes from the last `N` snapshots |
| `--all` | Off | Combine all stored snapshots |
| `--commit` | Off | Displays `git status`, asks for confirmation, then runs `git add -A` and `git commit` |
| `--push` | Off | Implies `--commit` and also runs `git push` after confirmation |
| `-y`, `--yes` | Off | Skips interactive confirmation for non-interactive execution |

**Examples:**

```bash
# Preview the commit message for the latest patch only
lordpatch git-msg

# Combine the last 3 patches and commit after confirmation
lordpatch git-msg --last 3 --commit

# Combine all stored patches and run commit + push after confirmation
lordpatch git-msg --all --push
```

---

## Recommended `.gitignore` Entries

To prevent dump files, temporary patches, and local backup snapshots from being committed to your repositories, add these lines to your `.gitignore`:

```gitignore
royalDump.txt
royalDump_part*.txt
royalDump_missing.txt
patch.json
changes.patch
.patch_backups/
```

---

## Daily Workflow (From Dump to Git Push)

The standard end-to-end workflow with `lordpatch` and the `@royalblueprint` / `@royalpatch` skills follows these steps:

1. **Generate a project dump (`lordpatch dump`)**:
   Run `lordpatch dump` in your project root to produce `royalDump.txt` (or `royalDump_part1.txt` through `royalDump_partN.txt` for larger projects).
   *(For very large repositories, you can start with `lordpatch dump --tree-only`.)*

2. **Analyze and design the plan with `@royalblueprint`**:
   Attach your dump file(s) along with a clear description of the bug, refactor, or new feature, and invoke `@royalblueprint`.
   The skill audits your codebase and generates a self-contained implementation prompt for `@royalpatch` instead of scattering code snippets in chat. If the change is large, it splits the plan into sequential numbered prompts (`Part 1/N` through `Part N/N`) with zero omissions.

3. **Generate `patch.json` with `@royalpatch`**:
   Send the prompt from the previous step together with the same dump file(s) to `@royalpatch`.
   It places 100% of the changes inside a verified, downloadable `patch.json` file and gives you a clear, plain-language summary of what changed and what to review.
   *(For small, straightforward edits, you can also go straight to `@royalpatch`.)*

4. **Save and dry-run with `lordpatch` (`--dry-run`)**:
   Place `patch.json` in your project root and validate it safely without touching any files:
   ```bash
   lordpatch apply patch.json --dry-run
   ```

5. **Apply atomically and save a note (`lordpatch apply`)**:
   Once the dry-run passes, apply the patch:
   ```bash
   lordpatch apply patch.json
   ```
   `lordpatch` creates a full rollback snapshot in `.patch_backups/`, writes all changes atomically to disk, and prompts for an optional note / Git commit message (press `Enter` to keep the default patch description, or pass `-m "feat: ..."` directly).

6. **Verify your project and roll back if needed (`lordpatch ui`)**:
   Run your build, tests, or app and go through the review checklist. If anything looks wrong, run `lordpatch ui` (or `lordpatch rollback --latest`) to instantly restore the previous state.

7. **Continue through multi-part plans (`Part k/N`)**:
   If `@royalblueprint` split the work into multiple parts, apply `Part 1`, run `lordpatch dump` again whenever the next part modifies files touched by earlier parts, and send `Part 2` with the fresh dump to `@royalpatch`. Repeat until all parts are applied.

8. **Commit and push to Git (`lordpatch git-msg`)**:
   Once everything is verified, generate a structured commit message from your saved snapshot notes and commit/push after explicit confirmation:
   ```bash
   # For the latest patch
   lordpatch git-msg --commit --push

   # Or combine multiple consecutive patches (e.g., a 3-part change)
   lordpatch git-msg --last 3 --commit --push
   ```

---

## Edge Cases, Common Issues & Solutions

### 1. The AI reports a missing or truncated dump part
When a single text attachment is too large, some chat interfaces truncate the end of the file before the model sees the `--- END OF DUMP PART k/N ---` integrity footer.
* **If the truncated files are unrelated to your task:** `@royalblueprint` and `@royalpatch` check the `PART MAP`, confirm those files are not needed, and continue without stalling.
* **If the truncated files are required:** The AI outputs a ready-to-run command so you can send just the missing files in one lightweight attachment:
  ```bash
  lordpatch dump --include-path path/to/file1 --include-path path/to/file2 -o royalDump_missing.txt
  ```
* **Preventing repeat truncation:** If your chat platform still truncates `120 KB` files, lower the part size threshold (for example, `lordpatch dump --max-part-kb 80`).

### 2. The project is very large and hits the 8-part cap (`WARN`)
`lordpatch` never generates more than 8 files. If the repository exceeds `8 × --max-part-kb`, it balances all files across 8 parts and prints the top 5 largest files in the terminal.
* **Solution 1 (Exclude noisy paths):** Exclude large non-essential directories or files (such as static data, heavy test fixtures, or generated outputs):
  ```bash
  lordpatch dump --exclude-dir tests --exclude-path assets/data
  ```
* **Solution 2 (Two-stage discovery with `--tree-only` — best for large codebases):**
  1. Run `lordpatch dump --tree-only`.
  2. Send the lightweight tree file and your goal to `@royalblueprint` so it identifies the exact files needed and gives you a focused `lordpatch dump --include-path ...` command.
  3. Run that command to create a small, focused, 100% complete dump containing only the relevant files.

### 3. Chat upload limit when attaching many parts in a single message
If your dump has 6 to 8 parts and attaching all of them in one message triggers upload limits or truncation:
* In message 1, attach Parts 1–4 and tell the AI: "Read these parts and wait for the remaining parts."
* In message 2, attach Parts 5–8 along with your main request (`@royalblueprint` or `@royalpatch`).

### 4. An important file was skipped due to size (`[SKIPPED - file too large ...]`)
By default, individual files larger than `150 KB` are skipped to keep dumps manageable.
* **Solution:** Raise `--max-kb` or dump just that specific file separately:
  ```bash
  lordpatch dump --include-path path/to/large_file.ts --max-kb 350 -o royalDump_missing.txt
  ```

### 5. `Target snippet not found` or `Ambiguous match` during `lordpatch apply`
This usually happens if files were edited manually after taking the dump (stale dump) or if indentation (`spaces` vs `tabs`) in a `find` block does not match verbatim.
* **Important:** Because `lordpatch` stages every change in memory first, **no files on disk are partially modified.**
* **Solution:** Run `lordpatch dump` again to refresh your dump, then send the fresh dump and the error message back to `@royalpatch` for a clean `patch.json`.

### 6. `File already exists` or `File does not exist` during multi-part (`Part k/N`) runs
If `Part 1` created or modified files and you did not regenerate the dump before running `Part 2`, `@royalpatch` is still looking at the old state of the repository.
* **Solution:** After applying any part that creates, renames, deletes, or edits files needed by later parts, run `lordpatch dump` again and attach the updated dump with the next part's prompt.

### 7. `.env` files and binary / non-UTF-8 files
* For security, all `.env` and `.env.*` files (except `.env.example` and `.env.template`) are automatically skipped so secrets and API keys are never exposed to an AI.
* `patch.json` only operates on UTF-8 text files; images, fonts, and other binary assets must be added or replaced manually.

### 8. Rolling back an older snapshot when newer snapshots exist
If you roll back a snapshot other than the latest one in `lordpatch ui`, the tool warns you because rolling back an older snapshot only restores the files recorded in that snapshot without reverting unrelated changes from newer patches.
* **Solution:** For a clean multi-step undo, roll back snapshots in **newest-to-oldest** order, and use `i <#>` beforehand to inspect each snapshot's exact file restoration plan.

### 9. Git errors when running `lordpatch git-msg --commit --push`
* **Missing Git or non-Git directory:** Ensure `git` is installed and available in your `PATH`, that the project folder has been initialized (`git init`), and that `git config user.name` and `user.email` are configured.
* **`git push` failure:** If the local commit succeeded but `git push` failed (for example, no upstream branch configured or a network/auth issue), your local commit is safe—just push and set the upstream branch once:
  ```bash
  git push -u origin main
  ```

### 10. `lordpatch` command not recognized in the terminal
If your terminal cannot find `lordpatch` after running `pip install -e .`:
* Close and reopen your terminal window.
* If it still isn't found, either run commands via `python -m lordpatch ...` or add Python's `Scripts` directory to your system `PATH`.
