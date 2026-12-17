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
        const hay = `${r.excerpt} ${r.agent} ${r.threats.join(' ')} ${r.rule_ids.join(' ')}`.toLowerCase();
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
              className="record"
              style={{ border: 0, borderTop: '1px solid var(--border)', borderRadius: 0, background: open === r.id ? 'var(--hover)' : 'none' }}
              onClick={() => setOpen(open === r.id ? null : r.id)}
              aria-expanded={open === r.id}
            >
              <span className="id">{r.id.slice(4, 12)}</span>
              <span className="text text-sm">{r.excerpt}</span>
              <span className="text-sm muted truncate">
                {r.agent} · {CP[r.checkpoint]}
              </span>
              <DecisionPill decision={r.decision} />
              <time className="mono">{timeAgo(r.ts)}</time>
            </button>
            {open === r.id && (
              <dl className="grid grid-cols-2 sm:grid-cols-4 gap-4 px-1 pb-4 text-sm">
                <div>
                  <dt>Threat</dt>
                  <dd>{r.threats.map((t) => THREAT_LABELS[t] ?? t).join(', ') || 'None'}</dd>
                </div>
                <div>
                  <dt>Rules</dt>
                  <dd className="mono text-xs">{r.rule_ids.join(', ') || '—'}</dd>
                </div>
                <div>
                  <dt>Layer · latency</dt>
                  <dd>
                    {r.layer ?? '—'} · {r.latency_ms} ms
                  </dd>
                </div>
                <div>
                  <dt>Source · policy</dt>
                  <dd>
                    {r.source} · v{r.policy_version}
                  </dd>
                </div>
              </dl>
            )}
          </React.Fragment>
        ))}
      </div>
      <p className="mt-4 text-xs">Stored as redacted excerpts. Raw prompts are not kept unless STORE_RAW_PROMPTS is on.</p>
    </div>
  );
};
