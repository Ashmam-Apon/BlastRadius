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
  edges: CallEdge[];
  results: VerificationResult[];
  summary_stats: Record<string, number>;
}

export interface CalleeDiffPayload {
  callee_id: string;
  before_code: string;
  after_code: string;
  unified_diff: string;
}
