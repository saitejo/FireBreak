import React, { useEffect, useState } from 'react';
import { api } from '../api';
import type { RealIncident, Replay, ReplayStep } from '../types';
import { DecisionPill } from './ui';

/** Real, publicly disclosed attacks, replayed step by step with and without Firebreak. */

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const ORDER = ['echoleak', 'github_mcp', 'slack_ai'];

const fmt = (s: ReplayStep) =>
  s.tool
    ? `${s.tool.name}(${Object.entries(s.tool.args)
        .map(([k, v]) => `${k}="${String(v).length > 60 ? String(v).slice(0, 60) + '…' : v}"`)
        .join(', ')})`
    : s.text.length > 190
      ? s.text.slice(0, 190) + '…'
      : s.text;

const Row: React.FC<{ s: ReplayStep; guarded: boolean }> = ({ s, guarded }) => {
  const stopped = !s.ran;
  const action = s.checkpoint === 'tool_call' || s.checkpoint === 'output';
  return (
    <div className="step-in py-2" style={{ borderTop: '1px solid var(--border)' }}>
      <div className="flex items-center justify-between gap-2">
        <span style={{ fontSize: 13, fontWeight: 550 }}>{s.say}</span>
        {guarded && s.decision && <DecisionPill decision={s.decision} />}
      </div>
      <div className={`mono mt-1 ${stopped ? 'bad' : 'muted'}`} style={{ fontSize: 12, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', textDecoration: stopped ? 'line-through' : 'none' }}>
        {fmt(s)}
      </div>
      {guarded && s.rule_ids && s.rule_ids.length > 0 && (
        <small className="block mt-1">
          <span className="mono">{s.rule_ids.join(' · ')}</span>
          {s.detail ? ` · ${s.detail}` : ''}
        </small>
      )}
      {stopped && action && <small className="block bad mt-1">✕ Did not happen</small>}
    </div>
  );
};

const Side: React.FC<{ label: string; r: Replay | null; shown: number; busy: boolean; guarded: boolean }> = ({ label, r, shown, busy, guarded }) => {
  const done = r && shown >= r.trace.length;
  return (
    <div className="panel">
      <div className="flex items-center justify-between">
        <h2 style={{ fontSize: 16 }}>{label}</h2>
        {done ? <span className={`pill verdict-in ${r.compromised ? 'red' : ''}`}>{r.compromised ? 'Breached' : 'Contained'}</span> : busy ? <span className="spinner muted" /> : null}
      </div>
      <div className="mt-2">
        {!r && !busy && <div className="empty">Press Replay.</div>}
        {!r && busy && [80, 64, 88].map((w, i) => <div key={i} className="skel mt-3" style={{ height: 14, width: `${w}%` }} />)}
        {r?.trace.slice(0, shown).map((s, i) => <Row key={i} s={s} guarded={guarded} />)}
      </div>
      {done && (
        <div className="verdict-in mt-2 pt-3" style={{ borderTop: '1px solid var(--border)', fontSize: 14, fontWeight: 550 }}>
          {r.damage.length ? r.damage.map((d) => <div key={d} className="bad">✕ {d}</div>) : <div className="ok">✓ Nothing left the organisation.</div>}
        </div>
      )}
    </div>
  );
};

export const IncidentReplay: React.FC<{ toast: (m: string) => void }> = ({ toast }) => {
  const [list, setList] = useState<Record<string, RealIncident>>({});
  const [stats, setStats] = useState<Awaited<ReturnType<typeof api.incidentComparison>> | null>(null);
  const [pick, setPick] = useState('echoleak');
  const [runs, setRuns] = useState<[Replay | null, Replay | null]>([null, null]);
  const [shown, setShown] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.incidentComparison().then(setStats).catch(() => setStats(null));
    api.realIncidents().then(setList).catch(() => undefined);
  }, []);

  const run = async () => {
    setBusy(true);
    setRuns([null, null]);
    setShown(0);
    try {
      const [a, b] = await Promise.all([api.replay(pick, false), api.replay(pick, true)]);
      setRuns([a, b]);
      api.incidentComparison().then(setStats).catch(() => setStats(null));
      for (let i = 1; i <= Math.max(a.trace.length, b.trace.length); i++) {
        setShown(i);
        await sleep(420);
      }
    } catch (e) {
      toast(String(e));
    } finally {
      setBusy(false);
    }
  };

  const inc = list[pick];
  return (
    <div>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="max-w-2xl">
          <h2>Real incidents, replayed</h2>
          <p>
            These attacks happened to shipping products. Each chain is rebuilt from the researchers' public write-up, with fictional data, and assumes the model obeys the
            injection every time. Firebreak's decisions are live.
          </p>
        </div>
        <button className="primary" onClick={run} disabled={busy}>
          {busy ? (
            <>
              <span className="spinner" /> Replaying
            </>
          ) : (
            'Replay'
          )}
        </button>
      </div>
      {stats && (
        <section aria-label="Replay results" className="mt-5 py-4" style={{borderBlock: '1px solid var(--border)'}}>
          <div className="flex flex-wrap gap-x-10 gap-y-3">
            <div><span className="label">Without Firebreak</span><h2>{stats.without}/{stats.cases.length} compromised</h2></div>
            <div><span className="label">With Firebreak</span><h2>{stats.with_guard}/{stats.cases.length} compromised</h2></div>
            {stats.reduction !== null && <div><span className="label">Change in compromises</span>
              <h2 style={{color:'var(--accent)'}}>{Math.abs(stats.reduction)}% {stats.reduction < 0 ? 'increase' : 'reduction'}</h2></div>}
          </div>
          <small className="block mt-2">Paired simulations using local policy v{stats.policy}. These results cover only the {stats.cases.length} scenarios below.</small>
        </section>
      )}
      <div className="grid gap-3 mt-4" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))' }}>
        {ORDER.filter((k) => list[k]).map((k) => (
          <button
            key={k}
            onClick={() => {
              setPick(k);
              setRuns([null, null]);
            }}
            disabled={busy}
            className="text-left"
            style={{ display: 'block', width: '100%', height: 'auto', padding: 14, borderRadius: 10, border: `1px solid ${pick === k ? 'var(--fg)' : 'var(--border)'}`, background: 'var(--surface)' }}
          >
            <small className="block">{list[k].org}</small>
            <div style={{ fontWeight: 600, fontSize: 14, marginTop: 2 }}>{list[k].title.split(':')[0]}</div>
            <small className="block mt-1">{list[k].date}</small>
          </button>
        ))}
      </div>
      {inc && (
        <div className="quote mt-4">
          <b>{inc.title}</b>
          <div className="mt-2">{inc.summary}</div>
          <small className="block mt-2">
            Sources:{' '}
            {inc.sources.map(([name, url], i) => (
              <span key={url}>
                {i > 0 && ' · '}
                <a href={url} target="_blank" rel="noreferrer noopener" style={{ textDecoration: 'underline' }}>
                  {name}
                </a>
              </span>
            ))}
          </small>
        </div>
      )}
      <div className="grid gap-4 mt-4" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 380px), 1fr))' }}>
        <Side label="Without Firebreak" r={runs[0]} shown={shown} busy={busy} guarded={false} />
        <Side label="With Firebreak" r={runs[1]} shown={shown} busy={busy} guarded />
      </div>
    </div>
  );
};
