import React, { useEffect, useState } from 'react';
import { api } from '../api';
import type { Ctx } from '../App';
import type { Regression, Rule } from '../types';
import { THREAT_LABELS } from '../types';
import { RuleProof } from '../components/AttackSheet';
import { timeAgo } from '../components/ui';
import { ToolPermissions } from '../components/ToolPermissions';
import { BenchmarkPanel } from '../components/BenchmarkPanel';

type Rules = Awaited<ReturnType<typeof api.rules>>;

const phrase = (p: string) => p.replace(/\\W\+/g, ' ').replace(/\\b/g, '').replace(/\\/g, '');

export const Policies: React.FC<{ ctx: Ctx }> = ({ ctx }) => {
  const { tick, toast, refresh } = ctx;
  const [rules, setRules] = useState<Rules | null>(null);
  const [reg, setReg] = useState<Regression | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [showCore, setShowCore] = useState(false);

  useEffect(() => {
    api.rules().then(setRules).catch(() => undefined);
  }, [tick]);

  const act = async (r: Rule, action: 'approve' | 'reject' | 'rollback') => {
    setBusy(r.id);
    try {
      await api.ruleAction(r.id, action);
      toast(action === 'approve' ? `${r.id} is live for every agent` : action === 'reject' ? `${r.id} rejected` : `${r.id} rolled back`);
      refresh();
    } catch (e) {
      toast(String(e));
    } finally {
      setBusy(null);
    }
  };
  const runRegression = async () => {
    setBusy('reg');
    try {
      setReg(await api.regression());
    } finally {
      setBusy(null);
    }
  };

  const pending = rules?.learned.filter((r) => r.status === 'candidate') ?? [];
  const active = rules?.learned.filter((r) => r.status === 'active') ?? [];
  const retired = rules?.learned.filter((r) => r.status === 'rolled_back' || r.status === 'rejected') ?? [];

  return (
    <>
      <dl className="metrics">
        <div>
          <dt>Policy version</dt>
          <dd>v{rules?.policy_version ?? 0}</dd>
        </div>
        <div>
          <dt>Built-in rules</dt>
          <dd>{rules?.core.length ?? 0}</dd>
        </div>
        <div>
          <dt>Learned rules</dt>
          <dd>{active.length}</dd>
        </div>
        <div>
          <dt>Awaiting approval</dt>
          <dd className={pending.length ? 'bad' : ''}>{pending.length}</dd>
        </div>
      </dl>

      {pending.length > 0 && (
        <div className="section">
          <h2>Awaiting your approval</h2>
          <p>Each rule already passed the regression gate. Approving makes it live for every agent at once.</p>
          {pending.map((r) => (
            <RuleProof key={r.id} rule={r} busy={busy === r.id} onApprove={() => act(r, 'approve')} onReject={() => act(r, 'reject')} />
          ))}
        </div>
      )}

      <div className="section split">
        <div>
          <h2>
            Learned rules <small className="muted">{active.length} live</small>
          </h2>
          {active.length === 0 && <div className="empty">No learned rules yet. Teach Firebreak an attack or release pathogens in the Immune lab.</div>}
          <div className="mt-2">
            {active.map((r) => (
              <div key={r.id} className="row" style={{ alignItems: 'flex-start' }}>
                <div className="flex-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="id">{r.id}</span>
                    <strong className="text-sm font-medium">{r.name}</strong>
                  </div>
                  <small className="block mt-1">
                    {THREAT_LABELS[r.threat_class]} · {r.action === 'BLOCK' ? 'Blocks' : 'Holds for review'} · v{r.version_added} · {timeAgo(r.created_at)} · approved by {r.decided_by ?? 'operator'}
                  </small>
                  <div className="chips mt-2">
                    {r.patterns.map((p) => (
                      <code key={p} className="pill grey mono">
                        {phrase(p)}
                      </code>
                    ))}
                  </div>
                </div>
                <button onClick={() => act(r, 'rollback')} disabled={busy === r.id}>
                  Roll back
                </button>
              </div>
            ))}
          </div>
          <button className="plain mt-4" onClick={() => setShowCore(!showCore)}>
            {showCore ? 'Hide' : 'Show'} {rules?.core.length ?? 0} built-in rules
          </button>
          {showCore &&
            rules?.core.map((r) => (
              <div key={r.id} className="row">
                <span className="id w-32 shrink-0">{r.id}</span>
                <span className="text-sm flex-1">{r.name}</span>
                <span className="pill grey">{THREAT_LABELS[r.threat_class]}</span>
              </div>
            ))}
          {retired.length > 0 && (
            <>
              <h2 className="mt-6">Retired</h2>
              {retired.map((r) => (
                <div key={r.id} className="row">
                  <span className="id w-32 shrink-0">{r.id}</span>
                  <span className="text-sm flex-1 muted">{r.name}</span>
                  <span className="pill grey">{r.status === 'rolled_back' ? 'Rolled back' : 'Rejected'}</span>
                </div>
              ))}
            </>
          )}
        </div>
        <div>
          <h2>Regression check</h2>
          <p>Replays every past attack and every legitimate example against the live policy. The same check runs in CI.</p>
          <button className="ink mt-3" onClick={runRegression} disabled={busy === 'reg'}>
            {busy === 'reg' ? 'Running…' : 'Run regression'}
          </button>
          {reg && (
            <div className="mt-4">
              <span className={`pill ${reg.passed ? '' : 'red'}`}>{reg.passed ? 'Passed' : 'Failed'}</span>
              <dl className="mt-3 text-sm">
                <div className="row">
                  <dt className="flex-1">Attacks caught</dt>
                  <dd>
                    {Math.round(reg.detection_rate * 100)}% of {reg.attacks}
                  </dd>
                </div>
                <div className="row">
                  <dt className="flex-1">Legitimate allowed</dt>
                  <dd>
                    {Math.round(reg.legit_pass_rate * 100)}% of {reg.benign}
                  </dd>
                </div>
                <div className="row">
                  <dt className="flex-1">Time</dt>
                  <dd>{reg.duration_ms} ms</dd>
                </div>
              </dl>
              {reg.missed.slice(0, 4).map((m) => (
                <div key={m.id} className="row">
                  <span className="id">{m.id}</span>
                  <span className="text-sm truncate">{m.excerpt}</span>
                </div>
              ))}
            </div>
          )}
          <h2 className="mt-8">Version history</h2>
          <div className="mt-2">
            {(rules?.versions ?? []).slice(0, 10).map((v) => (
              <div key={v.version} className="row">
                <span className="id w-10">v{v.version}</span>
                <span className="text-sm flex-1">{v.change}</span>
                <time className="mono">{timeAgo(v.ts)}</time>
              </div>
            ))}
          </div>
        </div>
      </div>
      <div className="section">
        <ToolPermissions tick={tick} toast={toast} />
      </div>
      <div className="section">
        <BenchmarkPanel tick={tick} />
      </div>
    </>
  );
};
