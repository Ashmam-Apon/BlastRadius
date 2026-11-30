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
      <div className="overflow-hidden rounded-md border border-zinc-800 bg-[#0d1117]">
        <div className="border-b border-zinc-800 bg-zinc-900/60 px-3 py-1.5 font-mono text-[11px] text-zinc-400">
          Base (before)
        </div>
        <pre className="overflow-x-auto p-2.5 font-mono text-xs leading-5">
          {beforeLines.map((line, i) => {
            const removed = !afterSet.has(line);
            return (
              <div
                key={`b-${i}`}
                className={
                  removed
                    ? "bg-red-950/40 px-1.5 text-red-200"
                    : "px-1.5 text-zinc-300"
                }
              >
                <span className="mr-3 inline-block w-5 select-none text-right text-zinc-600">
                  {i + 1}
                </span>
                <span className="mr-1.5 select-none text-zinc-500">
                  {removed ? "-" : " "}
                </span>
                {line || " "}
              </div>
            );
          })}
        </pre>
      </div>
      <div className="overflow-hidden rounded-md border border-zinc-800 bg-[#0d1117]">
        <div className="border-b border-zinc-800 bg-zinc-900/60 px-3 py-1.5 font-mono text-[11px] text-zinc-400">
          Head (modified)
        </div>
        <pre className="overflow-x-auto p-2.5 font-mono text-xs leading-5">
          {afterLines.map((line, i) => {
            const added = !beforeSet.has(line);
            return (
              <div
                key={`a-${i}`}
                className={
                  added
                    ? "bg-emerald-950/40 px-1.5 text-emerald-200"
                    : "px-1.5 text-zinc-300"
                }
              >
                <span className="mr-3 inline-block w-5 select-none text-right text-zinc-600">
                  {i + 1}
                </span>
                <span className="mr-1.5 select-none text-zinc-500">
                  {added ? "+" : " "}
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
      <div className="rounded-md border border-zinc-800 bg-[#0d1117] p-4 text-sm text-zinc-400">
        Select a node or edge in the blast radius graph to inspect diffs and verification results.
      </div>
    );
  }

  const hypothesis = result.hypothesis;
  const beforeCode = diff?.before_code ?? callee.source_code;
  const afterCode = diff?.after_code ?? callee.source_code;
  const isPreservedInvariant =
    result.status === "safe_caller" || !hypothesis?.has_drift;

  return (
    <div className="space-y-3 rounded-md border border-zinc-800 bg-[#0d1117] p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800 pb-3">
        <div>
          <div className="font-mono text-xs text-zinc-400">
            {caller.symbol_id} &rarr; {callee.symbol_id}
          </div>
          <h2 className="mt-0.5 text-sm font-medium text-zinc-100">
            Callee Diff &amp; Caller Context
          </h2>
        </div>
        {hypothesis?.drift_category && (
          <span className="rounded-md border border-zinc-700 bg-zinc-900 px-2 py-0.5 font-mono text-xs text-zinc-300">
            {hypothesis.drift_category}
          </span>
        )}
      </div>

      {hypothesis && (
        <div className="rounded-md border border-zinc-800 bg-zinc-950 p-3 text-sm text-zinc-200">
          <div className="mb-1 flex items-center gap-2">
            <span
              className="h-2 w-2 rounded-full"
              style={{
                backgroundColor: isPreservedInvariant
                  ? "#6B7280"
                  : result.status === "verified_regression"
                    ? "#DC2626"
                    : "#D97706",
              }}
            />
            <span className="text-xs font-medium text-zinc-300">
              {isPreservedInvariant ? "Preserved Invariant" : "Contract Analysis"}
            </span>
          </div>
          <p className="text-xs leading-5 text-zinc-300">
            {hypothesis.violated_assumption}
          </p>
        </div>
      )}

      {renderSideBySideLines(beforeCode, afterCode)}

      <div className="overflow-hidden rounded-md border border-zinc-800 bg-zinc-950">
        <div className="border-b border-zinc-800 bg-zinc-900/60 px-3 py-1.5 font-mono text-[11px] text-zinc-400">
          Upstream caller · {caller.symbol_id}
        </div>
        <pre className="overflow-x-auto p-3 font-mono text-xs leading-5 text-zinc-300">
          {caller.source_code}
        </pre>
      </div>
    </div>
  );
}
