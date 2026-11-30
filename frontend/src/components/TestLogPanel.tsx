import { Terminal } from "lucide-react";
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
    <div className="space-y-3 rounded-md border border-zinc-800 bg-[#0d1117] p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800 pb-3">
        <div className="flex items-center gap-2">
          <Terminal className="h-4 w-4 text-zinc-500" />
          <h3 className="text-sm font-medium text-zinc-100">
            Worktree Verification ({framework})
          </h3>
        </div>
        <div className="flex flex-wrap items-center gap-2 font-mono text-xs">
          {result.base_exit_code === null && result.head_exit_code === null ? (
            <span className="rounded-md border border-zinc-800 bg-zinc-950 px-2 py-0.5 text-zinc-400">
              No drift · skipped
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 rounded-md border border-zinc-800 bg-zinc-950 px-2 py-0.5 text-zinc-300">
              <span>base: {result.base_exit_code ?? "n/a"}</span>
              <span className="text-zinc-600">&rarr;</span>
              <span
                className={
                  result.head_exit_code !== 0 ? "text-red-400" : "text-amber-400"
                }
              >
                head: {result.head_exit_code ?? "n/a"}
              </span>
            </span>
          )}
          <span className="rounded-md border border-zinc-800 bg-zinc-950 px-2 py-0.5 text-zinc-500">
            {result.execution_ms} ms
          </span>
        </div>
      </div>

      {reproCode ? (
        <div className="overflow-hidden rounded-md border border-zinc-800 bg-zinc-950">
          <div className="border-b border-zinc-800 bg-zinc-900/60 px-3 py-1.5 font-mono text-[11px] text-zinc-400">
            Reproduction test
          </div>
          <pre className="overflow-x-auto p-3 font-mono text-xs leading-5 text-zinc-200">
            {reproCode}
          </pre>
        </div>
      ) : (
        <div className="rounded-md border border-zinc-800 bg-zinc-950 p-3 text-xs text-zinc-400">
          No contract drift detected for this caller; sandbox execution was skipped.
        </div>
      )}

      {result.failure_trace && (
        <div className="overflow-hidden rounded-md border border-zinc-800 bg-zinc-950">
          <div className="border-b border-zinc-800 bg-zinc-900/60 px-3 py-1.5 font-mono text-[11px] text-zinc-400">
            Execution trace
          </div>
          <pre className="max-h-72 overflow-auto p-3 font-mono text-xs leading-5 text-zinc-200">
            {result.failure_trace}
          </pre>
        </div>
      )}
    </div>
  );
}
