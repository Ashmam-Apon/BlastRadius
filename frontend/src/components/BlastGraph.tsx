import { useMemo } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type {
  BlastRadiusReport,
  SymbolNode,
  VerificationResult,
  VerificationStatus,
} from "../types/contracts";

interface SymbolCardData extends Record<string, unknown> {
  symbol: SymbolNode;
  status?: VerificationStatus;
  hopDistance?: number;
  isSelected: boolean;
}

const STATUS_COLORS: Record<
  VerificationStatus,
  { stroke: string; badge: string; border: string; label: string }
> = {
  verified_regression: {
    stroke: "#ef4444",
    badge: "bg-red-500/20 text-red-300 border-red-500/40",
    border: "border-red-500/70 shadow-red-950/50",
    label: "VERIFIED REGRESSION",
  },
  unverified_hypothesis: {
    stroke: "#f59e0b",
    badge: "bg-amber-500/20 text-amber-300 border-amber-500/40",
    border: "border-amber-500/60 shadow-amber-950/40",
    label: "UNVERIFIED",
  },
  safe_caller: {
    stroke: "#10b981",
    badge: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40",
    border: "border-emerald-500/50 shadow-emerald-950/30",
    label: "SAFE CALLER",
  },
};

function SymbolCardNode({ data }: NodeProps<Node<SymbolCardData>>) {
  const { symbol, status, hopDistance, isSelected } = data;
  const style = status ? STATUS_COLORS[status] : null;

  return (
    <div
      className={[
        "w-64 rounded-lg border bg-slate-900/95 px-3.5 py-2.5 shadow-lg transition-all",
        symbol.is_modified
          ? "border-violet-400 ring-2 ring-violet-500/30"
          : style
            ? style.border
            : "border-slate-700",
        isSelected ? "ring-2 ring-sky-400" : "",
      ].join(" ")}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="!h-2.5 !w-2.5 !border-slate-900 !bg-slate-400"
      />
      <div className="flex items-center justify-between gap-2">
        <span className="truncate font-mono text-xs font-semibold text-slate-100">
          {symbol.name}
        </span>
        {symbol.is_modified ? (
          <span className="shrink-0 rounded border border-violet-400/50 bg-violet-500/20 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-violet-200">
            Modified
          </span>
        ) : style ? (
          <span
            className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${style.badge}`}
          >
            {hopDistance ? `${hopDistance}-hop` : style.label}
          </span>
        ) : null}
      </div>
      <div className="mt-1 truncate font-mono text-[11px] text-slate-400">
        {symbol.file_path}:{symbol.start_line}
      </div>
      <Handle
        type="source"
        position={Position.Right}
        className="!h-2.5 !w-2.5 !border-slate-900 !bg-slate-400"
      />
    </div>
  );
}

const nodeTypes = { symbolCard: SymbolCardNode };

interface BlastGraphProps {
  report: BlastRadiusReport;
  selectedPairId: string | null;
  onSelectPair: (pairId: string) => void;
}

export function BlastGraph({
  report,
  selectedPairId,
  onSelectPair,
}: BlastGraphProps) {
  const { flowNodes, flowEdges } = useMemo(() => {
    const resultByCaller = new Map<string, VerificationResult>();
    for (const r of report.results) {
      resultByCaller.set(r.caller_id, r);
    }

    const hopByCaller = new Map<string, number>();
    for (const edge of report.edges) {
      const prev = hopByCaller.get(edge.caller_id);
      if (prev === undefined || edge.hop_distance < prev) {
        hopByCaller.set(edge.caller_id, edge.hop_distance);
      }
    }

    const colModified: SymbolNode[] = [];
    const colHop1: SymbolNode[] = [];
    const colHop2: SymbolNode[] = [];

    for (const node of report.nodes) {
      if (node.is_modified) {
        colModified.push(node);
      } else if (hopByCaller.get(node.symbol_id) === 2) {
        colHop2.push(node);
      } else {
        colHop1.push(node);
      }
    }

    const selectedResult = report.results.find((r) => r.pair_id === selectedPairId);

    const makeColumn = (items: SymbolNode[], x: number): Node<SymbolCardData>[] =>
      items.map((sym, idx) => {
        const res = resultByCaller.get(sym.symbol_id);
        const isSelected =
          selectedResult?.caller_id === sym.symbol_id ||
          (sym.is_modified && selectedResult?.callee_id === sym.symbol_id);
        return {
          id: sym.symbol_id,
          type: "symbolCard",
          position: { x, y: idx * 125 + 40 },
          data: {
            symbol: sym,
            status: res?.status,
            hopDistance: hopByCaller.get(sym.symbol_id),
            isSelected: Boolean(isSelected),
          },
        };
      });

    // Left-to-right call chain: 2-hop callers -> 1-hop callers -> modified callee.
    const hasHop2 = colHop2.length > 0;
    const nodes: Node<SymbolCardData>[] = [
      ...makeColumn(colHop2, 40),
      ...makeColumn(colHop1, hasHop2 ? 360 : 80),
      ...makeColumn(colModified, hasHop2 ? 680 : 400),
    ];

    const edges: Edge[] = report.edges.map((edge) => {
      const res = resultByCaller.get(edge.caller_id);
      const status: VerificationStatus = res?.status ?? "unverified_hypothesis";
      const color = STATUS_COLORS[status].stroke;
      const isSelected = res?.pair_id === selectedPairId;
      return {
        id: `${edge.caller_id}->${edge.callee_id}`,
        source: edge.caller_id,
        target: edge.callee_id,
        animated: status === "verified_regression",
        label: `${edge.hop_distance}-hop · L${edge.call_site_line}`,
        labelStyle: { fill: "#cbd5e1", fontSize: 11, fontFamily: "monospace" },
        labelBgStyle: { fill: "#0f172a", fillOpacity: 0.9 },
        markerEnd: { type: MarkerType.ArrowClosed, color },
        style: {
          stroke: color,
          strokeWidth: isSelected ? 3.2 : status === "verified_regression" ? 2.4 : 1.6,
          strokeDasharray: status === "unverified_hypothesis" ? "6 4" : undefined,
        },
      };
    });

    return { flowNodes: nodes, flowEdges: edges };
  }, [report, selectedPairId]);

  const selectBySymbolId = (symbolId: string) => {
    const match = report.results.find(
      (r) => r.caller_id === symbolId || r.callee_id === symbolId,
    );
    if (match) {
      onSelectPair(match.pair_id);
    }
  };

  return (
    <div className="relative h-full w-full rounded-xl border border-slate-800 bg-slate-950">
      <div className="pointer-events-none absolute left-3 top-3 z-10 flex flex-wrap gap-2 rounded-lg border border-slate-800 bg-slate-900/90 px-3 py-1.5 text-[11px] backdrop-blur">
        <span className="flex items-center gap-1.5 text-red-300">
          <span className="h-2 w-2 rounded-full bg-red-500" />
          Verified Regression
        </span>
        <span className="flex items-center gap-1.5 text-amber-300">
          <span className="h-2 w-2 rounded-full bg-amber-500" />
          Unverified Hypothesis
        </span>
        <span className="flex items-center gap-1.5 text-emerald-300">
          <span className="h-2 w-2 rounded-full bg-emerald-500" />
          Safe Caller
        </span>
      </div>
      <ReactFlow
        nodes={flowNodes}
        edges={flowEdges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.2 }}
        onNodeClick={(_evt, node) => selectBySymbolId(node.id)}
        onEdgeClick={(_evt, edge) => selectBySymbolId(edge.source)}
      >
        <Background color="#1e293b" gap={18} />
        <Controls className="!border-slate-700 !bg-slate-900 !text-slate-200" />
        <MiniMap
          pannable
          zoomable
          nodeColor={(n) =>
            (n.data as SymbolCardData).symbol.is_modified ? "#8b5cf6" : "#334155"
          }
          className="!border-slate-800 !bg-slate-900"
        />
      </ReactFlow>
    </div>
  );
}
