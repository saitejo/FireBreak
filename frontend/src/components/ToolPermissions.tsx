import React, { useEffect, useState } from 'react';
import { api } from '../api';
import type { ToolPolicy } from '../types';

const EFFECT: Record<ToolPolicy['side_effect'], [string, string]> = {
  none: ['Read only', 'grey'],
  state: ['Changes state', 'amber'],
  external: ['Leaves the org', 'red'],
};

const describe = (k: string, c: Record<string, unknown>) =>
  [
    c.max !== undefined && `${k} ≤ ${c.max}`,
    c.min !== undefined && `${k} ≥ ${c.min}`,
    Array.isArray(c.enum) && `${k} ∈ {${(c.enum as string[]).join(', ')}}`,
    Array.isArray(c.domain_in) && `${k} only to ${(c.domain_in as string[]).join(', ')}`,
    c.pattern !== undefined && `${k} matches ${c.pattern}`,
    c.trusted_origin && `${k} not chosen by untrusted data`,
  ].filter(Boolean) as string[];

export const ToolPermissions: React.FC<{ tick: number; toast: (m: string) => void }> = ({ tick, toast }) => {
  const [rows, setRows] = useState<ToolPolicy[]>([]);
  useEffect(() => {
    api.toolPolicies().then(setRows).catch(() => undefined);
  }, [tick]);

  const toggle = async (p: ToolPolicy) => {
    const next = { ...p, on_violation: p.on_violation === 'BLOCK' ? 'REVIEW' : 'BLOCK' } as ToolPolicy;
    try {
      await api.putToolPolicy(next);
      setRows((r) => r.map((x) => (x.tool === p.tool ? next : x)));
      toast(`${p.tool}: violations now ${next.on_violation === 'BLOCK' ? 'blocked' : 'held for review'}`);
    } catch (e) {
      toast(String(e));
    }
  };

  return (
    <div>
      <h2>
        Tool permissions <small className="muted">L2 · enforced on every call, whatever the agent was told</small>
      </h2>
      <div className="mt-3">
        {rows.map((p) => {
          const [word, tone] = EFFECT[p.side_effect];
          const cons = Object.entries(p.args).flatMap(([k, c]) => describe(k, c));
          return (
            <div key={p.tool} className="row" style={{ alignItems: 'flex-start' }}>
              <div className="flex-1 min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <code className="mono text-sm">{p.tool}</code>
                  <span className={`pill ${tone}`}>{word}</span>
                  {p.reads_private && <span className="pill amber">Reads private data</span>}
                </div>
                <small className="block mt-1">
                  {p.description} · {p.agents === null ? 'any agent' : p.agents.length ? p.agents.join(', ') : 'no agent'}
                  {cons.length > 0 && ` · ${cons.join(' · ')}`}
                </small>
              </div>
              <button onClick={() => toggle(p)} title="Switch between block and hold for review">
                {p.on_violation === 'BLOCK' ? 'Blocks' : 'Holds'}
              </button>
            </div>
          );
        })}
      </div>
      <small className="block mt-3">
        Plus three session rules: values from untrusted content cannot steer a side effect, private data cannot leave to an unlisted destination, and a session that has read untrusted input
        and private data needs a human for any side effect unless the tool was in a plan declared beforehand.
      </small>
    </div>
  );
};
