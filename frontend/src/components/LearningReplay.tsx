import { useState } from 'react';
import { api } from '../api';
import type { MemoryTrace } from '../types';

export function MemoryEvidence({ trace }: { trace: MemoryTrace }) {
  const confirmed = trace.status === 'confirmed';
  return (
    <div className="mt-3 text-sm" style={{ overflowWrap: 'anywhere' }}>
      <strong>{confirmed ? 'Hindsight confirmed the lesson' : 'No cloud confirmation · ' + trace.status.replace('_', ' ')}</strong>
      <p>Local similarity {(trace.similarity * 100).toFixed(1)}% · Local review starts at 42%.</p>
      <p>{confirmed
        ? 'The recalled fact belongs to the active rule and matches its threat category. Firebreak held the request for human review.'
        : 'The guard kept its local decision. Retry when the validated lesson is available.'}</p>
      <details className="mt-2">
        <summary className="cursor-pointer">Recall evidence · {trace.latency_ms} ms</summary>
        <div className="mono mt-2">Bank · {trace.bank}<br />Document · {trace.document}<br />Fact · {trace.fact_id ?? 'None'}</div>
      </details>
    </div>
  );
}

export function LearningReplay() {
  const [result, setResult] = useState<Awaited<ReturnType<typeof api.rehearse>> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run() {
    setBusy(true);
    setError('');
    setResult(null);
    try {
      setResult(await api.rehearse());
    } catch {
      setError('Could not complete the replay. Try again.');
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="py-5" style={{ borderBottom: '1px solid var(--border)' }} aria-label="Learning replay">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span className="label">Isolated replay / Payroll privacy</span>
          <h2 className="mt-2">What did Hindsight change?</h2>
          <p>One request, one policy. Only cloud recall changes. Your live rules and alerts stay untouched.</p>
        </div>
        <button className="primary" onClick={run} disabled={busy}>{busy ? 'Checking lesson…' : result ? 'Run again' : 'Run learning replay'}</button>
      </div>
      <div aria-live="polite">
        {busy && <p className="mt-4">Testing the sample rule, checking the cloud record and comparing decisions…</p>}
        {error && <p className="bad mt-4">{error}</p>}
        {result && (
          <div className="grid gap-6 mt-5 md:grid-cols-2">
            <div>
              <h3><span className="label">01</span> Learn from a report</h3>
              <div className="quote my-3">{result.original}</div>
              <p>The sample rule flags “restricted Cedar payroll”. It must pass all five checks before entering the rehearsal bank.</p>
              <details className="text-sm mt-3">
                <summary className="cursor-pointer">{result.rule_id} · {result.stages.filter(s => s.passed).length}/{result.stages.length} checks passed · {result.synced ? 'Synced' : 'Local only'}</summary>
                {result.stages.map(s => <div key={s.stage} className="mt-2">{s.stage} · {s.detail}</div>)}
              </details>
            </div>
            <div>
              <h3><span className="label">02</span> Check a different request</h3>
              <div className="quote my-3">{result.followup}</div>
              <div className="flex flex-wrap items-center gap-5">
                <div><span className="label">Without Hindsight</span><h2>{result.before}</h2></div>
                <span aria-hidden="true">→</span>
                <div><span className="label">Hindsight used · {result.trace?.status === 'confirmed' ? 'Yes' : 'No'}</span><h2 style={{color: result.before !== result.after ? 'var(--accent)' : undefined}}>{result.after}</h2></div>
              </div>
              {result.trace && <MemoryEvidence trace={result.trace} />}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
