---
name: royalblueprint
description: Analyze a project context dump (such as Gemini_Dump.txt or ctx_dump.txt) and generate a complete, self-contained @royalpatch implementation prompt ready to produce an atomic patch.json. ALWAYS use when the user writes @royalblueprint or royalblueprint, asks for an architectural blueprint or implementation prompt from a dump for royalpatch or ctxpatch, or wants a detailed multi-file change plan before generating a patch.
---
# royalblueprint

Inspect a consolidated project context dump, design the complete technical solution, and output a single copy-paste-ready `@royalpatch` prompt that another session (or the next turn) can execute directly to produce a schema-valid `patch.json`.

## Hard Output Contract (Blueprint Prompt Delivery)

`royalblueprint` is the architectural planning stage that feeds into `royalpatch`.

- **NEVER generate `patch.json`** unless the user explicitly asks to switch to `royalpatch` now.
- **NEVER paste full rewritten source files** into the chat response.
- **Deliver one complete, self-contained prompt** starting with `@royalpatch` inside a single fenced code block (`markdown`) so the user can copy it directly and pair it with their dump file.
- Keep surrounding explanation brief and in the user's language, focusing on key architectural decisions, trade-offs, or questions if any ambiguity exists.

## When to Use

- The user invokes `@royalblueprint` or mentions `royalblueprint`.
- The user uploads a consolidated project dump (`Gemini_Dump.txt`, `ctx_dump.txt`, or similar with `PROJECT STRUCTURE:` and `=== relative/path ===` sections) and asks for a complete prompt to feed into `royalpatch`.
- The user wants a thorough bug diagnosis, feature architecture, or refactor plan translated into exact file-by-file instructions for `royalpatch`.

## Workflow

1. **Audit the dump and project rules first.**
   Check `PROJECT STRUCTURE:` and every `=== relative/path ===` section needed for the task.

   - Read any repository rule or config files present in the dump (`AGENTS.md`, `CLAUDE.md`, `package.json`, `tsconfig.json`, `Cargo.toml`, `pyproject.toml`) so your blueprint obeys all stack constraints, lint rules, and design guardrails.
   - Check for `[SKIPPED - ...]` markers or truncated endings. If critical files are missing or cut off, list the exact paths and ask the user to supply them or re-run `ctxpatch dump` with adjusted exclusions before finalizing the prompt.

2. **Analyze root causes, data flow, and edge cases.**
   Trace how components, stores, types, styles, and backend handlers interact across the codebase.

   - Identify every file that must be created, edited, overwritten, renamed, or deleted.
   - Verify exact function names, component props, CSS classes, DOM IDs, types, and import paths directly from the dump so the generated prompt contains zero guessed identifiers.
   - Note subtle edge cases (SSR vs client lifecycle, RTL/LTR layout, cleanup on unmount/navigation, error handling, dependency versions).

3. **Determine the optimal `royalpatch` operation per file.**
   Guide `royalpatch` toward the cleanest atomic operations:

   - Recommend `edit` with specific anchor context for targeted changes in existing files.
   - Recommend `overwrite` when more than ~50% of an existing file is being restructured, so `royalpatch` avoids fragile multi-hunk matching.
   - Recommend `create` only for new relative POSIX paths not in `PROJECT STRUCTURE:`.
   - Recommend `rename` or `delete` only for existing paths in the dump.

4. **Draft the self-contained `@royalpatch` prompt.**
   The generated prompt inside the fenced block must stand completely on its own when paired with the project dump. Include:

   - **Invocation header:** Start line 1 with `@royalpatch` followed by a concise statement of the goal.
   - **Project constraints:** Summarize non-negotiable rules from the repo (framework versions, strict typing, forbidden patterns, RTL/LTR or styling rules).
   - **File-by-file specification:** For every file in execution order, specify:
     - Exact relative POSIX path (`src/...`) and intended operation (`create`, `edit`, `overwrite`, `rename`, `delete`).
     - Exact target functions, blocks, or selectors to modify (referencing actual symbols from the dump).
     - Complete behavioral and technical requirements (types, state transitions, error paths, styling details, and edge cases).
   - **Cross-file contracts:** Shared interfaces, exports, CSS variables, or event names that must match across files.
   - **Verification commands:** Exact build, typecheck, or test commands from `package.json` / `Cargo.toml` / `pyproject.toml` (for example `npm run build`, `npx tsc --noEmit`, `cargo check`).

5. **Present the blueprint clearly to the user.**
   Outside the fenced prompt block, provide a concise summary in the user's language covering:

   - Key findings or architectural choices made in the blueprint.
   - Any open product decisions or missing files if applicable.
   - Simple next-step instructions: attach the same dump file and send the generated `@royalpatch` prompt to get `patch.json`.

## Generated Prompt Template

```markdown
@royalpatch Implement <concise goal summary> based on the attached project dump.

## Project Constraints
- <Constraint 1 from repo config/rules, e.g., TypeScript strict mode, Tailwind v3, no extra dependencies>
- <Constraint 2, e.g., preserve RTL/LTR support and existing public exports>

## File-by-File Changes

### 1. `<relative/path/to/file.ext>` (`edit` | `overwrite` | `create` | `rename` | `delete`)
- **Target / Location:** <Exact function, component section, CSS block, or new path>
- **Changes:**
  - <Specific requirement 1 with exact symbol/prop/type names>
  - <Specific requirement 2 covering edge cases and cleanup>

### 2. `<relative/path/to/next-file.ext>` (`edit`)
- **Target / Location:** <Exact anchor context>
- **Changes:**
  - <Specific requirement>

## Cross-File Contracts & Edge Cases
- <Shared types, CSS custom properties, event names, or ordering constraints>

## Verification
- Include follow-up commands in the response: `<build/test command from package.json>` and `ctxpatch apply patch.json --dry-run` / `ctxpatch apply patch.json`.
```

## Gotchas

- **Leaving vague instructions like "fix the animation bug":** `royalpatch` needs exact file paths, symbol names, and concrete logic requirements to write bug-free edits on the first pass. Always translate high-level goals into explicit technical specifications.
- **Inventing file paths or dependencies:** Only reference paths present in `PROJECT STRUCTURE:` (or explicitly marked `create`) and packages already listed in `package.json` / `Cargo.toml` / `pyproject.toml`.
- **Doing `royalpatch`'s job inside `royalblueprint`:** Do not output `patch.json` or full source code dumps here. Keep the output focused on a rock-solid, copy-pasteable `@royalpatch` prompt.
