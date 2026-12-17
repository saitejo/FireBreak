import React, { useState } from 'react';
import { Swords, Play, RotateCcw } from 'lucide-react';
import { api } from '../api';
import type { LiveEvent, NodeStatus, Round } from '../types';
import { ActionGraph } from './ActionGraph';
import { EvolutionCurve } from './EvolutionCurve';
import { Feed } from './Feed';
import { Button, Card, Stat } from './ui';

interface Props {
  rounds: Round[];
  running: boolean;
  events: LiveEvent[];
  nodeStatuses: Record<string, NodeStatus>;
  activeTarget: string | null;
  lastEventLabel: string;
  llmAvailable: boolean;
  onChange: () => void;
}

const ARENA_TYPES = new Set(['ROUND_START', 'ATTACK_START', 'BLOCKED', 'BREACH', 'LEARNING', 'GATE_PASS', 'GATE_REJECT', 'POLICY_CHANGE', 'HERD_IMMUNITY', 'ROUND_COMPLETE']);

export const Arena: React.FC<Props> = ({ rounds, running, events, nodeStatuses, activeTarget, lastEventLabel, llmAvailable, onChange }) => {
  const [autopilot, setAutopilot] = useState(true);
  const [useLlm, setUseLlm] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const start = async () => {
    setError(null);
    try {
      await api.runArena(6, autopilot, useLlm);
      onChange();
    } catch (e) {
      setError(String(e));
    }
  };
  const reset = async () => {
    await api.resetArena();
    onChange();
  };

  const curve = rounds.map((r) => ({ round: r.round, label: `Round ${r.round}`, asr: r.asr, lpr: r.lpr }));
  const first = rounds[0];
  const last = rounds[rounds.length - 1];
  const herd = events.filter((e) => e.type === 'HERD_IMMUNITY').length;

  return (
    <div className="flex flex-col gap-4">
      <Card
        title="Red Team vs Blue Team"
        icon={<Swords className="h-3.5 w-3.5 text-rose-400" />}
        subtitle="Red mutates real attack techniques against your live policy. Whatever gets through becomes a lesson; the regression gate proves it before it protects every agent."
        right={
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-1.5 text-xs text-slate-300">
              <input type="checkbox" checked={autopilot} onChange={(e) => setAutopilot(e.target.checked)} className="accent-indigo-500" />
              Auto-approve rules that pass the gate
            </label>
            {llmAvailable && (
              <label className="flex items-center gap-1.5 text-xs text-slate-300">
                <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} className="accent-indigo-500" />
                Groq paraphrase attacks
              </label>
            )}
            <Button tone="ghost" onClick={reset} disabled={running}>
              <RotateCcw className="h-3.5 w-3.5" /> Reset learning
            </Button>
            <Button tone="success" onClick={start} disabled={running}>
              <Play className="h-3.5 w-3.5" /> {running ? 'Exercise running…' : 'Run 6-round exercise'}
            </Button>
          </div>
        }
      >
        {error && <p className="text-xs text-rose-400">{error}</p>}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <Stat label="Got through, round 1" value={first ? `${first.asr}%` : '—'} tone="rose" />
          <Stat label="Got through, latest" value={last ? `${last.asr}%` : '—'} tone={last && last.asr < 5 ? 'emerald' : 'amber'} />
          <Stat label="Legit requests allowed" value={last ? `${last.lpr}%` : '—'} tone="emerald" />
          <Stat label="Shared-lesson saves" value={herd} tone="indigo" hint="Attacks on one agent stopped by a lesson learned from another agent" />
        </div>
      </Card>

      <ActionGraph nodeStatuses={nodeStatuses} activeTarget={activeTarget} lastEventLabel={lastEventLabel} />

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <EvolutionCurve data={curve} />
        <Card title="Rounds" subtitle="Each round, Red retries every technique with a new mutation, preferring the ones that worked.">
          <table className="w-full text-xs">
            <thead className="text-slate-500 text-[11px] uppercase">
              <tr>
                <th className="text-left font-medium py-1">Round</th>
                <th className="text-right font-medium">Attacks</th>
                <th className="text-right font-medium">Got through</th>
                <th className="text-right font-medium">Legit allowed</th>
                <th className="text-right font-medium">Policy</th>
              </tr>
            </thead>
            <tbody className="font-mono">
              {rounds.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-3 text-slate-500 font-sans">
                    Run the exercise to watch Blue learn.
                  </td>
                </tr>
              )}
              {rounds.map((r) => (
                <tr key={r.round} className="border-t border-slate-800/70">
                  <td className="py-1.5">R{r.round}</td>
                  <td className="text-right">{r.attacks}</td>
                  <td className={`text-right ${r.breaches ? 'text-rose-400' : 'text-emerald-400'}`}>
                    {r.breaches} ({r.asr}%)
                  </td>
                  <td className="text-right text-emerald-400">{r.lpr}%</td>
                  <td className="text-right text-indigo-300">v{r.policy_version}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>

      <Feed events={events} title="Exercise log" filter={(e) => ARENA_TYPES.has(e.type)} height="max-h-80" />
    </div>
  );
};
