# BlastRadius Workspace Rules (`GEMINI.md`)

## 1. Architecture & Type Safety
- Follow the architecture and data contracts in `gemini-code-1796070102952.md` (and `ARCHITECTURE.md` if present).
- Keep Python schemas in `backend/blastradius/schemas.py` (Pydantic v2) and TypeScript interfaces in `frontend/src/types/contracts.ts` strictly synchronized (`edges: CallEdge[]` in TypeScript).
- Validate all LLM outputs and FastAPI API payloads against `schemas.py` models. Use strict TypeScript (`strict: true`) in `frontend/`.

## 2. Slicing & Quota Efficiency (No Whole-Repo LLM Prompts)
- **Never** send whole repositories, full files, or un-sliced git diffs to an LLM.
- Always run deterministic AST slicing first (`tree-sitter` for Python/TypeScript + `git diff` hunk-to-symbol mapping + `networkx` 1-hop and 2-hop upstream caller extraction) to produce minimal `(CalleeDiff, CallerContext)` `SlicePair` inputs.
- Use `google-genai >= 3.0.0` (`from google import genai; from google.genai import types`) with `gemini-3.8-flash` and `types.ThinkingConfig(thinking_level="low")`.
- Always pass `response_mime_type="application/json"` and `response_schema=ContractHypothesis` in `GenerateContentConfig`. **Never** repeat the JSON schema definition inside prompt text.
- Cache every LLM response by SHA-256 of `(unified_diff + caller.source_code)` under `.blastradius_cache/` so repeat runs and demos consume zero API tokens.

## 3. Mandatory Sandbox Isolation for Generated Tests
- **Never** execute LLM-generated reproduction tests inside the user's active working tree.
- Materialize two ephemeral `git worktree` directories in the system temp directory (`tempfile.gettempdir()`, e.g., `br_base_<hash>` and `br_head_<hash>`), inject the generated test into a temporary path, and run `pytest -q` or `npx vitest run` with a strict `10s` timeout and stripped environment variables.
- Always clean up ephemeral worktrees (`git worktree remove --force`) in `finally` blocks.
- Promote a finding to `VerificationStatus.VERIFIED_REGRESSION` **if and only if** `base_exit_code == 0` and `head_exit_code != 0`.

## 4. Offline Demo Invariant
- `blastradius demo` must load `demo_fixtures/sample_run.json` into the FastAPI server and launch the dashboard completely offline without `GEMINI_API_KEY` or git repository manipulation.
