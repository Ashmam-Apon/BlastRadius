# BlastRadius — System Architecture & Data Contracts

## 1. Purpose & Design Philosophy
BlastRadius detects **silent behavioral regressions** across Pull Requests—changes where a modified function preserves syntactic compatibility and passes local unit tests, yet breaks implicit assumptions (return shape, nullability, exception type, or input mutation) in upstream callers.

To eliminate false positives and keep token usage minimal, BlastRadius enforces a strict three-stage pipeline:
1. **Deterministic AST Slicing:** Parse modified files with `tree-sitter`, map `git diff` line ranges to exact function symbols, and extract only the 1-hop and 2-hop upstream callers via `networkx`.
2. **Constrained Contract Analysis:** Query Gemini using structured JSON outputs (`google-genai`) on isolated `(CalleeDiff, CallerContext)` pairs rather than whole-repository prompts.
3. **Empirical Verification Gate:** Execute each LLM-synthesized reproduction test (`pytest` or `vitest`) in an isolated temporary workspace. Discard any finding whose generated test fails to demonstrate behavioral divergence between the base and head revisions.

---

## 2. Pipeline Execution Flow

```text
[git diff base..head]
        │
        ▼
┌───────────────────────────────┐
│ 1. Static Analysis & Slicing  │  (tree-sitter + networkx, 0 LLM tokens)
│  - Map changed lines -> nodes │
│  - Build repo call graph      │
│  - Extract k-hop callers      │
└───────────────┬───────────────┘
                │ list[SlicePair]
                ▼
┌───────────────────────────────┐
│ 2. Contract-Drift Synthesizer │  (google-genai structured JSON output)
│  - Infer implicit contract    │
│  - Emit ContractHypothesis +  │
│    isolated reproduction test │
└───────────────┬───────────────┘
                │ list[ContractHypothesis]
                ▼
┌───────────────────────────────┐
│ 3. Empirical Verification Gate│  (Isolated temp worktree / subprocess)
│  - Run test on BASE commit    │  --> Must PASS on base
│  - Run test on HEAD commit    │  --> Must FAIL on head
│  - Filter unverified noise    │
└───────────────┬───────────────┘
                │ BlastRadiusReport
                ▼
┌───────────────────────────────┐
│ 4. CLI Output & React Flow UI │  (FastAPI + React Flow graph explorer)
└───────────────────────────────┘
```

---

## 3. Canonical Data Schemas

### 3.1 Python Schemas (`backend/blastradius/schemas.py`)
All LLM responses and frontend API payloads validate against these Pydantic v2 models.

```python
from enum import Enum
from typing import Literal
from pydantic import BaseModel, Field


class Language(str, Enum):
    PYTHON = "python"
    TYPESCRIPT = "typescript"


class DriftCategory(str, Enum):
    RETURN_SHAPE = "return_shape"
    NULLABILITY = "nullability"
    EXCEPTION_CHANGE = "exception_change"
    STATE_MUTATION = "state_mutation"
    BOUNDARY_CONDITION = "boundary_condition"


class VerificationStatus(str, Enum):
    VERIFIED_REGRESSION = "verified_regression"   # Passed on BASE, failed on HEAD
    UNVERIFIED_HYPOTHESIS = "unverified_hypothesis" # Test passed on both or errored
    SAFE_CALLER = "safe_caller"                     # No contract drift detected


class SymbolNode(BaseModel):
    symbol_id: str = Field(description="Canonical ID: relative/path.py::ClassName.func_name")
    name: str
    file_path: str
    language: Language
    start_line: int
    end_line: int
    signature: str
    source_code: str
    is_modified: bool = False


class CallEdge(BaseModel):
    caller_id: str
    callee_id: str
    call_site_line: int
    hop_distance: int = Field(ge=1, le=2)


class SlicePair(BaseModel):
    callee: SymbolNode
    callee_before_code: str
    callee_after_code: str
    unified_diff: str
    caller: SymbolNode
    edge: CallEdge


class ContractHypothesis(BaseModel):
    """Structured output schema passed to google-genai response_schema."""
    has_drift: bool
    drift_category: DriftCategory | None = None
    violated_assumption: str = Field(
        description="Concise explanation of what the caller assumes vs. what changed."
    )
    confidence: float = Field(ge=0.0, le=1.0)
    reproduction_test_code: str = Field(
        description="Self-contained pytest or vitest test importing the caller and asserting expected behavior."
    )
    test_framework: Literal["pytest", "vitest"]


class VerificationResult(BaseModel):
    pair_id: str
    caller_id: str
    callee_id: str
    status: VerificationStatus
    hypothesis: ContractHypothesis | None = None
    base_exit_code: int | None = None
    head_exit_code: int | None = None
    failure_trace: str | None = None
    execution_ms: int = 0


class BlastRadiusReport(BaseModel):
    repo_name: str
    base_ref: str
    head_ref: str
    nodes: list[SymbolNode]
    edges: list[CallEdge]
    results: list[VerificationResult]
    summary_stats: dict[str, int]
```

