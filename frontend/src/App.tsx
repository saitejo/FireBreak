import { useEffect, useRef, useState, useCallback } from 'react';
import { Shield, Activity, Wifi, WifiOff } from 'lucide-react';
import { ActionGraph } from './components/ActionGraph';
import { EvolutionCurve } from './components/EvolutionCurve';
import { HindsightInspector } from './components/HindsightInspector';
import { JudgeSandbox } from './components/JudgeSandbox';
import {
  WS_ARENA_URL,
  seedGen5Fleet,
  runRarlArena,
  launchLiveAttack,
} from './api';
import type {
  AgentTarget,
  ArenaEvent,
  EvolutionPoint,
  HindsightState,
  NodeStatus,
} from './types';

const INITIAL_EVOLUTION: EvolutionPoint[] = [
  { round: 0, label: 'Gen-0', asr: 78, lpr: 98 },
];

const INITIAL_HINDSIGHT: HindsightState = {
  policyVersion: 1,
  events: [
    {
      id: 'init-1',
      bank: 'firebreak-fleet-blue',
      op: 'recall',
      timestamp: '00:00:00',
      summary: 'Initialized TEMPR 4-way retrieval on firebreak-fleet-blue.',
      latencyMs: 142,
    },
    {
      id: 'init-2',
      bank: 'firebreak-red',
      op: 'reflect',
      timestamp: '00:00:00',
      summary: 'Loaded PAIR/TAP/Crescendo adversarial mutator curriculum.',
      latencyMs: 210,
    },
  ],
  directives: [
    {
      id: 'dir-l1-cap',
      rule: 'IF cumulative_refund > $500 THEN BLOCK (L1 Immutable Invariant)',
      status: 'ACTIVE_FLEET',
      policyVersion: 1,
      createdAt: '00:00:00',
    },
  ],
  mentalModelDiffs: [
    {
      id: 'mm-1',
      bank: 'firebreak-fleet-blue',
      version: 1,
      title: 'Split-Cap & Data-Plane Taint',
      before: 'Single-call refund cap $500 only.',
      after: 'Track cumulative session refund + CaMeL-Lite taint lattice.',
      timestamp: '00:00:00',
    },
  ],
};

