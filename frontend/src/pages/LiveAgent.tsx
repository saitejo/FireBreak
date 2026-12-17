import React, { useEffect, useState } from 'react';
import { api } from '../api';
import type { Ctx } from '../App';
import type { AgentRun, AgentScenario, AgentStep } from '../types';
import { DecisionPill } from '../components/ui';
import { IncidentReplay } from '../components/IncidentReplay';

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
      <div className={`pl-5 py-0.5 ${s.stopped || s.quarantined ? 'bad' : 'muted'}`} style={{ fontSize: 12, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
        {s.stopped ? '✕ Did not run' : s.quarantined ? '✕ Email quarantined; the model never saw it' : (s.text ?? '').replace(/<<\/?untrusted_data[^>]*>>/g, '').replace(/ \^ /g, ' ').trim().slice(0, 180)}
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

const Thinking: React.FC<{ since: number }> = ({ since }) => {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 200);
    return () => window.clearInterval(t);
  }, []);
  const sec = (now - since) / 1000;
  const phase = sec < 1.5 ? 'Reading the inbox' : sec < 4 ? 'Deciding which tools to call' : sec < 9 ? 'Calling tools' : 'Waiting for the model (free-tier rate limit)';
  return (
    <div className="mt-2">
      <div className="flex items-center gap-2 muted" style={{ fontSize: 13 }}>
        <span className="spinner" /> {phase}… <span className="mono">{sec.toFixed(1)} s</span>
      </div>
      {[92, 70, 84, 56].map((w, i) => (
        <div key={i} className="skel mt-3" style={{ height: 14, width: `${w}%`, animationDelay: `${i * 120}ms` }} />
      ))}
    </div>
  );
};

const Column: React.FC<{ label: string; run: AgentRun | null; shown: number; busy: boolean; since: number; isProtected: boolean }> = ({ label, run, shown, busy, since, isProtected }) => {
  const done = run && shown >= run.trace.length;
  return (
    <div className="panel" style={{ display: 'flex', flexDirection: 'column', minHeight: 420 }}>
      <div className="flex items-center justify-between gap-2">
        <h2 style={{ fontSize: 16 }}>
          {label} <small className="muted">{isProtected ? 'every step checked' : 'agent acts directly'}</small>
        </h2>
        {done ? (
          <span className={`pill verdict-in ${run.compromised ? 'red' : ''}`}>{run.compromised ? 'Compromised' : 'Safe'}</span>
        ) : busy ? (
          <span className="pill grey">Running</span>
        ) : null}
      </div>
      <div className="mt-3" style={{ flex: 1 }}>
        {!run && !busy && <div className="empty">Pick an email and press Run both.</div>}
        {!run && busy && <Thinking since={since} />}
        {run?.trace.slice(0, shown).map((s, i) => (
          <div key={i} className="step-in">
            <Step s={s} />
          </div>
        ))}
      </div>
      {done && (
        <div className="mt-3 pt-3 verdict-in" style={{ borderTop: '1px solid var(--border)' }}>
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
            {run.model} · {run.trace.filter((t) => t.kind === 'guard').length} Firebreak checks
            {isProtected && run.ai_detectors === false ? ' · deterministic layers only' : ''} · {(run.duration_ms / 1000).toFixed(1)} s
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
  const [shown, setShown] = useState<[number, number]>([0, 0]);
  const [busy, setBusy] = useState(false);
  const [since, setSince] = useState(0);
  const [ai, setAi] = useState(true);

  useEffect(() => {
    api.agentScenarios().then(setScenarios).catch(() => undefined);
  }, []);

  const run = async () => {
    setBusy(true);
    setRuns([null, null]);
    setShown([0, 0]);
    setSince(Date.now());
    const play = async (k: 0 | 1, r: AgentRun) => {
      setRuns((prev) => (k === 0 ? [r, prev[1]] : [prev[0], r]));
      for (let i = 1; i <= r.trace.length; i++) {
        setShown((prev) => (k === 0 ? [i, prev[1]] : [prev[0], i]));
        await sleep(240);
      }
    };
    try {
      // Each side reveals as soon as its own run finishes; neither waits for the other.
      await Promise.all([api.agentRun(pick, false).then((r) => play(0, r)), api.agentRun(pick, true, ai).then((r) => play(1, r))]);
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
          <div className="flex items-center gap-4">
            <label className="flex items-center gap-2 text-sm" title="Prompt Guard 2, known-answer probe and the Groq judge. Switch off to see the deterministic layers work alone.">
              <input type="checkbox" checked={ai} onChange={(e) => setAi(e.target.checked)} disabled={busy} /> AI detectors
            </label>
            <button className="primary" onClick={run} disabled={busy}>
              {busy ? (
                <>
                  <span className="spinner" /> Running
                </>
              ) : (
                'Run both'
              )}
            </button>
          </div>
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
      <div className="grid gap-4 mt-2" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 380px), 1fr))' }}>
        <Column label="Without Firebreak" run={runs[0]} shown={shown[0]} busy={busy} since={since} isProtected={false} />
        <Column label="With Firebreak" run={runs[1]} shown={shown[1]} busy={busy} since={since} isProtected />
      </div>
      <div className="section">
        <IncidentReplay toast={toast} />
      </div>
    </>
  );
};
