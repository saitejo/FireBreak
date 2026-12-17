import { useCallback, useEffect, useRef, useState } from 'react';
import { Shield, Wifi, WifiOff, Radar, Swords, BookCheck, Plug, AlertTriangle } from 'lucide-react';
import { api, wsUrl } from './api';
import type { Incident, LiveEvent, NodeStatus, Overview } from './types';
import { THREAT_LABELS } from './types';
import { TryIt } from './components/TryIt';
import { Feed } from './components/Feed';
import { Arena } from './components/Arena';
import { RulesMemory } from './components/RulesMemory';
import { Connect } from './components/Connect';
import { Button, Card, DecisionBadge, Stat, timeAgo } from './components/ui';

type Tab = 'live' | 'arena' | 'rules' | 'connect';
const TABS: { id: Tab; label: string; icon: typeof Radar }[] = [
  { id: 'live', label: 'Live protection', icon: Radar },
  { id: 'arena', label: 'Red vs Blue', icon: Swords },
  { id: 'rules', label: 'Rules & memory', icon: BookCheck },
  { id: 'connect', label: 'Connect an agent', icon: Plug },
];
const AGENT_NODE: Record<string, string> = { support: 'support', billing: 'billing', ops: 'ops' };

export function App() {
  const [tab, setTab] = useState<Tab>('live');
  const [wsConnected, setWsConnected] = useState(false);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [events, setEvents] = useState<LiveEvent[]>([]);
  const [nodeStatuses, setNodeStatuses] = useState<Record<string, NodeStatus>>({});
  const [activeTarget, setActiveTarget] = useState<string | null>(null);
  const [lastEventLabel, setLastEventLabel] = useState('Waiting for traffic…');
  const [tick, setTick] = useState(0);
  const refreshTimer = useRef<number | undefined>(undefined);

  const refresh = useCallback(() => {
    window.clearTimeout(refreshTimer.current);
    refreshTimer.current = window.setTimeout(async () => {
      try {
        const [o, inc] = await Promise.all([api.overview(), api.incidents()]);
        setOverview(o);
        setIncidents(inc);
        setTick((t) => t + 1);
      } catch {
        /* backend restarting */
      }
    }, 250);
  }, []);

  const onEvent = useCallback(
    (ev: LiveEvent) => {
      setEvents((prev) => [ev, ...prev].slice(0, 300));
      if (ev.type === 'MEMORY_OP') return;
      setLastEventLabel(ev.message);
      const target = typeof ev.target === 'string' ? AGENT_NODE[ev.target] : typeof ev.agent === 'string' ? AGENT_NODE[ev.agent] : undefined;
      if (target) setActiveTarget(target);
      switch (ev.type) {
        case 'ATTACK_START':
          setNodeStatuses({ ingress: 'active', gate: 'active', ...(target ? { [target]: 'active' } : {}) });
          break;
        case 'BLOCKED':
          setNodeStatuses({ ingress: 'active', gate: 'blocked' });
          break;
        case 'BREACH':
          setNodeStatuses({ ingress: 'breach', gate: 'breach', db: 'breach', ...(target ? { [target]: 'breach' } : {}) });
          break;
        case 'POLICY_CHANGE':
        case 'HERD_IMMUNITY':
          setNodeStatuses({ gate: 'immune', band: 'immune', support: 'immune', billing: 'immune', ops: 'immune' });
          break;
        case 'DECISION':
          setNodeStatuses(
            ev.decision === 'BLOCK' || ev.decision === 'REVIEW'
              ? { ingress: 'active', gate: 'blocked' }
              : { ingress: 'active', gate: 'active', ...(target ? { [target]: 'active' } : {}) }
          );
          break;
      }
      if (['ROUND_COMPLETE', 'POLICY_CHANGE', 'GATE_PASS', 'GATE_REJECT', 'BREACH', 'DECISION'].includes(ev.type)) refresh();
    },
    [refresh]
  );

  useEffect(() => {
    refresh();
    api.feed().then((f) => setEvents(f.reverse())).catch(() => undefined);
    let active = true;
    let timer: number | undefined;
    let ws: WebSocket | null = null;
    const connect = () => {
      if (!active) return;
      ws = new WebSocket(wsUrl());
      ws.onopen = () => active && setWsConnected(true);
      ws.onclose = () => {
        if (!active) return;
        setWsConnected(false);
        timer = window.setTimeout(connect, 2500);
      };
      ws.onmessage = (m) => {
        try {
          onEvent(JSON.parse(m.data) as LiveEvent);
        } catch {
          /* ignore */
        }
      };
    };
    connect();
    return () => {
      active = false;
      window.clearTimeout(timer);
      ws?.close();
    };
  }, [onEvent, refresh]);

  const live = overview?.live_24h;
  const blocked = live?.by_decision.BLOCK ?? 0;
  const held = live?.by_decision.REVIEW ?? 0;
  const rounds = overview?.arena.rounds ?? [];
  const lastRound = rounds[rounds.length - 1];

  return (
    <div className="min-h-screen bg-[#0a0c10] text-slate-100 flex flex-col">
      <header className="border-b border-slate-800/90 bg-[#0c0f16]/95 px-5 py-3 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600/20 border border-indigo-500/40 text-indigo-400">
            <Shield className="h-4 w-4" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-sm font-bold tracking-tight text-white">FIREBREAK</h1>
              <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">Adaptive firewall for AI agents</span>
            </div>
            <p className="text-[11px] text-slate-400">Red Team vs Blue Team &bull; Hindsight memory &bull; Band AI alerts</p>
          </div>
        </div>

        <div className="flex items-center gap-4 text-xs">
          <div className="flex items-center gap-3 rounded-lg border border-slate-800 bg-[#11151e] px-3 py-1.5">
            <div>
              <span className="text-slate-500 mr-1.5">Attacks through:</span>
              <span className="font-mono font-bold text-rose-400">{lastRound ? `${lastRound.asr}%` : '—'}</span>
            </div>
            <span className="text-slate-700">|</span>
            <div>
              <span className="text-slate-500 mr-1.5">Legit allowed:</span>
              <span className="font-mono font-bold text-emerald-400">{lastRound ? `${lastRound.lpr}%` : '100%'}</span>
            </div>
            <span className="text-slate-700">|</span>
            <div>
              <span className="text-slate-500 mr-1.5">Policy:</span>
              <span className="font-mono font-bold text-indigo-300">v{overview?.policy_version ?? '…'}</span>
            </div>
          </div>
          <div
            className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium border ${
              wsConnected ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300' : 'border-amber-500/40 bg-amber-500/10 text-amber-300'
            }`}
          >
            {wsConnected ? <Wifi className="h-3 w-3" /> : <WifiOff className="h-3 w-3" />}
            {wsConnected ? 'Live' : 'Reconnecting…'}
          </div>
        </div>
      </header>

      <nav className="border-b border-slate-800/90 bg-[#0c0f16] px-5">
        <div className="max-w-[1680px] mx-auto flex gap-1 overflow-x-auto">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`inline-flex items-center gap-1.5 px-3 py-2.5 text-xs font-medium border-b-2 transition cursor-pointer whitespace-nowrap ${
                tab === t.id ? 'border-indigo-400 text-white' : 'border-transparent text-slate-400 hover:text-slate-200'
              }`}
            >
              <t.icon className="h-3.5 w-3.5" />
              {t.label}
              {t.id === 'rules' && (overview?.pending_approval ?? 0) > 0 && (
                <span className="ml-1 rounded-full bg-amber-500/20 border border-amber-500/40 px-1.5 text-[10px] text-amber-300">{overview?.pending_approval}</span>
              )}
            </button>
          ))}
        </div>
      </nav>

      <main className="flex-1 p-4 max-w-[1680px] w-full mx-auto">
        {tab === 'live' && (
          <div className="flex flex-col gap-4">
            <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
              <Stat label="Checks (24h)" value={live?.total ?? 0} />
              <Stat label="Blocked" value={blocked} tone="rose" />
              <Stat label="Held for review" value={held} tone="amber" />
              <Stat label="Latency p95" value={`${live?.p95_ms ?? 0} ms`} tone="indigo" />
              <Stat label="Rules learned" value={overview?.learned_active ?? 0} tone="emerald" hint={`${overview?.core_rules ?? 0} built-in rules plus learned rules`} />
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
              <div className="lg:col-span-7 flex flex-col gap-4">
                <TryIt onChange={refresh} />
              </div>
              <div className="lg:col-span-5 flex flex-col gap-4">
                <Card
                  title="Recent incidents"
                  icon={<AlertTriangle className="h-3.5 w-3.5 text-amber-300" />}
                  subtitle="Every block or miss is kept, redacted, as evidence."
                  right={
                    (overview?.pending_approval ?? 0) > 0 ? (
                      <Button tone="primary" onClick={() => setTab('rules')}>
                        {overview?.pending_approval} rule(s) to approve
                      </Button>
                    ) : undefined
                  }
                >
                  <ul className="space-y-1.5 max-h-[420px] overflow-y-auto">
                    {incidents.length === 0 && <li className="text-xs text-slate-500">No incidents yet.</li>}
                    {incidents.slice(0, 40).map((i) => (
                      <li key={i.id} className="rounded-lg border border-slate-800 bg-[#11151e] px-2.5 py-1.5">
                        <div className="flex items-center gap-2 text-[11px]">
                          <DecisionBadge decision={i.detected ? 'BLOCK' : 'ALLOW'} />
                          <span className="text-slate-200">{THREAT_LABELS[i.threat_class] ?? i.threat_class}</span>
                          <span className="text-slate-500">
                            · {i.agent} · {i.origin}
                          </span>
                          <span className="ml-auto text-slate-500">{timeAgo(i.ts)}</span>
                        </div>
                        <div className="text-[11px] text-slate-400 truncate font-mono" title={i.excerpt}>
                          {i.excerpt}
                        </div>
                        {i.rule_id && <div className="text-[10px] text-indigo-300">→ {i.rule_id} ({i.status})</div>}
                      </li>
                    ))}
                  </ul>
                </Card>
              </div>
            </div>
            <Feed events={events} />
          </div>
        )}
        {tab === 'arena' && (
          <Arena
            rounds={rounds}
            running={!!overview?.arena.running}
            events={events}
            nodeStatuses={nodeStatuses}
            activeTarget={activeTarget}
            lastEventLabel={lastEventLabel}
            llmAvailable={!!overview?.integrations.groq}
            onChange={refresh}
          />
        )}
        {tab === 'rules' && <RulesMemory overview={overview} tick={tick} onChange={refresh} />}
        {tab === 'connect' && <Connect overview={overview} />}
      </main>
    </div>
  );
}

export default App;
