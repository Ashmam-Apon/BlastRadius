# BlastRadius

[![CI](https://img.shields.io/badge/CI-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)](.github/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.7-3178C6?logo=typescript&logoColor=white)](frontend/package.json)
[![License: MIT](https://img.shields.io/badge/License-MIT-zinc.svg)](LICENSE)

**Catch silent behavioral regressions across Pull Requests before they ship.**

Static linters and local unit tests miss changes where a modified function stays syntactically valid yet breaks an **implicit behavioral contract** (nullability, return shape, exception type, boundary condition, or state mutation) assumed by upstream callers. BlastRadius slices the 1-hop and 2-hop blast radius deterministically, asks Gemini for structured contract-drift hypotheses only on isolated `(CalleeDiff, CallerContext)` pairs, and **empirically proves** regressions by executing synthesized reproduction tests inside ephemeral `git worktree` sandboxes.

---

## Architecture Pipeline

```mermaid
flowchart LR
    A["git diff base..head"] --> B["1. Deterministic AST Slicer<br/>(tree-sitter + networkx, 0 tokens)"]
    B -->|"list[SlicePair]"| C["2. Contract Synthesizer<br/>(google-genai + SHA-256 cache)"]
    C -->|"ContractHypothesis"| D["3. Ephemeral Worktree Gate<br/>(BASE must PASS, HEAD must FAIL)"]
    D -->|"BlastRadiusReport"| E["4. Rich CLI Tree &<br/>React Flow UI"]
```

### Design Guarantees
- **Zero whole-repo LLM prompts:** Only minimal `(CalleeDiff, CallerContext)` slices from 1-hop and 2-hop callers leave your machine.
- **Deterministic verification gate:** A finding is promoted to `VERIFIED_REGRESSION` **if and only if** the synthesized test passes on `base` (`exit 0`) and fails on `head` (`exit != 0`). Non-diverging guesses are demoted to `UNVERIFIED_HYPOTHESIS`.
- **Isolated `git worktree` sandbox:** Generated tests never touch your working tree—they execute in temporary detached worktrees with stripped environment variables (`GEMINI_API_KEY` removed) and a strict `10s` timeout.
- **SHA-256 disk caching:** Cached under `.blastradius_cache/` by `sha256(unified_diff + caller.source_code)` so repeat runs consume zero API tokens.

---

## Quick Start (Zero-Setup Offline Demo)

Run BlastRadius immediately without a `GEMINI_API_KEY` or git repository:

```bash
pip install -e .
blastradius demo            # Opens the monochrome React Flow explorer at http://127.0.0.1:8765
blastradius demo --cli      # Prints the call-path tree and trimmed pytest trace in your terminal
```

### Web Dashboard (`blastradius demo`)

![BlastRadius Dashboard Preview](docs/assets/dashboard-preview.svg)

### Terminal Call-Path Tree (`blastradius demo --cli`)

![BlastRadius CLI Output](docs/assets/cli-demo.svg)

---

## Installation

### Local Development
```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate
pip install -e ".[dev]"
blastradius doctor
```

### Standalone CLI (`pipx`)
Pre-built frontend assets and demo fixtures are bundled inside the package, so **Node.js is not required** to serve the web UI:

```bash
pipx install .
blastradius demo
```

---

## Analyzing Your Repository

1. Set a Google AI Studio API key (`gemini-3.8-flash` is free-tier compatible):
   ```powershell
   # Windows PowerShell
   $env:GEMINI_API_KEY="your-api-key"
   ```
   ```bash
   # macOS / Linux
   export GEMINI_API_KEY="your-api-key"
   ```

2. Run full analysis and launch the interactive dashboard:
   ```bash
   blastradius analyze --base main --head HEAD --serve
   ```

3. Re-open any saved JSON report later:
   ```bash
   blastradius view blastradius_report.json
   blastradius view blastradius_report.json --cli --format markdown
   ```

---

## CLI Reference

| Command | Description |
| :--- | :--- |
| `blastradius demo [--cli] [--format rich\|markdown\|json]` | Launch the offline `py-api-client` demo dashboard or print the CLI report. |
| `blastradius analyze [--base REF] [--head REF] [--workers N] [--serve] [--fail-on-regression]` | Run AST slicing, Gemini analysis, and worktree verification. |
| `blastradius view <report.json> [--cli] [--format ...]` | Open a saved `BlastRadiusReport` JSON in the web UI or terminal. |
| `blastradius slice [--base REF] [--head REF] [--out FILE]` | Run Stage 1 AST + `networkx` 2-hop slicing only (0 LLM tokens). |
| `blastradius doctor` | Verify Python, `git`, `pytest`, `npx`, `GEMINI_API_KEY`, and UI assets. |

---

## CI / GitHub Actions Integration

Fail PR checks only when a behavioral regression is empirically verified, and output PR-ready Markdown with collapsible failure traces:

```yaml
- name: Run BlastRadius
  env:
    GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
  run: |
    blastradius analyze \
      --base origin/${{ github.base_ref }} \
      --head HEAD \
      --format markdown \
      --fail-on-regression > blastradius_summary.md
```

---

## Repository Structure

```text
BlastRadius/
├── ARCHITECTURE.md                  # Canonical architecture & Pydantic/TS data contracts
├── pyproject.toml                   # Python packaging & blastradius CLI entrypoint
├── demo_fixtures/                   # Pre-verified offline BlastRadiusReport & diffs
├── docs/assets/                     # README CLI & UI preview assets
├── backend/
│   ├── blastradius/
│   │   ├── schemas.py               # Pydantic v2 models (synced with contracts.ts)
│   │   ├── cli.py                   # Typer + Rich CLI (demo, analyze, view, slice, doctor)
│   │   ├── pipeline.py              # Concurrent 3-stage pipeline orchestrator
│   │   ├── slicer/                  # tree-sitter Python/TS parser, diff mapper, networkx graph
│   │   ├── analyzer/                # google-genai structured synthesizer + SHA-256 disk cache
│   │   ├── verifier/                # Ephemeral git worktree pytest/vitest verification gate
│   │   └── server/                  # FastAPI API + bundled React Flow static UI
│   └── tests/                       # pytest unit & integration tests
└── frontend/                        # React 18 + TypeScript + React Flow + Tailwind dashboard
```

---

## License

[MIT](LICENSE)
