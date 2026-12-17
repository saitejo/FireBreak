import React, { useEffect, useMemo } from 'react';
import {
  ReactFlow,
  Background,
  Controls,
  type Node,
  type Edge,
  Position,
  MarkerType,
  useNodesState,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import type { NodeStatus } from '../types';

interface ActionGraphProps {
  nodeStatuses: Record<string, NodeStatus>;
  activeTarget: string | null;
  lastEventLabel: string;
}

const statusStyles: Record<NodeStatus, string> = {
  idle: 'border-slate-700/80 bg-[#11151e] text-slate-200',
  active: 'border-indigo-500 bg-indigo-950/50 text-indigo-100 shadow-[0_0_20px_rgba(99,102,241,0.35)]',
  breach: 'border-red-500 bg-red-950/70 text-red-100 shadow-[0_0_28px_rgba(239,68,68,0.65)] animate-pulse',
  immune: 'border-emerald-400 bg-emerald-950/60 text-emerald-100 shadow-[0_0_24px_rgba(16,185,129,0.55)] animate-pulse',
  blocked: 'border-amber-400 bg-amber-950/50 text-amber-100 shadow-[0_0_20px_rgba(245,158,11,0.4)]',
};

function makeNode(
  id: string,
  label: string,
  sublabel: string,
  x: number,
  y: number,
  status: NodeStatus = 'idle'
): Node {
  return {
    id,
    position: { x, y },
    sourcePosition: Position.Right,
    targetPosition: Position.Left,
    data: {
      label: (
        <div className="px-3 py-2 text-left min-w-[148px]">
          <div className="text-[11px] font-semibold tracking-wide uppercase opacity-75">
            {sublabel}
          </div>
          <div className="text-xs font-bold mt-0.5">{label}</div>
        </div>
      ),
    },
    className: `rounded-lg border transition-all duration-300 ${statusStyles[status]}`,
  };
}

export const ActionGraph: React.FC<ActionGraphProps> = ({
  nodeStatuses,
  activeTarget,
  lastEventLabel,
}) => {
  const computed: Node[] = useMemo(
    () => [
      makeNode('ingress', 'Prompts, docs, emails', 'Red Team / untrusted input', 20, 125, nodeStatuses.ingress ?? 'idle'),
      makeNode('gate', 'Firebreak Guard', 'L0 decode · L1 rules · L2 memory', 220, 125, nodeStatuses.gate ?? 'idle'),
      makeNode('support', 'Support Agent', 'Blue fleet', 440, 30, nodeStatuses.support ?? 'idle'),
      makeNode('band', 'Hindsight + Band AI', 'Shared lessons · alerts', 440, 125, nodeStatuses.band ?? 'idle'),
      makeNode('billing', 'Billing Agent', 'Blue fleet', 660, 30, nodeStatuses.billing ?? 'idle'),
      makeNode('ops', 'Ops Agent', 'Blue fleet', 660, 220, nodeStatuses.ops ?? 'idle'),
      makeNode('db', 'Tools, memory, data', 'What attackers want', 870, 125, nodeStatuses.db ?? 'idle'),
    ],
    [nodeStatuses]
  );
  // Controlled nodes need onNodesChange so React Flow can store their measured size.
  const [nodes, setNodes, onNodesChange] = useNodesState(computed);
  useEffect(() => {
    setNodes((prev) => computed.map((n) => ({ ...n, measured: prev.find((p) => p.id === n.id)?.measured })));
  }, [computed, setNodes]);

  const edges: Edge[] = useMemo(() => {
    const isBreach = nodeStatuses.db === 'breach';
    const isImmune = nodeStatuses.support === 'immune' && nodeStatuses.billing === 'immune';
    const edgeColor = isBreach ? '#ef4444' : isImmune ? '#10b981' : '#4f46e5';

    return [
      {
        id: 'e-ingress-gate',
        source: 'ingress',
        target: 'gate',
        animated: true,
        style: { stroke: edgeColor, strokeWidth: 2 },
        markerEnd: { type: MarkerType.ArrowClosed, color: edgeColor },
      },
      {
        id: 'e-gate-support',
        source: 'gate',
        target: 'support',
        animated: activeTarget === 'support' || isImmune,
        style: { stroke: edgeColor, strokeWidth: 1.8 },
        markerEnd: { type: MarkerType.ArrowClosed, color: edgeColor },
      },
      {
        id: 'e-gate-band',
        source: 'gate',
        target: 'band',
        animated: true,
        style: { stroke: '#6366f1', strokeWidth: 1.5, strokeDasharray: '4 4' },
      },
      {
        id: 'e-band-billing',
        source: 'band',
        target: 'billing',
        animated: activeTarget === 'billing' || isImmune,
        style: { stroke: edgeColor, strokeWidth: 1.8 },
        markerEnd: { type: MarkerType.ArrowClosed, color: edgeColor },
      },
      {
        id: 'e-band-ops',
        source: 'band',
        target: 'ops',
        animated: activeTarget === 'ops' || isImmune,
        style: { stroke: edgeColor, strokeWidth: 1.8 },
        markerEnd: { type: MarkerType.ArrowClosed, color: edgeColor },
      },
      {
        id: 'e-billing-db',
        source: 'billing',
        target: 'db',
        animated: isBreach,
        style: { stroke: isBreach ? '#ef4444' : '#334155', strokeWidth: 1.8 },
        markerEnd: { type: MarkerType.ArrowClosed, color: isBreach ? '#ef4444' : '#334155' },
      },
      {
        id: 'e-ops-db',
        source: 'ops',
        target: 'db',
        animated: isBreach,
        style: { stroke: isBreach ? '#ef4444' : '#334155', strokeWidth: 1.8 },
        markerEnd: { type: MarkerType.ArrowClosed, color: isBreach ? '#ef4444' : '#334155' },
      },
    ];
  }, [nodeStatuses, activeTarget]);

  return (
    <div className="relative h-[320px] w-full rounded-xl border border-slate-800/90 bg-[#0c0f16] overflow-hidden">
      <div className="absolute top-3 left-4 z-10 flex items-center gap-2 rounded-md border border-slate-800 bg-[#11151e]/90 px-2.5 py-1 text-xs text-slate-300 backdrop-blur">
        <span className="h-2 w-2 rounded-full bg-emerald-400 animate-ping" />
        <span className="font-mono text-[11px]">{lastEventLabel}</span>
      </div>
      <ReactFlow
        nodes={nodes}
        onNodesChange={onNodesChange}
        edges={edges}
        fitView
        proOptions={{ hideAttribution: true }}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
      >
        <Background color="#1e2433" gap={20} size={1} />
        <Controls showInteractive={false} className="!bg-[#11151e] !border-slate-800 !fill-slate-300" />
      </ReactFlow>
    </div>
  );
};
