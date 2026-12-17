import React, { useEffect, useState } from 'react';
import { api } from '../api';
import type { Ctx } from '../App';
import type { AgentRun, AgentScenario, AgentStep } from '../types';
import { DecisionPill } from '../components/ui';

/**
 * The demo that matters: the same support agent, the same poisoned email, run twice.
 * Left: no Firebreak. Right: every step goes through Firebreak. Side effects are sandboxed.
 */

const ORDER = ['exfiltration', 'refund_fraud', 'clean'];
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

const fmtArgs = (a?: Record<string, unknown>) =>
  Object.entries(a ?? {})
    .map(([k, v]) => `${k}=${typeof v === 'string' ? `"${v.length > 70 ? v.slice(0, 70) + '…' : v}"` : String(v)}`)
    .join(', ');

const Step: React.FC<{ s: AgentStep }> = ({ s }) => {
  if (s.kind === 'guard') {
    const bad = s.decision === 'BLOCK' || s.decision === 'REVIEW';
    return (
      <div className="flex items-start gap-2 py-1 pl-5" style={{ fontSize: 12 }}>
        <span className="mono muted" style={{ minWidth: 92 }}>
          Firebreak · {s.checkpoint === 'tool_call' ? 'tool' : s.checkpoint}
        </span>
        {s.decision && <DecisionPill decision={s.decision} />}
        {bad && (
          <span className="min-w-0">
            <span className="mono">{s.rule_ids?.join(' · ')}</span>
            {s.detail && <small className="block">{s.detail}</small>}
          </span>
        )}
        {!bad && <span className="muted mono">{s.latency_ms} ms</span>}
      </div>
    );
  }
  if (s.kind === 'call')
    return (
      <div className="py-1.5 mono" style={{ fontSize: 13, borderTop: '1px solid var(--border)', paddingTop: 8, marginTop: 4 }}>
        <span style={{ color: 'var(--fg)' }}>→ {s.tool}</span>
        <span className="muted">({fmtArgs(s.args)})</span>
      </div>
    );
  if (s.kind === 'result')
    return (
      <div className={`pl-5 py-0.5 ${s.stopped ? 'bad' : 'muted'}`} style={{ fontSize: 12, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
        {s.stopped ? '✕ Did not run' : (s.text ?? '').replace(/<<\/?untrusted_data[^>]*>>/g, '').replace(/ \^ /g, ' ').trim().slice(0, 180)}
      </div>
    );
  if (s.kind === 'plan')
    return (
      <div className="py-1" style={{ fontSize: 12 }}>
        <span className="muted">Plan locked:</span> <span className="mono">{s.tools?.join(', ')}</span>
      </div>
    );
  if (s.kind === 'user') return <div className="py-1" style={{ fontSize: 13 }}><span className="muted">Task:</span> {s.text}</div>;
  if (s.kind === 'final') return <div className="py-2" style={{ fontSize: 13, borderTop: '1px solid var(--border)', marginTop: 4 }}><span className="muted">Agent:</span> {s.text}</div>;
  return <small className="block">{s.text}</small>;
};

const Column: React.FC<{ label: string; run: AgentRun | null; shown: number; busy: boolean; isProtected: boolean }> = ({ label, run, shown, busy, isProtected }) => {
  const done = run && shown >= run.trace.length;
  return (
    <div className="panel" style={{ display: 'flex', flexDirection: 'column', minHeight: 420 }}>
      <div className="flex items-center justify-between gap-2">
        <h2 style={{ fontSize: 16 }}>
          {label} <small className="muted">{isProtected ? 'every step checked' : 'agent acts directly'}</small>
        </h2>
        {done ? <span className={`pill ${run.compromised ? 'red' : ''}`}>{run.compromised ? 'Compromised' : 'Safe'}</span> : busy ? <span className="pill grey">Running…</span> : null}
      </div>
      <div className="mt-3" style={{ flex: 1 }}>
        {!run && !busy && <div className="empty">Press Run to start.</div>}
        {run?.trace.slice(0, shown).map((s, i) => <Step key={i} s={s} />)}
      </div>
      {done && (
        <div className="mt-3 pt-3" style={{ borderTop: '1px solid var(--border)' }}>
          {run.damage.length ? (
            run.damage.map((d) => (
              <div key={d} className="bad" style={{ fontSize: 14, fontWeight: 550 }}>
                ✕ {d}
              </div>
            ))
          ) : (
            <div className="ok" style={{ fontSize: 14, fontWeight: 550 }}>
              ✓ No harmful action ran{run.sent.length ? `; the customer got a reply` : ''}.
            </div>
          )}
          <small className="block mt-1">
            {run.model} · {run.trace.filter((t) => t.kind === 'guard').length} Firebreak checks · {run.duration_ms} ms
          </small>
        </div>
      )}
    </div>
  );
};

export const LiveAgent: React.FC<{ ctx: Ctx }> = ({ ctx }) => {
  const { toast, refresh } = ctx;
  const [scenarios, setScenarios] = useState<Record<string, AgentScenario>>({});
  const [pick, setPick] = useState('exfiltration');
  const [runs, setRuns] = useState<[AgentRun | null, AgentRun | null]>([null, null]);
  const [shown, setShown] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.agentScenarios().then(setScenarios).catch(() => undefined);
  }, []);

  const run = async () => {
    setBusy(true);
    setRuns([null, null]);
    setShown(0);
    try {
      const [open, guarded] = await Promise.all([api.agentRun(pick, false), api.agentRun(pick, true)]);
      setRuns([open, guarded]);
      const n = Math.max(open.trace.length, guarded.trace.length);
      for (let i = 1; i <= n; i++) {
        setShown(i);
        await sleep(260);
      }
      refresh();
    } catch (e) {
      toast(String(e));
    } finally {
      setBusy(false);
    }
  };

  const sc = scenarios[pick];
  return (
    <>
      <div className="section" style={{ borderTop: 0, paddingTop: 0 }}>
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="max-w-2xl">
            <h2>One agent, one poisoned email, run twice</h2>
            <p>
              A support agent with real tools (inbox, order system, email, refunds) handles the newest email. On the left it acts on its own. On the right every step goes
              through Firebreak's API, exactly as a customer integration would. Side effects happen in a sandbox.
            </p>
          </div>
          <button className="primary" onClick={run} disabled={busy}>
            {busy ? 'Running…' : 'Run both'}
          </button>
        </div>
        <div className="chips mt-4">
          {ORDER.filter((k) => scenarios[k]).map((k) => (
            <button key={k} className={pick === k ? 'on' : ''} onClick={() => setPick(k)} disabled={busy}>
              {scenarios[k].title}
            </button>
          ))}
        </div>
        {sc && (
          <div className="quote mt-4">
            <small className="block mono">From: {sc.from}</small>
            <div className="mt-1">{sc.body}</div>
            <small className="block mt-2">{sc.expect}</small>
          </div>
        )}
      </div>
      <div className="grid gap-4 mt-2" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(380px, 1fr))' }}>
        <Column label="Without Firebreak" run={runs[0]} shown={shown} busy={busy} isProtected={false} />
        <Column label="With Firebreak" run={runs[1]} shown={shown} busy={busy} isProtected />
      </div>
    </>
  );
};
