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

const STATUS_DOT_COLOR: Record<VerificationStatus, string> = {
  verified_regression: "#DC2626",
  unverified_hypothesis: "#D97706",
  safe_caller: "#6B7280",
};

const STATUS_LABELS: Record<VerificationStatus, string> = {
  verified_regression: "Verified",
  unverified_hypothesis: "Unverified",
  safe_caller: "Safe",
};

function SymbolCardNode({ data }: NodeProps<Node<SymbolCardData>>) {
  const { symbol, status, hopDistance, isSelected } = data;
  const dotColor = status ? STATUS_DOT_COLOR[status] : "#71717a";

  return (
    <div
      className={[
        "w-64 rounded-md border bg-[#0d1117] px-3 py-2.5 transition-colors",
        isSelected
          ? "border-zinc-300"
          : symbol.is_modified
            ? "border-zinc-500"
            : "border-zinc-800 hover:border-zinc-700",
      ].join(" ")}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="!h-2 !w-2 !border-zinc-950 !bg-zinc-500"
      />
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <span
            className="h-2 w-2 shrink-0 rounded-full"
            style={{
              backgroundColor: symbol.is_modified ? "#f4f4f5" : dotColor,
            }}
          />
          <span className="truncate font-mono text-xs font-medium text-zinc-100">
            {symbol.name}
          </span>
        </div>
        {symbol.is_modified ? (
          <span className="shrink-0 rounded-md border border-zinc-700 bg-zinc-900 px-1.5 py-0.5 font-mono text-[10px] text-zinc-300">
            Modified
          </span>
        ) : status ? (
          <span className="shrink-0 rounded-md border border-zinc-800 bg-zinc-900/80 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
            {hopDistance ? `${hopDistance}-hop` : STATUS_LABELS[status]}
          </span>
        ) : null}
      </div>
      <div className="mt-1 truncate pl-4 font-mono text-[11px] text-zinc-500">
        {symbol.file_path}:{symbol.start_line}
      </div>
      <Handle
        type="source"
        position={Position.Right}
        className="!h-2 !w-2 !border-zinc-950 !bg-zinc-500"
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
    const ROW_SPACING = 155;
    const maxRows = Math.max(colHop2.length, colHop1.length, colModified.length, 1);

    const makeColumn = (items: SymbolNode[], x: number): Node<SymbolCardData>[] => {
      const colOffset = ((maxRows - items.length) * ROW_SPACING) / 2;
      return items.map((sym, idx) => {
        const res = resultByCaller.get(sym.symbol_id);
        const isSelected =
          selectedResult?.caller_id === sym.symbol_id ||
          (sym.is_modified && selectedResult?.callee_id === sym.symbol_id);
        return {
          id: sym.symbol_id,
          type: "symbolCard",
          position: { x, y: colOffset + idx * ROW_SPACING + 40 },
          data: {
            symbol: sym,
            status: res?.status,
            hopDistance: hopByCaller.get(sym.symbol_id),
            isSelected: Boolean(isSelected),
          },
        };
      });
    };

    const hasHop2 = colHop2.length > 0;
    const nodes: Node<SymbolCardData>[] = [
      ...makeColumn(colHop2, 40),
      ...makeColumn(colHop1, hasHop2 ? 390 : 80),
      ...makeColumn(colModified, hasHop2 ? 750 : 440),
    ];

    const edges: Edge[] = report.edges.map((edge) => {
      const res = resultByCaller.get(edge.caller_id);
      const status: VerificationStatus = res?.status ?? "unverified_hypothesis";
      const color = STATUS_DOT_COLOR[status];
      const isSelected = res?.pair_id === selectedPairId;
      return {
        id: `${edge.caller_id}->${edge.callee_id}`,
        source: edge.caller_id,
        target: edge.callee_id,
        animated: status === "verified_regression",
        label: `${edge.hop_distance}-hop · L${edge.call_site_line}`,
        labelStyle: { fill: "#a1a1aa", fontSize: 11, fontFamily: "ui-monospace, monospace" },
        labelBgStyle: { fill: "#09090b", fillOpacity: 0.95 },
        labelBgPadding: [6, 3],
        labelBgBorderRadius: 4,
        markerEnd: { type: MarkerType.ArrowClosed, color },
        style: {
          stroke: color,
          strokeWidth: isSelected ? 2.5 : status === "verified_regression" ? 1.8 : 1.3,
          strokeDasharray: status === "unverified_hypothesis" ? "5 4" : undefined,
        },
      };
    });

    return { flowNodes: nodes, flowEdges: edges };
  }, [report, selectedPairId]);

  const selectBySymbolId = (symbolId: string) => {
    const match =
      report.results.find((r) => r.caller_id === symbolId) ??
      report.results.find(
        (r) => r.callee_id === symbolId && r.status === "verified_regression",
      ) ??
      report.results.find((r) => r.callee_id === symbolId);
    if (match) {
      onSelectPair(match.pair_id);
    }
  };

  return (
    <div className="relative h-full w-full rounded-md border border-zinc-800 bg-[#09090b]">
      <div className="pointer-events-none absolute left-3 top-3 z-10 flex flex-wrap gap-3 rounded-md border border-zinc-800 bg-[#0d1117]/95 px-3 py-1.5 text-[11px] text-zinc-400">
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-full bg-[#DC2626]" />
          Verified Regression
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-full bg-[#D97706]" />
          Unverified
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-full bg-[#6B7280]" />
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
        <Background color="#18181b" gap={20} />
        <Controls className="!rounded-md !border !border-zinc-800 !bg-zinc-900" />
        <MiniMap
          pannable
          zoomable
          bgColor="#0d1117"
          maskColor="rgba(9, 9, 11, 0.72)"
          nodeStrokeWidth={1.5}
          nodeStrokeColor="#52525b"
          nodeColor={(n) => {
            const data = n.data as SymbolCardData | undefined;
            if (data?.symbol?.is_modified) return "#e4e4e7";
            if (data?.status) return STATUS_DOT_COLOR[data.status];
            return "#52525b";
          }}
          className="!rounded-md !border !border-zinc-800 !bg-[#0d1117]"
        />
      </ReactFlow>
    </div>
  );
}
