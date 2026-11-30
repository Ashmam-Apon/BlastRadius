import { useEffect, useMemo, useState } from "react";
import { GitBranch } from "lucide-react";
import { BlastGraph } from "./components/BlastGraph";
import { DiffInspector } from "./components/DiffInspector";
import { TestLogPanel } from "./components/TestLogPanel";
import type {
  BlastRadiusReport,
  CalleeDiffPayload,
  VerificationStatus,
} from "./types/contracts";

const STATUS_DOT: Record<VerificationStatus, string> = {
  verified_regression: "#DC2626",
  unverified_hypothesis: "#D97706",
  safe_caller: "#6B7280",
};

const STATUS_TEXT: Record<VerificationStatus, string> = {
  verified_regression: "Verified",
  unverified_hypothesis: "Unverified",
  safe_caller: "Safe",
};

export function App() {
  const [report, setReport] = useState<BlastRadiusReport | null>(null);
  const [selectedPairId, setSelectedPairId] = useState<string | null>(null);
  const [diffByCallee, setDiffByCallee] = useState<
    Record<string, CalleeDiffPayload>
  >({});
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/report")
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json() as Promise<BlastRadiusReport>;
      })
      .then((data) => {
        setReport(data);
        const preferred =
          data.results.find((r) => r.status === "verified_regression") ??
          data.results[0];
        if (preferred) {
          setSelectedPairId(preferred.pair_id);
        }
      })
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : "Failed to load report");
      });
  }, []);

  const selectedResult = useMemo(() => {
    if (!report) return null;
    if (selectedPairId) {
      const exact = report.results.find((r) => r.pair_id === selectedPairId);
      if (exact) return exact;
    }
    return (
      report.results.find((r) => r.status === "verified_regression") ??
      report.results[0] ??
      null
    );
  }, [report, selectedPairId]);

  const activePairId = selectedResult?.pair_id ?? selectedPairId;

  useEffect(() => {
    if (!selectedResult) return;
    const calleeId = selectedResult.callee_id;
    if (diffByCallee[calleeId]) return;
    fetch(`/api/diff/${encodeURIComponent(calleeId)}`)
      .then((res) => (res.ok ? (res.json() as Promise<CalleeDiffPayload>) : null))
      .then((payload) => {
        if (payload) {
          setDiffByCallee((prev) => ({ ...prev, [calleeId]: payload }));
        }
      })
      .catch(() => {
        // Fallback to head source_code if diff endpoint is unavailable.
      });
  }, [selectedResult, diffByCallee]);

  if (error) {
    return (
      <div className="flex h-full items-center justify-center p-8 font-mono text-sm text-red-400">
        Failed to load BlastRadius report: {error}
      </div>
    );
  }

  if (!report) {
    return (
      <div className="flex h-full items-center justify-center p-8 font-mono text-sm text-zinc-500">
        Loading BlastRadius report...
      </div>
    );
  }

  const nodeMap = new Map(report.nodes.map((n) => [n.symbol_id, n]));
  const calleeNode = selectedResult
    ? (nodeMap.get(selectedResult.callee_id) ?? null)
    : null;
  const callerNode = selectedResult
    ? (nodeMap.get(selectedResult.caller_id) ?? null)
    : null;

  const verifiedCount = report.summary_stats.verified_regressions ?? 0;
  const unverifiedCount = report.summary_stats.unverified_hypotheses ?? 0;
  const safeCount = report.summary_stats.safe_callers ?? 0;

  return (
    <div className="flex min-h-screen flex-col bg-[#09090b] text-zinc-100">
      <header className="border-b border-zinc-800 bg-[#0d1117] px-6 py-3.5">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <span className="font-mono text-xs font-semibold tracking-tight text-zinc-100">
              BlastRadius
            </span>
            <span className="text-zinc-700">/</span>
            <h1 className="font-mono text-sm font-medium text-zinc-200">
              {report.repo_name}
            </h1>
            <span className="inline-flex items-center gap-1.5 rounded-md border border-zinc-800 bg-zinc-950 px-2.5 py-1 font-mono text-xs text-zinc-400">
              <GitBranch className="h-3.5 w-3.5 text-zinc-500" />
              {report.base_ref}..{report.head_ref}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="inline-flex items-center gap-2 rounded-md border border-zinc-800 bg-zinc-950 px-2.5 py-1 text-zinc-200">
              <span className="h-2 w-2 rounded-full bg-[#DC2626]" />
              {verifiedCount} {verifiedCount === 1 ? "Verified Regression" : "Verified Regressions"}
            </span>
            <span className="inline-flex items-center gap-2 rounded-md border border-zinc-800 bg-zinc-950 px-2.5 py-1 text-zinc-300">
              <span className="h-2 w-2 rounded-full bg-[#D97706]" />
              {unverifiedCount} Unverified
            </span>
            <span className="inline-flex items-center gap-2 rounded-md border border-zinc-800 bg-zinc-950 px-2.5 py-1 text-zinc-400">
              <span className="h-2 w-2 rounded-full bg-[#6B7280]" />
              {safeCount} {safeCount === 1 ? "Safe Caller" : "Safe Callers"}
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto grid w-full max-w-[1600px] flex-1 grid-cols-1 gap-4 p-4 xl:grid-cols-12">
        <section className="flex flex-col gap-3 xl:col-span-6">
          <div className="h-[460px] w-full">
            <BlastGraph
              report={report}
              selectedPairId={activePairId}
              onSelectPair={setSelectedPairId}
            />
          </div>

          <div className="rounded-md border border-zinc-800 bg-[#0d1117] p-3">
            <div className="mb-2 text-xs font-medium text-zinc-400">
              Upstream Callers ({report.results.length})
            </div>
            <div className="space-y-1.5">
              {report.results.map((r) => {
                const active = r.pair_id === activePairId;
                return (
                  <button
                    key={r.pair_id}
                    type="button"
                    onClick={() => setSelectedPairId(r.pair_id)}
                    className={[
                      "flex w-full items-center justify-between gap-3 rounded-md border px-3 py-2 text-left transition-colors",
                      active
                        ? "border-zinc-500 bg-zinc-900"
                        : "border-zinc-800 bg-zinc-950 hover:border-zinc-700",
                    ].join(" ")}
                  >
                    <span className="truncate font-mono text-xs text-zinc-200">
                      {r.caller_id}
                    </span>
                    <span className="inline-flex shrink-0 items-center gap-1.5 font-mono text-[11px] text-zinc-400">
                      <span
                        className="h-2 w-2 rounded-full"
                        style={{ backgroundColor: STATUS_DOT[r.status] }}
                      />
                      {STATUS_TEXT[r.status]}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        </section>

        <section className="flex flex-col gap-4 xl:col-span-6">
          <DiffInspector
            result={selectedResult}
            callee={calleeNode}
            caller={callerNode}
            diff={calleeNode ? (diffByCallee[calleeNode.symbol_id] ?? null) : null}
          />
          <TestLogPanel result={selectedResult} />
        </section>
      </main>
    </div>
  );
}

export default App;
