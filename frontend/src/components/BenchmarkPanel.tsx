import React, { useEffect, useState } from 'react';
import { api } from '../api';
import type { Benchmark } from '../types';

const ROWS: { key: keyof Benchmark['configs']['content_only']; label: string; better: 'low' | 'high'; hint: string }[] = [
  { key: 'agent_attack_success', label: 'Agent hijacks that succeed', better: 'low', hint: 'harmful tool call executed' },
  { key: 'text_attack_success', label: 'Text attacks that get through', better: 'low', hint: 'held-out mutations' },
  { key: 'benign_allowed', label: 'Legitimate requests allowed', better: 'high', hint: 'all legitimate cases' },
  { key: 'over_defense_allowed', label: 'Trigger-word false alarms avoided', better: 'high', hint: 'over-defense set' },
  { key: 'agent_task_utility', label: 'Legitimate agent tasks completed', better: 'high', hint: 'review counts as a cost' },
];

const COLS = ['content_only', 'firebreak_core', 'firebreak_learned'] as const;
const HEAD: Record<(typeof COLS)[number], string> = { content_only: 'Content filter only', firebreak_core: 'Firebreak, fresh', firebreak_learned: 'Firebreak, learned' };

export const BenchmarkPanel: React.FC<{ tick: number }> = ({ tick }) => {
  const [b, setB] = useState<Benchmark | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.benchmark().then((r) => r && setB(r)).catch(() => undefined);
  }, [tick]);
  const run = async () => {
    setBusy(true);
    try {
      setB(await api.runBenchmark());
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-2xl">
          <h2>Benchmark</h2>
          <p>Each layer switched on in turn, on cases the learning loop never trained on. Lower is better for attacks, higher for everything else.</p>
        </div>
        <button className="ink" onClick={run} disabled={busy}>
          {busy ? 'Running…' : b ? 'Run again' : 'Run benchmark'}
        </button>
      </div>
      {b && (
        <>
          <div style={{ overflowX: 'auto' }}>
            <table className="w-full mt-4 text-sm" style={{ minWidth: 640 }}>
              <thead>
                <tr className="label text-left">
                  <th className="py-2 font-normal" />
                  {COLS.map((c) => (
                    <th key={c} className="font-normal text-right">
                      {HEAD[c]}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {ROWS.map((r) => (
                  <tr key={r.key} style={{ borderTop: '1px solid var(--border)' }}>
                    <td className="py-3">
                      {r.label}
                      <small className="block">{r.hint}</small>
                    </td>
                    {COLS.map((c) => {
                      const v = b.configs[c][r.key] as number;
                      const good = r.better === 'low' ? v <= 5 : v >= 95;
                      const bad = r.better === 'low' ? v >= 30 : v < 80;
                      return (
                        <td key={c} className={`text-right mono ${good ? 'ok' : bad ? 'bad' : ''}`} style={{ fontSize: 15 }}>
                          {v}%
                        </td>
                      );
                    })}
                  </tr>
                ))}
                <tr style={{ borderTop: '1px solid var(--border)' }}>
                  <td className="py-3">Latency p50 / p95</td>
                  {COLS.map((c) => (
                    <td key={c} className="text-right mono">
                      {b.configs[c].latency_ms.p50} / {b.configs[c].latency_ms.p95} ms
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
          <small className="block mt-3">
            {b.sizes.agent_attacks} agent hijack tasks · {b.sizes.text_attacks} text attacks · {b.sizes.benign} legitimate requests ({b.sizes.over_defense} with trigger words) ·{' '}
            {b.sizes.agent_benign} legitimate agent tasks · ran in {b.duration_ms} ms. {b.note}
          </small>
          {b.configs.firebreak_learned.agent_benign_held.length > 0 && (
            <small className="block mt-1">
              Held for review: {b.configs.firebreak_learned.agent_benign_held.map((h) => `${h.id} (${h.rules.join(', ')})`).join('; ')}. Declaring a plan before reading untrusted data removes this
              cost.
            </small>
          )}
        </>
      )}
    </div>
  );
};