### 3.2 TypeScript Mirror (`frontend/src/types/contracts.ts`)

```typescript
export type Language = "python" | "typescript";

export type DriftCategory =
  | "return_shape"
  | "nullability"
  | "exception_change"
  | "state_mutation"
  | "boundary_condition";

export type VerificationStatus =
  | "verified_regression"
  | "unverified_hypothesis"
  | "safe_caller";

export interface SymbolNode {
  symbol_id: string;
  name: string;
  file_path: string;
  language: Language;
  start_line: number;
  end_line: number;
  signature: string;
  source_code: string;
  is_modified: boolean;
}

export interface CallEdge {
  caller_id: string;
  callee_id: string;
  call_site_line: number;
  hop_distance: number;
}

export interface ContractHypothesis {
  has_drift: boolean;
  drift_category: DriftCategory | null;
  violated_assumption: string;
  confidence: number;
  reproduction_test_code: string;
  test_framework: "pytest" | "vitest";
}

export interface VerificationResult {
  pair_id: string;
  caller_id: string;
  callee_id: string;
  status: VerificationStatus;
  hypothesis: ContractHypothesis | null;
  base_exit_code: number | null;
  head_exit_code: number | null;
  failure_trace: string | null;
  execution_ms: number;
}

export interface BlastRadiusReport {
  repo_name: string;
  base_ref: string;
  head_ref: string;
  nodes: SymbolNode[];
  edges: list<CallEdge>;
  results: VerificationResult[];
  summary_stats: Record<string, number>;
}
```
*(Note: Replace `list<CallEdge>` with `CallEdge[]` in `contracts.ts`.)*

---

## 4. Key Implementation Rules

### 4.1 Gemini SDK Configuration (`google-genai`)
- Use `from google import genai` and `from google.genai import types` (`google-genai >= 3.0.0`).
- Default model: `gemini-3.8-flash` (free-tier compatible via Google AI Studio `GEMINI_API_KEY`) with `thinking_config=types.ThinkingConfig(thinking_level="low")`.
- Pass `response_mime_type="application/json"` and `response_schema=ContractHypothesis` inside `GenerateContentConfig`. Do **not** duplicate the JSON schema definition inside the prompt text, as repeating schemas degrades structured output accuracy.
- Cache all LLM responses by SHA-256 hash of `(unified_diff + caller.source_code)` inside `.blastradius_cache/` so repeated runs and demos execute instantaneously with zero API calls.

### 4.2 Verification Gate & Sandbox Safety
- Never execute LLM-generated test code directly inside the user's active working tree.
- Materialize two ephemeral `git worktree` directories (`/tmp/br_base_<hash>` and `/tmp/br_head_<hash>`), inject the generated test file into a temporary test path, and execute `pytest -q` (or `npx vitest run`) with a strict `10s` timeout and stripped environment variables.
- Promote a finding to `VERIFIED_REGRESSION` **if and only if** `base_exit_code == 0` and `head_exit_code != 0`.

### 4.3 Zero-Setup Demo Mode
- `blastradius demo` loads `demo_fixtures/sample_run.json` directly into the FastAPI server and opens the React Flow dashboard without requiring `GEMINI_API_KEY` or git history manipulation.