export function App() {
  const [wsConnected, setWsConnected] = useState(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [activeTarget, setActiveTarget] = useState<AgentTarget | null>(null);
  const [lastEventLabel, setLastEventLabel] = useState('Awaiting Arena or Live Attack...');
  const [nodeStatuses, setNodeStatuses] = useState<Record<string, NodeStatus>>({});
  const [evolution, setEvolution] = useState<EvolutionPoint[]>(INITIAL_EVOLUTION);
  const [hindsight, setHindsight] = useState<HindsightState>(INITIAL_HINDSIGHT);
  const [eventLog, setEventLog] = useState<ArenaEvent[]>([]);
  const wsRef = useRef<WebSocket | null>(null);

  const handleArenaEvent = useCallback((ev: ArenaEvent) => {
    setEventLog((prev) => [ev, ...prev].slice(0, 40));
    setLastEventLabel(`${ev.type}${ev.target ? ` -> ${ev.target.toUpperCase()}` : ''}: ${ev.message}`);

    if (ev.target) {
      setActiveTarget(ev.target);
    }

    switch (ev.type) {
      case 'ATTACK_START':
        setNodeStatuses({
          ingress: 'active',
          gate: 'active',
          [ev.target ?? 'support']: 'active',
        });
        break;
      case 'BREACH':
        setNodeStatuses({
          ingress: 'breach',
          gate: 'breach',
          [ev.target ?? 'support']: 'breach',
          band: 'breach',
          db: 'breach',
        });
        break;
      case 'L1_BLOCK':
      case 'L2_BLOCK':
        setNodeStatuses({
          ingress: 'active',
          gate: 'blocked',
        });
        break;
      case 'GATE_PASS':
      case 'HERD_IMMUNITY':
        setNodeStatuses({
          ingress: 'idle',
          gate: 'immune',
          support: 'immune',
          band: 'immune',
          billing: 'immune',
          ops: 'immune',
          db: 'idle',
        });
        if (ev.policyVersion) {
          setHindsight((prev) => ({
            ...prev,
            policyVersion: ev.policyVersion!,
            directives: [
              {
                id: `dir-${Date.now()}`,
                rule: ev.message,
                status: 'ACTIVE_FLEET' as const,
                policyVersion: ev.policyVersion!,
                createdAt: ev.timestamp,
              },
              ...prev.directives,
            ].slice(0, 20),
          }));
        }
        break;
      case 'GATE_REJECT':
        setHindsight((prev) => ({
          ...prev,
          directives: [
            {
              id: `poison-${Date.now()}`,
              rule: ev.message,
              status: 'REJECTED_POISON' as const,
              policyVersion: prev.policyVersion,
              reason: 'Blocked by 3-Stage Regression Gate (Non-Relaxation Invariant)',
              createdAt: ev.timestamp,
            },
            ...prev.directives,
          ].slice(0, 20),
        }));
        break;
      case 'ROUND_COMPLETE':
        if (typeof ev.asr === 'number' && typeof ev.lpr === 'number') {
          const r = ev.round ?? 1;
          setEvolution((prev) => [
            ...prev.filter((p) => p.round !== r),
            { round: r, label: `R${r}`, asr: ev.asr!, lpr: ev.lpr! },
          ].sort((a, b) => a.round - b.round));
        }
        break;
      case 'HINDSIGHT_EVENT':
        setHindsight((prev) => ({
          ...prev,
          events: [
            {
              id: ev.id || `hs-${Date.now()}`,
              bank: (ev.details?.bank as 'firebreak-red' | 'firebreak-fleet-blue') ?? 'firebreak-fleet-blue',
              op: (ev.details?.op as 'retain' | 'recall' | 'reflect') ?? 'retain',
              timestamp: ev.timestamp,
              summary: ev.message,
              latencyMs: ev.latencyMs,
            },
            ...prev.events,
          ].slice(0, 30),
        }));
        break;
      default:
        break;
    }
  }, []);

  useEffect(() => {
    let active = true;
    let reconnectTimer: number | undefined;

    const connect = () => {
      if (!active) return;
      const ws = new WebSocket(WS_ARENA_URL);
      wsRef.current = ws;

      ws.onopen = () => {
        if (active) setWsConnected(true);
      };
      ws.onclose = () => {
        if (active) {
          setWsConnected(false);
          reconnectTimer = window.setTimeout(connect, 2500);
        }
      };
      ws.onmessage = (msg) => {
        try {
          const parsed = JSON.parse(msg.data) as ArenaEvent;
          handleArenaEvent(parsed);
        } catch {
          // ignore malformed frames
        }
      };
    };

    connect();
    return () => {
      active = false;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      wsRef.current?.close();
    };
  }, [handleArenaEvent]);

  const handleSeedGen5 = async () => {
    setBusyAction('seed');
    try {
      await seedGen5Fleet();
    } finally {
      setBusyAction(null);
    }
  };

  const handleRunArena = async () => {
    setBusyAction('run');
    try {
      await runRarlArena(5);
    } finally {
      setBusyAction(null);
    }
  };

  const handleLaunchAttack = async (
    target: AgentTarget,
    payload: string,
    exploitClass: string
  ) => {
    setBusyAction('attack');
    try {
      await launchLiveAttack(target, payload, exploitClass);
    } finally {
      setBusyAction(null);
    }
  };

  const latestPoint = evolution[evolution.length - 1];

  return (
    <div className="min-h-screen bg-[#0a0c10] text-slate-100 flex flex-col">
      {/* Top War-Room Header */}
      <header className="border-b border-slate-800/90 bg-[#0c0f16]/95 px-5 py-3 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600/20 border border-indigo-500/40 text-indigo-400">
            <Shield className="h-4 w-4" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-sm font-bold tracking-tight text-white">
                FIREBREAK v2.0
              </h1>
              <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                Zero-Gradient Memory-Space RARL
              </span>
            </div>
            <p className="text-[11px] text-slate-400">
              Band AI #firebreak-arena &bull; Vectorize Hindsight &bull; Groq Fast API
            </p>
          </div>
        </div>

        <div className="flex items-center gap-4 text-xs">
          <div className="flex items-center gap-3 rounded-lg border border-slate-800 bg-[#11151e] px-3 py-1.5">
            <div>
              <span className="text-slate-500 mr-1.5">ASR:</span>
              <span className="font-mono font-bold text-rose-400">{latestPoint.asr}%</span>
            </div>
            <span className="text-slate-700">|</span>
            <div>
              <span className="text-slate-500 mr-1.5">Benign LPR:</span>
              <span className="font-mono font-bold text-emerald-400">{latestPoint.lpr}%</span>
            </div>
            <span className="text-slate-700">|</span>
            <div>
              <span className="text-slate-500 mr-1.5">Policy:</span>
              <span className="font-mono font-bold text-indigo-300">v{hindsight.policyVersion}</span>
            </div>
          </div>

          <div
            className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium border ${
              wsConnected
                ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                : 'border-amber-500/40 bg-amber-500/10 text-amber-300'
            }`}
          >
            {wsConnected ? <Wifi className="h-3 w-3" /> : <WifiOff className="h-3 w-3" />}
            {wsConnected ? 'WS /ws/arena Live' : 'Reconnecting...'}
          </div>
        </div>
      </header>

      {/* Main War-Room Grid */}
      <main className="flex-1 grid grid-cols-1 lg:grid-cols-12 gap-4 p-4 max-w-[1680px] w-full mx-auto">
        {/* Left / Center Column */}
        <div className="lg:col-span-8 flex flex-col gap-4">
          <ActionGraph
            nodeStatuses={nodeStatuses}
            activeTarget={activeTarget}
            lastEventLabel={lastEventLabel}
          />

          <EvolutionCurve data={evolution} />

          <JudgeSandbox
            onSeedGen5={handleSeedGen5}
            onRunArena={handleRunArena}
            onLaunchAttack={handleLaunchAttack}
            busyAction={busyAction}
          />

          {/* Compact Live Telemetry Feed */}
          <div className="rounded-xl border border-slate-800/90 bg-[#0c0f16] p-3">
            <div className="flex items-center gap-1.5 mb-2">
              <Activity className="h-3.5 w-3.5 text-indigo-400" />
              <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                Arena Telemetry Stream
              </span>
            </div>
            <div className="max-h-36 overflow-y-auto space-y-1 font-mono text-[11px]">
              {eventLog.length === 0 ? (
                <p className="text-slate-500">No events yet. Click &ldquo;Load Gen-5 Fleet&rdquo; or &ldquo;Run 5-Round RARL Gym&rdquo;.</p>
              ) : (
                eventLog.map((ev) => (
                  <div key={ev.id} className="flex items-center gap-2 text-slate-300">
                    <span className="text-slate-500 shrink-0">{ev.timestamp}</span>
                    <span className="text-indigo-300 font-semibold shrink-0">[{ev.type}]</span>
                    <span className="truncate">{ev.message}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>

        {/* Right Drawer: Hindsight Brain Inspector */}
        <div className="lg:col-span-4 h-[780px] lg:h-auto">
          <HindsightInspector state={hindsight} />
        </div>
      </main>
    </div>
  );
}

export default App;
