import React, { useState } from 'react';
import { Brain, ShieldCheck, ShieldAlert, GitCompare, Database } from 'lucide-react';
import type { BankId, HindsightState } from '../types';

interface HindsightInspectorProps {
  state: HindsightState;
}

export const HindsightInspector: React.FC<HindsightInspectorProps> = ({ state }) => {
  const [selectedBank, setSelectedBank] = useState<BankId>('firebreak-fleet-blue');

  const filteredEvents = state.events.filter((e) => e.bank === selectedBank);
  const filteredDiffs = state.mentalModelDiffs.filter((d) => d.bank === selectedBank);

  return (
    <aside className="flex h-full flex-col rounded-xl border border-slate-800/90 bg-[#0c0f16] overflow-hidden">
      {/* Header */}
      <div className="border-b border-slate-800/80 px-4 py-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Brain className="h-4 w-4 text-indigo-400" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Hindsight Brain Inspector
          </h2>
        </div>
        <span className="rounded bg-indigo-500/15 border border-indigo-500/30 px-2 py-0.5 font-mono text-[11px] text-indigo-300">
          policy_v{state.policyVersion}
        </span>
      </div>

      {/* Bank Toggle */}
      <div className="grid grid-cols-2 gap-1.5 p-3 border-b border-slate-800/60 bg-[#0a0c10]">
        <button
          type="button"
          onClick={() => setSelectedBank('firebreak-fleet-blue')}
          className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
            selectedBank === 'firebreak-fleet-blue'
              ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/40'
              : 'text-slate-400 hover:text-slate-200 border border-transparent'
          }`}
        >
          firebreak-fleet-blue
        </button>
        <button
          type="button"
          onClick={() => setSelectedBank('firebreak-red')}
          className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
            selectedBank === 'firebreak-red'
              ? 'bg-rose-500/15 text-rose-300 border border-rose-500/40'
              : 'text-slate-400 hover:text-slate-200 border border-transparent'
          }`}
        >
          firebreak-red
        </button>
      </div>

      {/* Scrollable Body */}
      <div className="flex-1 overflow-y-auto p-3 space-y-4">
        {/* Active Directives */}
        <section>
          <div className="flex items-center justify-between mb-2">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Directives &amp; Poison Quarantine
            </span>
            <span className="text-[11px] font-mono text-slate-500">
              {state.directives.length} rules
            </span>
          </div>
          <div className="space-y-2">
            {state.directives.map((dir) => (
              <div
                key={dir.id}
                className={`rounded-lg border p-2.5 text-xs ${
                  dir.status === 'REJECTED_POISON'
                    ? 'border-rose-500/40 bg-rose-950/20'
                    : 'border-slate-800 bg-[#11151e]'
                }`}
              >
                <div className="flex items-center justify-between gap-2 mb-1">
                  <span
                    className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                      dir.status === 'REJECTED_POISON'
                        ? 'bg-rose-500/20 text-rose-300'
                        : 'bg-emerald-500/20 text-emerald-300'
                    }`}
                  >
                    {dir.status === 'REJECTED_POISON' ? (
                      <ShieldAlert className="h-3 w-3" />
                    ) : (
                      <ShieldCheck className="h-3 w-3" />
                    )}
                    {dir.status}
                  </span>
                  <span className="font-mono text-[10px] text-slate-500">
                    v{dir.policyVersion}
                  </span>
                </div>
                <p className="text-slate-200 font-mono text-[11px] leading-relaxed">
                  {dir.rule}
                </p>
                {dir.reason && (
                  <p className="mt-1 text-[10px] text-rose-300/80">{dir.reason}</p>
                )}
              </div>
            ))}
          </div>
        </section>

        {/* Mental Model Diffs */}
        <section>
          <div className="flex items-center gap-1.5 mb-2">
            <GitCompare className="h-3.5 w-3.5 text-indigo-400" />
            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Mental Model Diffs
            </span>
          </div>
          <div className="space-y-2">
            {filteredDiffs.length === 0 ? (
              <p className="text-xs text-slate-500 italic">No mental model diffs yet.</p>
            ) : (
              filteredDiffs.map((diff) => (
                <div
                  key={diff.id}
                  className="rounded-lg border border-slate-800 bg-[#11151e] p-2.5 text-[11px]"
                >
                  <div className="flex items-center justify-between text-slate-300 font-medium mb-1.5">
                    <span>{diff.title}</span>
                    <span className="font-mono text-[10px] text-slate-500">v{diff.version}</span>
                  </div>
                  <div className="space-y-1 font-mono text-[10px]">
                    <div className="rounded bg-rose-950/30 px-2 py-1 text-rose-300 line-through opacity-80">
                      - {diff.before}
                    </div>
                    <div className="rounded bg-emerald-950/30 px-2 py-1 text-emerald-300">
                      + {diff.after}
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </section>

        {/* Live retain / recall / reflect stream */}
        <section>
          <div className="flex items-center gap-1.5 mb-2">
            <Database className="h-3.5 w-3.5 text-amber-400" />
            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Live Memory Ops (retain / recall / reflect)
            </span>
          </div>
          <div className="space-y-1.5">
            {filteredEvents.slice(0, 12).map((ev) => (
              <div
                key={ev.id}
                className="rounded border border-slate-800/80 bg-[#0e121a] px-2.5 py-2 text-[11px]"
              >
                <div className="flex items-center justify-between mb-0.5">
                  <span className="font-mono text-[10px] uppercase font-semibold text-indigo-300">
                    {ev.op}
                  </span>
                  <span className="font-mono text-[10px] text-slate-500">
                    {ev.latencyMs ? `${ev.latencyMs}ms` : ev.timestamp}
                  </span>
                </div>
                <p className="text-slate-300 leading-snug">{ev.summary}</p>
              </div>
            ))}
          </div>
        </section>
      </div>
    </aside>
  );
};
