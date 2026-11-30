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
    VERIFIED_REGRESSION = "verified_regression"      # Passed on BASE, failed on HEAD
    UNVERIFIED_HYPOTHESIS = "unverified_hypothesis"  # Test passed on both or errored
    SAFE_CALLER = "safe_caller"                      # No contract drift detected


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
