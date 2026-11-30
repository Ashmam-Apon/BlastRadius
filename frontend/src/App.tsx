import { useEffect, useMemo, useState } from "react";
import { GitBranch, ShieldAlert, ShieldCheck, HelpCircle } from "lucide-react";
import { BlastGraph } from "./components/BlastGraph";
import { DiffInspector } from "./components/DiffInspector";
import { TestLogPanel } from "./components/TestLogPanel";
import type {
  BlastRadiusReport,
  CalleeDiffPayload,
  VerificationStatus,
} from "./types/contracts";

const STATUS_BADGE: Record<VerificationStatus, string> = {
  verified_regression: "border-red-500/40 bg-red-500/15 text-red-300",
  unverified_hypothesis: "border-amber-500/40 bg-amber-500/15 text-amber-300",
  safe_caller: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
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
    if (!report || !selectedPairId) return null;
    return report.results.find((r) => r.pair_id === selectedPairId) ?? null;
  }, [report, selectedPairId]);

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
      <div className="flex h-full items-center justify-center p-8 text-red-300">
        Failed to load BlastRadius report: {error}
      </div>
    );
  }

  if (!report) {
    return (
      <div className="flex h-full items-center justify-center p-8 text-slate-400">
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

  return (
    <div className="flex min-h-screen flex-col bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900/70 px-6 py-4 backdrop-blur">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2.5">
              <span className="rounded-lg bg-red-500/20 px-2.5 py-1 font-mono text-xs font-bold uppercase tracking-wider text-red-300">
                BlastRadius
              </span>
              <h1 className="text-lg font-semibold text-slate-100">
                {report.repo_name}
              </h1>
              <span className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-950 px-2 py-0.5 font-mono text-xs text-slate-300">
                <GitBranch className="h-3.5 w-3.5 text-slate-400" />
                {report.base_ref} .. {report.head_ref}
              </span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-xs font-medium">
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-1.5 text-red-300">
              <ShieldAlert className="h-4 w-4" />
              {report.summary_stats.verified_regressions ?? 0} Verified Regressions
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-amber-300">
              <HelpCircle className="h-4 w-4" />
              {report.summary_stats.unverified_hypotheses ?? 0} Unverified
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5 text-emerald-300">
              <ShieldCheck className="h-4 w-4" />
              {report.summary_stats.safe_callers ?? 0} Safe Callers
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto grid w-full max-w-[1600px] flex-1 grid-cols-1 gap-4 p-4 xl:grid-cols-12">
        <section className="flex flex-col gap-3 xl:col-span-6">
          <div className="h-[460px] w-full">
            <BlastGraph
              report={report}
              selectedPairId={selectedPairId}
              onSelectPair={setSelectedPairId}
            />
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3">
            <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
              Sliced Caller Findings ({report.results.length})
            </div>
            <div className="space-y-1.5">
              {report.results.map((r) => {
                const active = r.pair_id === selectedPairId;
                return (
                  <button
                    key={r.pair_id}
                    type="button"
                    onClick={() => setSelectedPairId(r.pair_id)}
                    className={[
                      "flex w-full items-center justify-between gap-3 rounded-lg border px-3 py-2 text-left transition",
                      active
                        ? "border-sky-500/70 bg-sky-500/10"
                        : "border-slate-800 bg-slate-950/60 hover:border-slate-700",
                    ].join(" ")}
                  >
                    <span className="truncate font-mono text-xs text-slate-200">
                      {r.caller_id}
                    </span>
                    <span
                      className={`shrink-0 rounded border px-2 py-0.5 font-mono text-[10px] uppercase ${STATUS_BADGE[r.status]}`}
                    >
                      {r.status.replace("_", " ")}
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
