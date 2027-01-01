import {
  Background, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, useEdgesState, useNodesState,
  type Connection, type Edge, type Node, type NodeProps,
} from "@xyflow/react";
import { useEffect, useMemo, useState } from "react";
import { positionsOf, toGraph } from "../graph";
import type { Onto } from "../types";
import Inspector from "./Inspector";

type ClsData = { label: string; role: string; columns: number; rows?: number; source?: string };

function ClassNode({ data, selected }: NodeProps<Node<ClsData>>) {
  return (
    <div className={`cls ${data.role} ${selected ? "sel" : ""}`}>
      <Handle type="target" position={Position.Left} />
      <div className="cls-head"><span className="badge">{data.role[0]?.toUpperCase()}</span>{data.label}</div>
      <div className="cls-meta">{data.columns} columns{data.rows !== undefined ? ` · ${data.rows.toLocaleString()} rows` : ""}</div>
      {data.source && <div className="cls-src">{data.source}</div>}
      <Handle type="source" position={Position.Right} />
    </div>
  );
}

const nodeTypes = { cls: ClassNode };

interface Props {
  onto: Onto;
  readOnly: boolean;
  edit: (op: string, args: Record<string, unknown>) => Promise<void>;
  setLocal: (o: Onto) => void;
}

export default function Graph({ onto, readOnly, edit, setLocal }: Props) {
  const [showSuggestions, setShowSuggestions] = useState(true);
  const graph = useMemo(() => toGraph(onto, showSuggestions), [onto, showSuggestions]);
  const [nodes, setNodes, onNodesChange] = useNodesState<Node<ClsData>>(graph.nodes as Node<ClsData>[]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [selected, setSelected] = useState<{ kind: "class" | "edge"; id: string } | null>(null);

  useEffect(() => {
    setNodes(graph.nodes as Node<ClsData>[]);
    setEdges(graph.edges.map((e) => ({ ...e, markerEnd: { type: MarkerType.ArrowClosed } })) as Edge[]);
  }, [graph, setNodes, setEdges]);

  const onConnect = (c: Connection) => {
    if (!readOnly && c.source && c.target && c.source !== c.target) edit("add_relationship", { domain: c.source, range: c.target });
  };
  const onReconnect = (old: Edge, c: Connection) => {
    const pid = (old.data as any)?.pid;
    if (readOnly || !pid) return;
    if (c.source && c.source !== old.source) edit("repoint", { pid, end: "source", new_class: c.source });
    else if (c.target && c.target !== old.target) edit("repoint", { pid, end: "target", new_class: c.target });
  };
  const onDragStop = () => setLocal({ ...onto, layout: { ...(onto.layout || {}), ...positionsOf(nodes) } });

  const open = (onto.suggested_relationships || []).filter((s) => s.status !== "rejected").length;
  return (
    <div className="graph-wrap">
      <div className="graph">
        <ReactFlow
          nodes={nodes} edges={edges} nodeTypes={nodeTypes}
          onNodesChange={onNodesChange} onEdgesChange={onEdgesChange}
          onNodeDragStop={readOnly ? undefined : onDragStop}
          onConnect={onConnect} onReconnect={readOnly ? undefined : onReconnect}
          onNodeClick={(_, n) => setSelected({ kind: "class", id: n.id })}
          onEdgeClick={(_, e) => setSelected({ kind: "edge", id: e.id })}
          onPaneClick={() => setSelected(null)}
          nodesDraggable={!readOnly} nodesConnectable={!readOnly} edgesReconnectable={!readOnly}
          fitView
        >
          <Background />
          <Controls />
          <MiniMap pannable zoomable />
        </ReactFlow>
        <div className="graph-legend">
          <label><input type="checkbox" checked={showSuggestions} onChange={(e) => setShowSuggestions(e.target.checked)} /> Show {open} suggested joins</label>
          {!readOnly && <span className="muted">Drag between cards to add a join; drag an arrow's end to repoint it.</span>}
        </div>
      </div>
      <Inspector onto={onto} selected={selected} readOnly={readOnly} edit={edit} />
    </div>
  );
}
