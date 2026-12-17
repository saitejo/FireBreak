import React, { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import type { Ctx } from '../App';
import { timeAgo } from '../components/ui';

type Row = Awaited<ReturnType<typeof api.audit>>[number];

const WORDS: Record<string, string> = {
  'workspace.created': 'Workspace created',
  'incident.reported': 'Attack reported',
  'rule.proposed': 'Rule drafted and gated',
  'rule.approved': 'Rule approved',
  'rule.rejected': 'Rule rejected',
  'rule.rolled_back': 'Rule rolled back',
  'arena.completed': 'Red-team exercise finished',
  'benign.added': 'Legitimate example added',
  'workspace.key_rotated': 'API key rotated',
};

export const Audit: React.FC<{ ctx: Ctx }> = ({ ctx }) => {
  const [rows, setRows] = useState<Row[]>([]);
  const [q, setQ] = useState('');
  useEffect(() => {
    api.audit().then(setRows).catch(() => undefined);
  }, [ctx.tick]);
  const shown = useMemo(() => rows.filter((r) => !q || JSON.stringify(r).toLowerCase().includes(q.toLowerCase())), [rows, q]);

  const exportJson = () => {
    const blob = new Blob([JSON.stringify(shown, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'firebreak-audit.json';
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return (
    <div className="section">
      <div className="flex gap-3">
        <label className="search">
          <span aria-hidden>⌕</span>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search records…" aria-label="Search records" />
        </label>
        <button onClick={exportJson}>⤓ Export JSON</button>
      </div>
      <div className="mt-4">
        {shown.length === 0 && <div className="empty">No events in this view.</div>}
        {shown.map((r) => (
          <div key={r.id} className="record" style={{ gridTemplateColumns: '70px minmax(0,1.2fr) minmax(0,2fr) 130px 90px' }}>
            <span className="id">#{r.id}</span>
            <span className="text-sm">{WORDS[r.action] ?? r.action}</span>
            <span className="text text-sm muted mono" style={{ fontSize: 12 }}>
              {Object.entries(r.detail)
                .map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v).slice(0, 60) : v}`)
                .join(' · ')}
            </span>
            <span className="text-sm">{r.actor}</span>
            <time className="mono">{timeAgo(r.ts)}</time>
          </div>
        ))}
      </div>
    </div>
  );
};
