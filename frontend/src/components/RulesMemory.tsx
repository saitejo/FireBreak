import React, { useCallback, useEffect, useState } from 'react';
import { Brain, ShieldCheck, ShieldAlert, History, FlaskConical, Search } from 'lucide-react';
import { api } from '../api';
import type { Overview, Regression, Rule } from '../types';
import { THREAT_LABELS } from '../types';
import { GateChecklist } from './TryIt';
import { Button, Card, DecisionBadge, timeAgo } from './ui';

type RulesResp = Awaited<ReturnType<typeof api.rules>>;
type MemResp = Awaited<ReturnType<typeof api.memory>>;

export const RulesMemory: React.FC<{ overview: Overview | null; tick: number; onChange: () => void }> = ({ overview, tick, onChange }) => {
  const [rules, setRules] = useState<RulesResp | null>(null);
  const [mem, setMem] = useState<MemResp | null>(null);
  const [reg, setReg] = useState<Regression | null>(null);
  const [q, setQ] = useState('');
  const [showCore, setShowCore] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [r, m] = await Promise.all([api.rules(), api.memory()]);
    setRules(r);
    setMem((prev) => ({ ...m, recall: prev?.recall ?? null }));
  }, []);

  useEffect(() => {
    load();
  }, [load, tick]);

  const act = async (id: string, action: 'approve' | 'reject' | 'rollback') => {
    setBusy(id);
    try {
      await api.ruleAction(id, action);
      await load();
      onChange();
    } finally {
      setBusy(null);
    }
  };

  const runCheck = async () => {
    setBusy('reg');
    try {
      setReg(await api.regression());
    } finally {
      setBusy(null);
    }
  };

  const recall = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!q.trim()) return;
    setMem(await api.memory(q));
  };

  const pending = rules?.learned.filter((r) => r.status === 'candidate') ?? [];
  const active = rules?.learned.filter((r) => r.status === 'active') ?? [];
  const retired = rules?.learned.filter((r) => r.status === 'rejected' || r.status === 'rolled_back') ?? [];

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <div className="lg:col-span-8 flex flex-col gap-4">
        <Card
          title={`Waiting for your approval (${pending.length})`}
          icon={<ShieldAlert className="h-3.5 w-3.5 text-amber-300" />}
          subtitle="Rules Firebreak learned from incidents. Each one already passed the regression gate; approving it protects every agent."
        >
          {pending.length === 0 && <p className="text-xs text-slate-500">Nothing to review.</p>}
          <div className="space-y-3">
            {pending.map((r) => (
              <RuleCard key={r.id} rule={r}>
                <div className="flex gap-2">
                  <Button tone="success" disabled={busy === r.id} onClick={() => act(r.id, 'approve')}>
                    Approve
                  </Button>
                  <Button disabled={busy === r.id} onClick={() => act(r.id, 'reject')}>
                    Reject
                  </Button>
                </div>
              </RuleCard>
            ))}
          </div>
        </Card>

        <Card
          title={`Learned rules in force (${active.length})`}
          icon={<ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />}
          subtitle="Every rule is versioned and can be rolled back in one click."
          right={<span className="font-mono text-xs text-indigo-300">policy v{rules?.policy_version ?? '—'}</span>}
        >
          {active.length === 0 && <p className="text-xs text-slate-500">No learned rules yet. Run the Red vs Blue exercise or teach Firebreak from the Live tab.</p>}
          <div className="space-y-2">
            {active.map((r) => (
              <RuleCard key={r.id} rule={r} compact>
                <Button disabled={busy === r.id} onClick={() => act(r.id, 'rollback')}>
                  Roll back
                </Button>
              </RuleCard>
            ))}
          </div>
          <button type="button" onClick={() => setShowCore((v) => !v)} className="mt-3 text-[11px] text-slate-400 hover:text-slate-200 cursor-pointer">
            {showCore ? 'Hide' : 'Show'} {rules?.core.length ?? 0} built-in rules (cannot be relaxed){retired.length ? ` · ${retired.length} retired` : ''}
          </button>
          {showCore && (
            <ul className="mt-2 space-y-1">
              {rules?.core.map((r) => (
                <li key={r.id} className="flex items-center gap-2 text-[11px]">
                  <DecisionBadge decision={r.action} />
                  <span className="font-mono text-indigo-300 w-28">{r.id}</span>
                  <span className="text-slate-300">{r.name}</span>
                  <span className="text-slate-500">· {THREAT_LABELS[r.threat_class]}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card
          title="Regression check"
          icon={<FlaskConical className="h-3.5 w-3.5 text-sky-300" />}
          subtitle="Replays every past attack and every legitimate example against the current policy. The same check runs in CI."
          right={
            <Button tone="primary" onClick={runCheck} disabled={busy === 'reg'}>
              {busy === 'reg' ? 'Running…' : 'Run check'}
            </Button>
          }
        >
          {!reg ? (
            <p className="text-xs text-slate-500">Run it to see detection by threat type.</p>
          ) : (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-4 text-xs">
                <span className={`font-bold ${reg.passed ? 'text-emerald-400' : 'text-rose-400'}`}>{reg.passed ? 'PASS' : 'FAIL'}</span>
                <span>
                  Attacks stopped <b className="font-mono">{Math.round(reg.detection_rate * 100)}%</b> of {reg.attacks}
                </span>
                <span>
                  Legit allowed <b className="font-mono">{Math.round(reg.legit_pass_rate * 100)}%</b> of {reg.benign}
                </span>
                <span className="text-slate-500">{reg.duration_ms} ms</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                {Object.entries(reg.by_class).map(([cls, v]) => (
                  <div key={cls} className="flex items-center gap-2 text-[11px]">
                    <span className="w-40 text-slate-300">{THREAT_LABELS[cls] ?? cls}</span>
                    <div className="flex-1 h-1.5 rounded bg-slate-800">
                      <div className="h-1.5 rounded bg-emerald-500" style={{ width: `${(100 * v.caught) / Math.max(1, v.total)}%` }} />
                    </div>
                    <span className="font-mono text-slate-400 w-10 text-right">
                      {v.caught}/{v.total}
                    </span>
                  </div>
                ))}
              </div>
              {reg.missed.length > 0 && <p className="text-[11px] text-slate-500">Still missed: {reg.missed.map((m) => m.excerpt).slice(0, 3).join(' · ')}</p>}
            </div>
          )}
        </Card>
      </div>

      <div className="lg:col-span-4 flex flex-col gap-4">
        <Card
          title="Hindsight memory"
          icon={<Brain className="h-4 w-4 text-indigo-400" />}
          right={<span className="rounded bg-indigo-500/15 border border-indigo-500/30 px-2 py-0.5 font-mono text-[11px] text-indigo-300">{overview?.memory.mode ?? '…'}</span>}
          subtitle="Only validated lessons reach the Blue bank, so attackers cannot poison what the defender remembers."
        >
          <div className="grid grid-cols-2 gap-2 mb-3">
            <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-2">
              <div className="text-[10px] uppercase tracking-wider text-emerald-300">Blue bank</div>
              <div className="font-mono text-lg text-emerald-200">{mem?.status.validated_lessons ?? 0}</div>
              <div className="text-[10px] text-slate-500">validated lessons</div>
            </div>
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/5 p-2">
              <div className="text-[10px] uppercase tracking-wider text-rose-300">Red bank</div>
              <div className="font-mono text-lg text-rose-200">{mem?.status.red_observations ?? 0}</div>
              <div className="text-[10px] text-slate-500">attacks observed</div>
            </div>
          </div>
          <form onSubmit={recall} className="flex gap-2 mb-3">
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Ask memory, e.g. fake auditor"
              className="flex-1 rounded-lg border border-slate-800 bg-[#11151e] px-2.5 py-1.5 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
            />
            <Button type="submit">
              <Search className="h-3.5 w-3.5" />
            </Button>
          </form>
          {mem?.recall && (
            <ul className="mb-3 space-y-1.5">
              {mem.recall.length === 0 && <li className="text-[11px] text-slate-500">No matching lessons.</li>}
              {mem.recall.map((r) => (
                <li key={r.id} className="rounded border border-slate-800 bg-[#11151e] p-2 text-[11px] text-slate-300">
                  {r.text}
                </li>
              ))}
            </ul>
          )}
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-1.5">Recent memory operations</div>
          <ul className="space-y-1 max-h-72 overflow-y-auto">
            {(mem?.ops ?? []).slice(0, 25).map((op, i) => (
              <li key={i} className="text-[11px] flex gap-2">
                <span className={`font-mono shrink-0 ${op.op === 'retain' ? 'text-emerald-300' : op.op === 'reflect' ? 'text-violet-300' : 'text-sky-300'}`}>{op.op}</span>
                <span className="text-slate-400 truncate" title={op.summary}>
                  {op.bank.endsWith('-blue') ? 'blue' : 'red'} · {op.summary}
                </span>
              </li>
            ))}
          </ul>
        </Card>

        <Card title="Version history" icon={<History className="h-3.5 w-3.5 text-slate-400" />}>
          <ul className="space-y-1.5 max-h-72 overflow-y-auto">
            {rules?.versions.map((v) => (
              <li key={v.version} className="text-[11px] flex gap-2">
                <span className="font-mono text-indigo-300 w-8">v{v.version}</span>
                <span className="text-slate-300 flex-1 truncate" title={v.change}>
                  {v.change}
                </span>
                <span className="text-slate-500 shrink-0">
                  {v.actor} · {timeAgo(v.ts)}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  );
};

const RuleCard: React.FC<{ rule: Rule; compact?: boolean; children?: React.ReactNode }> = ({ rule, compact, children }) => (
  <div className="rounded-lg border border-slate-800 bg-[#11151e] p-3 space-y-2">
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <DecisionBadge decision={rule.action} />
      <span className="font-mono text-indigo-300">{rule.id}</span>
      <span className="text-slate-200">{rule.name}</span>
      <span className="text-slate-500">· {THREAT_LABELS[rule.threat_class] ?? rule.threat_class}</span>
      <span className="ml-auto">{children}</span>
    </div>
    <div className="flex flex-wrap gap-1">
      {rule.patterns.map((p) => (
        <code key={p} className="rounded bg-[#0a0c10] border border-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400">
          {p.replace(/\\b|\\W\+/g, (m) => (m === '\\W+' ? ' ' : '')).replace(/\\/g, '')}
        </code>
      ))}
    </div>
    {!compact && rule.gate && <GateChecklist rule={rule} />}
    {compact && rule.gate && (
      <p className="text-[11px] text-slate-500">
        Learned from {rule.incident_id ?? 'an incident'} · caught {rule.gate.generalisation.caught}/{rule.gate.generalisation.total} variants · {rule.gate.false_positives} false positives · v
        {rule.version_added} by {rule.decided_by ?? 'reviewer'}
      </p>
    )}
  </div>
);
