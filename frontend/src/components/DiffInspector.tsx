import type {
  CalleeDiffPayload,
  SymbolNode,
  VerificationResult,
} from "../types/contracts";

interface DiffInspectorProps {
  result: VerificationResult | null;
  callee: SymbolNode | null;
  caller: SymbolNode | null;
  diff: CalleeDiffPayload | null;
}

function renderSideBySideLines(beforeText: string, afterText: string) {
  const beforeLines = beforeText.split("\n");
  const afterLines = afterText.split("\n");
  const beforeSet = new Set(beforeLines);
  const afterSet = new Set(afterLines);

  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
      <div className="overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
        <div className="border-b border-slate-800 bg-slate-900/70 px-3 py-1.5 font-mono text-[11px] font-semibold text-rose-300">
          BASE (Before)
        </div>
        <pre className="overflow-x-auto p-3 font-mono text-xs leading-5">
          {beforeLines.map((line, i) => {
            const removed = !afterSet.has(line);
            return (
              <div
                key={`b-${i}`}
                className={
                  removed
                    ? "bg-rose-500/15 px-1.5 text-rose-200"
                    : "px-1.5 text-slate-300"
                }
              >
                <span className="mr-3 inline-block w-5 select-none text-right text-slate-600">
                  {i + 1}
                </span>
                {line || " "}
              </div>
            );
          })}
        </pre>
      </div>
      <div className="overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
        <div className="border-b border-slate-800 bg-slate-900/70 px-3 py-1.5 font-mono text-[11px] font-semibold text-emerald-300">
          HEAD (Modified)
        </div>
        <pre className="overflow-x-auto p-3 font-mono text-xs leading-5">
          {afterLines.map((line, i) => {
            const added = !beforeSet.has(line);
            return (
              <div
                key={`a-${i}`}
                className={
                  added
                    ? "bg-emerald-500/15 px-1.5 text-emerald-200"
                    : "px-1.5 text-slate-300"
                }
              >
                <span className="mr-3 inline-block w-5 select-none text-right text-slate-600">
                  {i + 1}
                </span>
                {line || " "}
              </div>
            );
          })}
        </pre>
      </div>
    </div>
  );
}

export function DiffInspector({
  result,
  callee,
  caller,
  diff,
}: DiffInspectorProps) {
  if (!result || !callee || !caller) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 text-sm text-slate-400">
        Select a node or edge in the blast radius graph to inspect contract drift and diffs.
      </div>
    );
  }

  const hypothesis = result.hypothesis;
  const beforeCode = diff?.before_code ?? callee.source_code;
  const afterCode = diff?.after_code ?? callee.source_code;

  return (
    <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/60 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
        <div>
          <div className="font-mono text-xs text-slate-400">
            {caller.symbol_id} &rarr; {callee.symbol_id}
          </div>
          <h2 className="mt-0.5 text-base font-semibold text-slate-100">
            Contract Drift &amp; Side-by-Side Diff
          </h2>
        </div>
        <div className="flex items-center gap-2">
          {hypothesis?.drift_category && (
            <span className="rounded-md border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-xs text-slate-200">
              {hypothesis.drift_category}
            </span>
          )}
          {hypothesis && (
            <span className="rounded-md border border-sky-500/40 bg-sky-500/10 px-2 py-0.5 font-mono text-xs text-sky-300">
              conf {(hypothesis.confidence * 100).toFixed(0)}%
            </span>
          )}
        </div>
      </div>

      {hypothesis && (
        <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 text-sm text-slate-200">
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Violated Assumption
          </div>
          {hypothesis.violated_assumption}
        </div>
      )}

      {renderSideBySideLines(beforeCode, afterCode)}

      <div className="overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
        <div className="border-b border-slate-800 bg-slate-900/70 px-3 py-1.5 font-mono text-[11px] font-semibold text-sky-300">
          UPSTREAM CALLER: {caller.symbol_id}
        </div>
        <pre className="overflow-x-auto p-3 font-mono text-xs leading-5 text-slate-300">
          {caller.source_code}
        </pre>
      </div>
    </div>
  );
}
