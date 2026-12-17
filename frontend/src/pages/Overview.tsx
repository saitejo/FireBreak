import React, { useEffect, useState } from 'react';
import { api } from '../api';
import { ActivityChart } from '../components/charts';
import { SystemMap } from '../components/SystemMap';
import { SAMPLE_TRAFFIC } from '../components/AttackSheet';
import type { Ctx } from '../App';
import type { Rule, SystemStats } from '../types';
import { THREAT_LABELS } from '../types';
import { timeAgo } from '../components/ui';

const AGENTS = [
  { id: 'support', name: 'Support', tools: 'lookup_order · issue_refund' },
  { id: 'billing', name: 'Billing', tools: 'issue_refund · send_email' },
  { id: 'ops', name: 'Account Ops', tools: 'update_tier · export_data' },
];

export const Overview: React.FC<{ ctx: Ctx }> = ({ ctx }) => {
  const { overview: o, tick, tokens, go, events } = ctx;
  const [system, setSystem] = useState<SystemStats | null>(null);
  const [simulating, setSimulating] = useState(false);
  const [hours, setHours] = useState(24);
  const [activity, setActivity] = useState<Awaited<ReturnType<typeof api.activity>>>([]);
  const [pending, setPending] = useState<Rule[]>([]);

  useEffect(() => {
    api.activity(hours).then(setActivity).catch(() => undefined);
  }, [hours, tick]);
  useEffect(() => {
    api.system().then(setSystem).catch(() => undefined);
  }, [tick]);
  const simulate = async () => {
    setSimulating(true);
    try {
      for (const t of SAMPLE_TRAFFIC) {
        await api.tryIt({ ...t, session_id: 'sample-traffic' });
        await new Promise((r) => setTimeout(r, 380));
      }
    } finally {
      setSimulating(false);
    }
  };
  useEffect(() => {
    api.rules().then((r) => setPending(r.learned.filter((x) => x.status === 'candidate'))).catch(() => undefined);
  }, [tick]);

  const live = o?.live_24h;
  const caught = (live?.by_decision.BLOCK ?? 0) + (live?.by_decision.REVIEW ?? 0);
  const rounds = o?.arena.rounds ?? [];
  const last = rounds[rounds.length - 1];
  const total = activity.reduce((n, a) => n + a.checks + a.exercise, 0);
  const topThreats = Object.entries(live?.by_threat ?? {}).sort((a, b) => b[1] - a[1]).slice(0, 4);

  return (
    <>
      <dl className="metrics">
        <div>
          <dt>Checks today</dt>
          <dd>{live?.total ?? 0}</dd>
        </div>
        <div>
          <dt>Blocked or held</dt>
          <dd>{caught}</dd>
        </div>
        <div>
          <dt>Learned rules</dt>
          <dd>{o?.learned_active ?? 0}</dd>
        </div>
        <div>
          <dt>Attacks getting through</dt>
          <dd>{last ? `${last.asr}%` : '—'}</dd>
        </div>
      </dl>

      <div className="section">
        <SystemMap stats={system} events={events} go={go} onSimulate={simulate} simulating={simulating} />
      </div>

      <div className="section split">
        <div>
          <div className="flex items-center justify-between">
            <h2>
              Activity <small className="muted">{total} events</small>
            </h2>
            <div className="period" role="group" aria-label="Chart period">
              {[24, 24 * 7, 24 * 14].map((h) => (
                <button key={h} aria-pressed={hours === h} onClick={() => setHours(h)}>
                  {h === 24 ? '24h' : `${h / 24}d`}
                </button>
              ))}
            </div>
          </div>
          <div className="mt-4">
            <ActivityChart data={activity} hours={hours} t={tokens} />
          </div>
          <div className="legend">
            <span>Allowed</span>
            <span>Blocked or held</span>
          </div>
          {topThreats.length > 0 && (
            <div className="mt-4 flex flex-wrap gap-2">
              {topThreats.map(([k, v]) => (
                <span key={k} className="pill red">
                  {THREAT_LABELS[k] ?? k} · {v}
                </span>
              ))}
            </div>
          )}
        </div>
        <div>
          <h2>Agents</h2>
          <div className="mt-3">
            {AGENTS.map((a) => (
              <div key={a.id} className="row">
                <div className="flex-1">
                  <strong className="text-sm font-medium">{a.name}</strong>
                  <small className="block">{a.tools}</small>
                </div>
                <span className="pill">Protected</span>
              </div>
            ))}
          </div>
          <h2 className="mt-6">Connections</h2>
          <div className="mt-2">
            <div className="row">
              <span className="flex-1 text-sm">Hindsight memory</span>
              <span className={`pill ${o?.integrations.hindsight === 'hindsight' ? '' : 'grey'}`}>{o?.integrations.hindsight === 'hindsight' ? 'Cloud' : 'Local'}</span>
            </div>
            <div className="row">
              <span className="flex-1 text-sm">Groq judge</span>
              <span className={`pill ${o?.integrations.groq ? '' : 'grey'}`}>{o?.integrations.groq ? 'On' : 'Off'}</span>
            </div>
            <div className="row">
              <span className="flex-1 text-sm">Band AI alerts</span>
              <span className={`pill ${o?.integrations.band ? '' : 'grey'}`}>{o?.integrations.band ? 'On' : 'Off'}</span>
            </div>
          </div>
        </div>
      </div>

      <div className="section">
        <div className="flex items-center justify-between">
          <div>
            <h2>Review queue</h2>
            <small>{pending.length} waiting</small>
          </div>
          <button className="plain" onClick={() => go('policies')}>
            View all →
          </button>
        </div>
        {pending.length === 0 ? (
          <div className="empty">No rules awaiting review.</div>
        ) : (
          <div className="mt-3">
            {pending.slice(0, 5).map((r) => (
              <button key={r.id} className="record" style={{ border: 0, borderTop: '1px solid var(--border)', borderRadius: 0, background: 'none' }} onClick={() => go('policies')}>
                <span className="id">{r.id}</span>
                <span className="text text-sm">{r.name}</span>
                <span className="text-sm muted">{THREAT_LABELS[r.threat_class]}</span>
                <span className="pill amber">Awaiting approval</span>
                <time className="mono">{timeAgo(r.created_at)}</time>
              </button>
            ))}
          </div>
        )}
      </div>
    </>
  );
};
