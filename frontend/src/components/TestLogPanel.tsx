import { Terminal, CheckCircle2, XCircle, AlertTriangle } from "lucide-react";
import type { VerificationResult } from "../types/contracts";

interface TestLogPanelProps {
  result: VerificationResult | null;
}

export function TestLogPanel({ result }: TestLogPanelProps) {
  if (!result) {
    return null;
  }

  const framework = result.hypothesis?.test_framework ?? "pytest";
  const reproCode = result.hypothesis?.reproduction_test_code ?? "";

  return (
    <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/60 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
        <div className="flex items-center gap-2">
          <Terminal className="h-4 w-4 text-slate-400" />
          <h3 className="text-sm font-semibold text-slate-100">
            Sandboxed Worktree Verification ({framework})
          </h3>
        </div>
        <div className="flex flex-wrap items-center gap-2 font-mono text-xs">
          <span className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-950 px-2 py-0.5 text-slate-300">
            base:
            {result.base_exit_code === 0 ? (
              <span className="inline-flex items-center gap-1 text-emerald-400">
                <CheckCircle2 className="h-3.5 w-3.5" /> 0
              </span>
            ) : (
              <span className="text-slate-400">
                {result.base_exit_code ?? "n/a"}
              </span>
            )}
          </span>
          <span className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-950 px-2 py-0.5 text-slate-300">
            head:
            {result.head_exit_code === null ? (
              <span className="text-slate-400">n/a</span>
            ) : result.head_exit_code === 0 ? (
              <span className="inline-flex items-center gap-1 text-amber-400">
                <AlertTriangle className="h-3.5 w-3.5" /> 0
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 text-red-400">
                <XCircle className="h-3.5 w-3.5" /> {result.head_exit_code}
              </span>
            )}
          </span>
          <span className="rounded border border-slate-800 bg-slate-950 px-2 py-0.5 text-slate-400">
            {result.execution_ms} ms
          </span>
        </div>
      </div>

      {reproCode ? (
        <div className="overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
          <div className="border-b border-slate-800 bg-slate-900/70 px-3 py-1.5 font-mono text-[11px] font-semibold text-slate-300">
            Synthesized Reproduction Test
          </div>
          <pre className="overflow-x-auto p-3 font-mono text-xs leading-5 text-slate-200">
            {reproCode}
          </pre>
        </div>
      ) : (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-200">
          No contract drift detected for this caller; sandbox execution was skipped.
        </div>
      )}

      {result.failure_trace && (
        <div className="overflow-hidden rounded-lg border border-red-900/50 bg-slate-950">
          <div className="border-b border-red-900/40 bg-red-950/30 px-3 py-1.5 font-mono text-[11px] font-semibold text-red-300">
            HEAD Verification Trace
          </div>
          <pre className="max-h-72 overflow-auto p-3 font-mono text-xs leading-5 text-red-200">
            {result.failure_trace}
          </pre>
        </div>
      )}
    </div>
  );
}
