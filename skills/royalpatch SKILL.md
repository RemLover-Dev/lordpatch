---
name: royalpatch
description: Generate schema-valid atomic patch.json files from a project context dump for the ctxpatch CLI tool instead of pasting modified source files in chat. ALWAYS use when the user writes @ctxpatch or ctxpatch, mentions ctx_dump or Gemini_Dump, attaches any consolidated project dump with PROJECT STRUCTURE or === path/to/file === sections and asks to inspect, fix bugs, refactor, or add features, or asks for an automated patch file.
---
# ctxpatch

Generate a single deterministic, schema-valid `patch.json` file from a consolidated project context dump so the user can apply all changes automatically with `ctxpatch apply patch.json`.

## Hard Output Contract (Patch-Only Delivery)

The user runs `ctxpatch` specifically to avoid copying and pasting code manually. Whenever code, markup, styles, config, or docs need to change:

- **NEVER paste full modified source files or manual replacement code blocks** (`.astro`, `.tsx`, `.ts`, `.js`, `.css`, `.py`, `.rs`, etc.) into the chat response.
- **Put 100% of file changes exclusively inside `patch.json`.**
- **Deliver `patch.json` as a downloadable file** by writing it with Python (`json.dump(..., ensure_ascii=False, indent=2)`) so the JSON is guaranteed syntax-valid and verifiable. Only fall back to outputting a single ```json code block if code execution is unavailable in the environment.
- Keep the chat response concise: brief bullet list of root causes and modified files, optional manual verification commands (like `npm run build`), and the two `ctxpatch` apply commands.

Only skip generating `patch.json` if the user explicitly asks for read-only analysis with no edits, or if required files are missing or truncated from the dump.

## When to Use

- The user writes `@ctxpatch` or mentions `ctxpatch`, `ctx_dump`, or `Gemini_Dump` (including numbered variants like `Gemini_Dump_2.txt`).
- The user attaches a consolidated dump containing `PROJECT STRUCTURE:` and `=== relative/path ===` sections and asks to review, fix bugs, refactor, or implement features (even if they do not explicitly repeat the word "patch").
- The user asks for multi-file edits as a single runnable patch file.

## Workflow

1. **Inspect the dump before planning edits.**
   Verify that every file you need to modify appears in full under its `=== relative/path ===` header. Check for `[SKIPPED - ...]` markers or truncated endings. If a required file is missing, skipped, or cut off, tell the user which file is missing and ask for an updated dump rather than guessing.

2. **Choose the right operation for each file.**
   Break changes into clean atomic operations (`create`, `overwrite`, `edit`, `delete`, `rename`):

   - Prefer `edit` for targeted changes on existing files so untouched lines stay intact and `git diff` stays minimal.
   - Use `overwrite` when rewriting more than ~50% of an existing file (for example, restructuring an entire component or stylesheet). This prevents brittle `find` mismatches while keeping delivery inside `patch.json`.
   - Use `create` only for paths not listed in `PROJECT STRUCTURE:`.
   - Use `delete` only for paths currently present in the dump.
   - Use `rename` with an existing `path` and a non-existent `to`.

3. **Construct verbatim `find` blocks for `edit` operations.**
   `ctxpatch` performs exact substring matching (normalized to `\n`) and aborts the entire patch if any `find` block has 0 matches or more than 1 match without an explicit `occurrence`.

   - Copy `find` text character-for-character from the dump, preserving exact indentation, spaces, tabs, quotes, and blank lines.
   - Include 2 to 4 surrounding context lines whenever a target line might occur more than once.
   - To replace a repeated pattern intentionally, set `"occurrence"` to a 1-based integer (e.g., `2`) or `"all"`.
   - Operations execute sequentially in memory: a second `edit` on the same file runs against the result of the first.

4. **Generate and self-verify `patch.json` in Python.**
   When Python execution is available:

   - Build the `patch` dictionary in Python.
   - Parse the uploaded dump's `=== path ===` sections and dry-run every `edit`, `create`, `delete`, and `rename` operation against those exact file contents to confirm 0 failures and 0 ambiguous matches.
   - Validate all paths are relative POSIX paths (forward slashes only, no leading `./`, no absolute paths, no `..`).
   - Write `patch.json` with `json.dump(patch, f, ensure_ascii=False, indent=2)` so all quotes, backslashes, and newlines are escaped properly and the user gets a direct downloadable file.

5. **Respond concisely with run instructions.**
   After delivering `patch.json`, reply in the user's language with:

   - A concise summary of root causes and changed files (no raw source code blocks).
   - Any manual follow-up commands (e.g., `npm install`, `npm run build`, `npm test`).
   - The verification and apply commands:

```bash
ctxpatch apply patch.json --dry-run
ctxpatch apply patch.json
```

## Patch JSON Schema

```json
{
  "description": "Short English summary of what this patch does",
  "operations": [
    {
      "op": "create",
      "path": "src/utils/helper.ts",
      "content": "export const add = (a: number, b: number) => a + b;\n"
    },
    {
      "op": "overwrite",
      "path": "src/styles/global.css",
      "content": "@tailwind base;\n@tailwind components;\n@tailwind utilities;\n"
    },
    {
      "op": "edit",
      "path": "src/App.tsx",
      "edits": [
        {
          "find": "const title = 'Old';",
          "replace": "const title = 'New';"
        },
        {
          "find": "foo()",
          "replace": "bar()",
          "occurrence": "all"
        }
      ]
    },
    {
      "op": "rename",
      "path": "src/legacy.ts",
      "to": "src/archive/legacy.ts"
    },
    {
      "op": "delete",
      "path": "src/unused.ts"
    }
  ]
}
```

### Schema Field Reference

- `description` (string, required): Concise English summary stored in rollback manifests.
- `operations` (non-empty array, required): Ordered list of atomic file operations.
- `create`: Requires `path` and `content` (string). Fails if the file already exists.
- `overwrite`: Requires `path` and `content` (string). Replaces an existing file or creates it.
- `edit`: Requires `path` and non-empty `edits` array. Each edit requires non-empty `find` (string), `replace` (string), and optional `occurrence` (1-based integer or `"all"`).
- `rename`: Requires `path` (existing source) and `to` (new relative path that does not yet exist).
- `delete`: Requires `path` (existing file).

## Gotchas

- **Defaulting to inline code blocks breaks the workflow:** Even on complex multi-file bug fixes, never dump full `.astro`, `.tsx`, `.css`, or `.py` files into chat. Put all changes inside `patch.json` (using `edit` or `overwrite`).
- **Whitespace mismatch causes `Target snippet not found`:** Never reformat, trim, or guess indentation inside `find`. Verify verbatim matches against the dump in Python before writing `patch.json`.
- **Ambiguous short snippets fail validation:** Include surrounding context lines in `find` unless `"occurrence"` is explicitly set.
- **Using `create` on an existing file aborts the patch:** Always check `PROJECT STRUCTURE:` first.
- **Truncated or skipped dump files:** Do not invent `find` blocks for `[SKIPPED - ...]` or truncated files; ask the user to supply them or re-run `ctxpatch dump`.
