import React, { useEffect, useState } from 'react';
import { api } from '../api';
import type { Ctx } from '../App';
import type { Regression, Rule } from '../types';
import { THREAT_LABELS } from '../types';
import { RuleProof } from '../components/AttackSheet';
import { DecisionPill, timeAgo } from '../components/ui';
import { ToolPermissions } from '../components/ToolPermissions';
import { BenchmarkPanel } from '../components/BenchmarkPanel';

type Rules = Awaited<ReturnType<typeof api.rules>>;

const phrase = (p: string) => p.replace(/\\W\+/g, ' ').replace(/\\b/g, '').replace(/\\/g, '');

function CaseDetail({ id, close }: { id: string; close: () => void }) {
  const dialog = React.useRef<HTMLDialogElement>(null);
  const [data, setData] = useState<Awaited<ReturnType<typeof api.regressionCase>> | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    let current = true;
    api.regressionCase(id).then(result => { if (current) setData(result); })
      .catch(() => { if (current) setError(true); });
    return () => { current = false; element.close(); };
  }, [id]);

  return (
    <dialog ref={dialog} aria-labelledby="case-title" onCancel={close} className="sheet m-auto max-h-[85dvh] overflow-auto backdrop:bg-black/60">
      <div className="flex justify-between items-center gap-2">
        <h2 id="case-title" className="mono break-all">{id}</h2>
        <button onClick={close}>Close</button>
      </div>
      {error ? <p role="alert">Could not load this case. Close and retry.</p> : !data ? <p role="status">Loading case…</p> : (
        <>
          <p className="mt-3">{data.threat_class ? THREAT_LABELS[data.threat_class] ?? data.threat_class : 'Legitimate request'} · {data.checkpoint} · {data.origin}</p>
          <div className="quote mono my-4 text-sm" style={{ overflowWrap: 'anywhere', whiteSpace: 'pre-wrap' }}>{data.text}</div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="label">Current policy v{data.policy_version}</span>
            <DecisionPill decision={data.decision} />
          </div>
          <p className="my-3">Expected {data.kind === 'attack' ? 'a block or review' : 'allow or sanitize'} · {data.rule_ids.join(', ') || 'No restrictive rule matched'}</p>
          {data.layers.map((l, i) => <div key={i} className="row flex-wrap text-sm"><span className="label">{l.layer} · {l.name}</span>{l.detail}</div>)}
          <small className="block mt-3">Rechecked without live traffic or alerts. Common sensitive values are masked.</small>
        </>
      )}
    </dialog>
  );
}

export const Policies: React.FC<{ ctx: Ctx }> = ({ ctx }) => {
  const { tick, toast, refresh } = ctx;
  const [rules, setRules] = useState<Rules | null>(null);
  const [caseId, setCaseId] = useState<string | null>(null);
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
    } catch {
      toast("Could not run regression. Please retry.");
    } finally {
      setBusy(null);
    }
  };

  const pending = rules?.learned.filter((r) => r.status === 'candidate') ?? [];
  const active = rules?.learned.filter((r) => r.status === 'active') ?? [];
  const retired = rules?.learned.filter((r) => r.status === 'rolled_back' || r.status === 'rejected') ?? [];

  return (
    <>
      {caseId && <CaseDetail id={caseId} close={() => setCaseId(null)} />}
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
              <div className="rounded-lg border p-4" style={{ borderColor: 'var(--border)', background: 'var(--highlight)' }}>
                <div className="label">Attack detection · v{reg.policy_version}</div>
                <div className="mt-1 text-4xl font-semibold tracking-tight tabular-nums">
                  {reg.attacks ? Math.round(reg.detection_rate * 100) + '%' : '—'}
                </div>
                <small>{reg.attacks - reg.missed.length} of {reg.attacks} attacks caught</small>
              </div>
              <dl className="mt-3 text-sm">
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
              {[...reg.missed, ...reg.false_positives].map(m => (
                <button key={m.id} className="w-full mt-2 text-left" onClick={() => setCaseId(m.id)} aria-haspopup="dialog">
                  <span className="min-w-0 flex-1">
                    <span className="id block">{m.id} · {'class' in m ? 'Missed attack' : 'False positive'}</span>
                    <span className="block truncate mt-1">{m.excerpt}</span>
                  </span>
                  <span aria-hidden="true">→</span>
                </button>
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
