import React, { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import type { Ctx } from '../App';
import type { EventRow } from '../types';
import { THREAT_LABELS } from '../types';
import { DecisionPill, timeAgo } from '../components/ui';

const FILTERS = [
  { id: 'all', label: 'All' },
  { id: 'caught', label: 'Blocked or held' },
  { id: 'allowed', label: 'Allowed' },
];
const CP: Record<string, string> = { input: 'User message', retrieval: 'Retrieved content', tool_call: 'Tool call', memory_write: 'Memory write', output: 'Agent reply' };

function EventPanel({ row }: { row: EventRow }) {
  const [data, setData] = useState<Awaited<ReturnType<typeof api.eventDetail>> | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    api.eventDetail(row.id).then(d => { if (current) setData(d); })
      .catch(() => { if (current) setError(true); });
    return () => { current = false; };
  }, [row.id, attempt]);

  return (
    <section id={row.id} aria-label={`Event ${row.id}`} className="event-panel text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <DecisionPill decision={row.decision} />
        <strong>{row.agent} · {CP[row.checkpoint]}</strong>
        <time className="mono sm:ml-auto">{new Date(row.ts * 1000).toLocaleString()}</time>
      </div>
      {error ? <div role="alert" className="my-3">Could not load the message. <button onClick={() => { setError(false); setAttempt(a => a + 1); }}>Retry</button></div>
        : !data ? <p role="status" className="my-3">Loading message…</p> : (
          <div className="my-3">
            <div className="label mb-1">{data.format === 'preview' ? 'Saved preview' : data.format === 'case' ? 'Message from matching case' : 'Message'}</div>
            {data.tool && <div className="mono">Tool · {data.tool}</div>}
            <div className="event-message">{data.format === 'private' ? 'This message was marked private.' : data.message || (data.tool ? 'Tool arguments are hidden.' : 'No message supplied.')}</div>
            {data.format === 'preview' && data.message?.endsWith('…') && <small>Only the excerpt was saved for this older event.</small>}
          </div>
        )}
      <dl className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div><dt>Threat</dt><dd>{row.threats.map(t => THREAT_LABELS[t] ?? t).join(', ') || 'None'}</dd></div>
        <div><dt>Rules</dt><dd className="mono text-xs">{row.rule_ids.join(', ') || '—'}</dd></div>
        <div><dt>Layer · latency</dt><dd>{row.layer ?? '—'} · {row.latency_ms} ms</dd></div>
        <div><dt>Source · policy</dt><dd>{row.source} · v{row.policy_version}</dd></div>
      </dl>
      <details className="mt-3">
        <summary className="cursor-pointer">Decision details · {row.id}</summary>
        <p>Session {row.session ?? '—'} · Risk score {row.risk}</p>
        {data?.checks.map((c, i) => <div className="mono text-xs mt-1" key={i}>{c.layer} · {c.rule_id} · {c.action}</div>)}
        {data?.memory && <p>Hindsight · {data.memory.status} · {data.memory.document} · {data.memory.latency_ms} ms</p>}
      </details>
    </section>
  );
}

export const Threats: React.FC<{ ctx: Ctx }> = ({ ctx }) => {
  const [rows, setRows] = useState<EventRow[]>([]);
  const [q, setQ] = useState('');
  const [filter, setFilter] = useState('all');
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    api.events(400).then((r) => setRows(r.filter((e) => e.source !== 'arena'))).catch(() => undefined);
  }, [ctx.tick]);

  const shown = useMemo(
    () =>
      rows.filter((r) => {
        const caught = r.decision === 'BLOCK' || r.decision === 'REVIEW';
        if (filter === 'caught' && !caught) return false;
        if (filter === 'allowed' && caught) return false;
        const hay = `${r.id} ${r.excerpt} ${r.agent} ${r.threats.join(' ')} ${r.rule_ids.join(' ')}`.toLowerCase();
        return !q || hay.includes(q.toLowerCase());
      }),
    [rows, q, filter]
  );

  return (
    <div className="section">
      <div className="flex flex-wrap gap-3">
        <label className="search">
          <span aria-hidden>⌕</span>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search checks, agents, rules…" aria-label="Search" />
        </label>
        <div className="period" role="group" aria-label="Filter">
          {FILTERS.map((f) => (
            <button key={f.id} aria-pressed={filter === f.id} onClick={() => setFilter(f.id)}>
              {f.label}
            </button>
          ))}
        </div>
      </div>
      <div className="mt-4">
        {shown.length === 0 && <div className="empty">No checks in this view. Use “Test an attack” or connect an agent.</div>}
        {shown.map((r) => (
          <React.Fragment key={r.id}>
            <button
              className="record threat-record"
              aria-controls={open === r.id ? r.id : undefined}
              style={{ border: 0, borderTop: '1px solid var(--border)', borderRadius: 0, background: open === r.id ? 'var(--hover)' : 'none' }}
              onClick={() => setOpen(open === r.id ? null : r.id)}
              aria-expanded={open === r.id}
            >
              <span className="id">{open === r.id ? '▾' : '▸'} {r.id.slice(4, 12)}</span>
              <span className="text text-sm">{r.excerpt}</span>
              <span className="text-sm muted truncate">
                {r.agent} · {CP[r.checkpoint]}
              </span>
              <DecisionPill decision={r.decision} />
              <time className="mono">{timeAgo(r.ts)}</time>
            </button>
            {open === r.id && <EventPanel row={r} />}
          </React.Fragment>
        ))}
      </div>
      <p className="mt-4 text-xs">Select a row to inspect the message. Common sensitive values are masked. Older events may have only a preview.</p>
    </div>
  );
};
