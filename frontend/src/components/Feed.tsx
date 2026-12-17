import React from 'react';
import { Activity } from 'lucide-react';
import type { LiveEvent } from '../types';
import { clock } from './ui';

const TONE: Record<string, string> = {
  BREACH: 'text-rose-400',
  ATTACK_START: 'text-rose-300/80',
  BLOCKED: 'text-amber-300',
  HERD_IMMUNITY: 'text-emerald-300',
  GATE_PASS: 'text-emerald-400',
  GATE_REJECT: 'text-rose-300',
  POLICY_CHANGE: 'text-indigo-300',
  LEARNING: 'text-violet-300',
  ROUND_COMPLETE: 'text-sky-300',
  ROUND_START: 'text-sky-300',
  MEMORY_OP: 'text-fuchsia-300',
  DECISION: 'text-slate-300',
};

const LABEL: Record<string, string> = {
  ATTACK_START: 'RED',
  BLOCKED: 'BLUE',
  BREACH: 'GOT THROUGH',
  LEARNING: 'LEARNING',
  GATE_PASS: 'GATE PASS',
  GATE_REJECT: 'GATE REJECT',
  POLICY_CHANGE: 'POLICY',
  HERD_IMMUNITY: 'SHARED LESSON',
  ROUND_COMPLETE: 'ROUND',
  ROUND_START: 'ROUND',
  MEMORY_OP: 'HINDSIGHT',
  DECISION: 'GUARD',
};

export const Feed: React.FC<{ events: LiveEvent[]; title?: string; filter?: (e: LiveEvent) => boolean; height?: string }> = ({
  events,
  title = 'Live activity',
  filter,
  height = 'max-h-64',
}) => {
  const shown = (filter ? events.filter(filter) : events).slice(0, 120);
  return (
    <div className="rounded-xl border border-slate-800/90 bg-[#0c0f16] p-3">
      <div className="flex items-center gap-1.5 mb-2">
        <Activity className="h-3.5 w-3.5 text-indigo-400" />
        <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">{title}</span>
      </div>
      <div className={`${height} overflow-y-auto space-y-1 font-mono text-[11px]`}>
        {shown.length === 0 ? (
          <p className="text-slate-500">Nothing yet. Try an attack, or run the Red vs Blue exercise.</p>
        ) : (
          shown.map((ev) => (
            <div key={ev.id} className="flex items-center gap-2 text-slate-300">
              <span className="text-slate-500 shrink-0">{clock(ev.ts)}</span>
              <span className={`font-semibold shrink-0 w-[92px] ${TONE[ev.type] ?? 'text-slate-300'}`}>[{LABEL[ev.type] ?? ev.type}]</span>
              <span className="truncate" title={String(ev.excerpt ?? ev.message)}>
                {ev.type === 'DECISION' ? `${ev.decision} · ${ev.checkpoint} · ${ev.agent} · ${ev.excerpt}` : ev.message}
              </span>
            </div>
          ))
        )}
      </div>
    </div>
  );
};
