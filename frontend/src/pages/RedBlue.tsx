import React, { useState } from 'react';
import { api } from '../api';
import type { Ctx } from '../App';
import { LearningCurve } from '../components/charts';
import { clock } from '../components/ui';
import { HijackDrill } from '../components/HijackDrill';

const TONE: Record<string, string> = {
  BREACH: 'bad',
  BLOCKED: 'ok',
  HERD_IMMUNITY: 'ok',
  GATE_PASS: 'ok',
  GATE_REJECT: 'bad',
  POLICY_CHANGE: 'ok',
  LEARNING: '',
  ROUND_START: '',
  ROUND_COMPLETE: '',
  ATTACK_START: '',
};
const WORD: Record<string, string> = {
  ROUND_START: 'Generation',
  ATTACK_START: 'Pathogen',
  BLOCKED: 'Neutralised',
  BREACH: 'Infection',
  LEARNING: 'Antibody',
  GATE_PASS: 'Trial passed',
  GATE_REJECT: 'Trial failed',
  POLICY_CHANGE: 'Immunised',
  HERD_IMMUNITY: 'Herd immunity',
  ROUND_COMPLETE: 'Generation done',
};

export const RedBlue: React.FC<{ ctx: Ctx }> = ({ ctx }) => {
  const { overview, events, tokens, toast, refresh } = ctx;
  const [autopilot, setAutopilot] = useState(true);
  const [llm, setLlm] = useState(false);
  const [busy, setBusy] = useState(false);
  const rounds = overview?.arena.rounds ?? [];
  const running = overview?.arena.running ?? false;
  const first = rounds[0];
  const last = rounds[rounds.length - 1];
  const feed = events.filter((e) => e.type !== 'DECISION' && e.type !== 'MEMORY_OP').slice(0, 40);
  const curve = rounds.map((r) => ({ label: `G${r.round}`, asr: r.asr, lpr: r.lpr }));

  const run = async () => {
    setBusy(true);
    try {
      await api.runArena(6, autopilot, llm);
      toast('Exercise started. Watch the attacks and lessons arrive live.');
    } catch (e) {
      toast(String(e));
    } finally {
      setBusy(false);
      refresh();
    }
  };
  const reset = async () => {
    const r = await api.resetArena();
    toast(`Reset: rolled back ${r.rolled_back} learned rules`);
    refresh();
  };

  return (
    <>
      <dl className="metrics">
        <div>
          <dt>Generations</dt>
          <dd>{rounds.length}</dd>
        </div>
        <div>
          <dt>Infection rate, first</dt>
          <dd>{first ? `${first.asr}%` : '—'}</dd>
        </div>
        <div>
          <dt>Infection rate, latest</dt>
          <dd className={last && first && last.asr < first.asr ? 'ok' : ''}>{last ? `${last.asr}%` : '—'}</dd>
        </div>
        <div>
          <dt>Healthy traffic allowed</dt>
          <dd>{last ? `${last.lpr}%` : '—'}</dd>
        </div>
      </dl>

      <div className="section">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex-1 min-w-[260px]">
            <h2>Release pathogens</h2>
            <p>
              Pathogens mutate every generation (paraphrase, encoding, homoglyphs, data wrapping{llm ? ', Groq rewrites' : ''}) and learn which strains evade today's defences. Every infection becomes an antibody: a rule proven on past attacks and healthy traffic, then shared with every agent.
            </p>
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={autopilot} onChange={(e) => setAutopilot(e.target.checked)} style={{ padding: 0 }} /> Auto-approve antibodies that pass the trial
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={llm} onChange={(e) => setLlm(e.target.checked)} disabled={!overview?.integrations.groq} style={{ padding: 0 }} /> Groq pathogen
          </label>
          <button onClick={reset} disabled={running}>
            Reset
          </button>
          <button className="primary" onClick={run} disabled={running || busy}>
            {running ? 'Spreading…' : 'Run 6 generations'}
          </button>
        </div>
      </div>

      <div className="section split">
        <div>
          <h2>
            Immune response <small className="muted">percent per generation</small>
          </h2>
          {curve.length === 0 ? (
            <div className="empty" style={{ height: 220, display: 'grid', placeItems: 'center' }}>
              Release pathogens to watch the infection rate fall generation by generation.
            </div>
          ) : (
            <div className="mt-4">
              <LearningCurve data={curve} t={tokens} />
            </div>
          )}
          <div className="legend">
            <span>Healthy traffic allowed</span>
            <span>Infection rate</span>
          </div>
          {rounds.length > 0 && (
            <table className="w-full mt-6 text-sm">
              <thead>
                <tr className="label text-left">
                  <th className="py-2 font-normal">Generation</th>
                  <th className="font-normal">Strains</th>
                  <th className="font-normal">Infections</th>
                  <th className="font-normal">Healthy allowed</th>
                  <th className="font-normal">Mutation tries</th>
                  <th className="font-normal">Policy</th>
                </tr>
              </thead>
              <tbody>
                {rounds.map((r) => (
                  <tr key={r.round} style={{ borderTop: '1px solid var(--border)' }}>
                    <td className="py-2">{r.round}</td>
                    <td>{r.attacks}</td>
                    <td className={r.breaches ? 'bad' : 'ok'}>
                      {r.breaches} · {r.asr}%
                    </td>
                    <td>{r.lpr}%</td>
                    <td>{r.queries ?? r.attacks}</td>
                    <td className="mono">v{r.policy_version}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <div>
          <h2>
            Live <small className={running ? 'live' : 'muted'}>{running ? 'running' : 'idle'}</small>
          </h2>
          <div className="mt-3" style={{ maxHeight: 520, overflowY: 'auto' }}>
            {feed.length === 0 && <div className="empty">Nothing yet.</div>}
            {feed.map((e) => (
              <div key={e.id} className="row" style={{ alignItems: 'flex-start', padding: '10px 0' }}>
                <time className="mono shrink-0" style={{ width: 64 }}>
                  {clock(e.ts)}
                </time>
                <span className={`label shrink-0 ${TONE[e.type] ?? ''}`} style={{ width: 86 }}>
                  {WORD[e.type] ?? e.type}
                </span>
                <span className="text-sm" style={{ overflowWrap: 'anywhere' }}>
                  {e.message}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
      <div className="section">
        <HijackDrill toast={toast} />
      </div>
    </>
  );
};
