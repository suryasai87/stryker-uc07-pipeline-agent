// React Flow canvas used by the Legacy logic explorer and the Lineage graph (lazy-loaded chunk).
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { memo, useMemo } from "react";
import { useAppState } from "../context/AppState";

export interface GraphNode { id: string; label: string; sub?: string; badge?: string; color: string; x: number; y: number; focus?: boolean; dim?: boolean }
export interface GraphEdge { id: string; source: string; target: string; label?: string; color?: string; dashed?: boolean; animated?: boolean }

type Data = { label: string; sub?: string; badge?: string; color: string; focus?: boolean; dim?: boolean };

const Box = memo(function Box({ data, selected }: NodeProps<Node<Data>>) {
  return (
    <div className="rounded-lg border bg-card px-2.5 py-1.5 shadow-sm transition"
      style={{ borderColor: data.focus || selected ? data.color : "hsl(var(--border))", boxShadow: data.focus ? `0 0 0 2px ${data.color}55` : undefined,
        opacity: data.dim ? 0.45 : 1, width: 200 }}>
      <Handle type="target" position={Position.Left} style={{ background: data.color, width: 6, height: 6 }} />
      <div className="flex items-center gap-1.5">
        <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: data.color }} />
        <span className="truncate text-[11.5px] font-semibold text-foreground" title={data.label}>{data.label}</span>
      </div>
      {data.badge && <div className="mt-0.5 truncate text-[9.5px] font-bold uppercase tracking-wide" style={{ color: data.color }}>{data.badge}</div>}
      {data.sub && <div className="mt-0.5 line-clamp-2 text-[10px] leading-snug text-muted-foreground" title={data.sub}>{data.sub}</div>}
      <Handle type="source" position={Position.Right} style={{ background: data.color, width: 6, height: 6 }} />
    </div>
  );
});

const TYPES = { box: Box };

export default function FlowGraph({ nodes, edges, height = 520, onNodeClick, maxLabels = 30 }: {
  nodes: GraphNode[]; edges: GraphEdge[]; height?: number; onNodeClick?: (id: string) => void;
  /** edge labels are drawn only when the graph has at most this many edges (dense graphs stay readable) */
  maxLabels?: number;
}) {
  const { theme } = useAppState();
  const rfNodes = useMemo<Node<Data>[]>(() => nodes.map((n) => ({ id: n.id, type: "box", position: { x: n.x, y: n.y },
    data: { label: n.label, sub: n.sub, badge: n.badge, color: n.color, focus: n.focus, dim: n.dim } })), [nodes]);
  const rfEdges = useMemo<Edge[]>(() => edges.map((e) => ({
    id: e.id, source: e.source, target: e.target, label: edges.length <= maxLabels ? e.label : undefined, animated: e.animated ?? true,
    style: { stroke: e.color ?? "hsl(var(--muted-foreground))", strokeWidth: 1.4, strokeDasharray: e.dashed ? "5 4" : undefined },
    labelStyle: { fontSize: 9.5, fill: "hsl(var(--muted-foreground))" }, labelBgStyle: { fill: "hsl(var(--card))" },
    markerEnd: { type: MarkerType.ArrowClosed, color: e.color ?? "hsl(var(--muted-foreground))", width: 14, height: 14 },
  })), [edges]);
  return (
    <div style={{ height }} className="overflow-hidden rounded-lg border border-border bg-background/40" data-testid="flow-graph">
      {/* colorMode must follow the app theme: React Flow adds a .light / .dark class that our tokens also use */}
      <ReactFlow colorMode={theme} nodes={rfNodes} edges={rfEdges} nodeTypes={TYPES} fitView fitViewOptions={{ padding: 0.12 }} minZoom={0.2} maxZoom={1.8}
        nodesDraggable nodesConnectable={false} proOptions={{ hideAttribution: true }} onNodeClick={(_e, n) => onNodeClick?.(n.id)}>
        <Background gap={18} size={1} color="hsl(var(--border))" />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
