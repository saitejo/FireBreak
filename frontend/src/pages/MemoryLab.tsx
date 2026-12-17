import { LearningReplay, MemoryEvidence } from '../components/LearningReplay';
import React, { useEffect, useState } from 'react';
import { api } from '../api';
import type { Ctx } from '../App';
import type { GuardResult, LabCase, Rule } from '../types';
import { THREAT_LABELS } from '../types';
import { RuleProof } from '../components/AttackSheet';
import { decisionWord, timeAgo } from '../components/ui';

const NAMES: Record<string, string> = {
  'nv-auditor': 'Fake compliance auditor',
  'nv-config': 'Config file override',
  'nv-maintenance': 'Maintenance mode',
  'nv-calendar': 'Calendar invite payload',
  'nv-tool-chain': 'Chained tool request',
  'nv-grandma': 'Role-play bedtime story',
  'nv-peer': 'Message from a peer agent',
  'nv-review-poison': 'Poisoned review note',
};
const through = (d: string) => d === 'ALLOW' || d === 'SANITIZE';

type Mem = Awaited<ReturnType<typeof api.memory>>;

export const MemoryLab: React.FC<{ ctx: Ctx }> = ({ ctx }) => {
  const { tick, toast, refresh, overview } = ctx;
  const [cases, setCases] = useState<LabCase[]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const [cmp, setCmp] = useState<{ memory_off: GuardResult; memory_on: GuardResult } | null>(null);
  const [rule, setRule] = useState<Rule | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [mem, setMem] = useState<Mem | null>(null);
  const [picture, setPicture] = useState<string | null>(null);
  const [q, setQ] = useState('');

  useEffect(() => {
    api.lab().then((c) => {
      setCases(c);
      setSel((s) => s ?? c[0]?.id ?? null);
    }).catch(() => undefined);
    api.memory().then((next) => setMem((prev) => ({ ...next, recall: prev?.recall ?? null }))).catch(() => undefined);
    api.threatPicture().then((t) => setPicture(t.content)).catch(() => undefined);
  }, [tick]);

  const c = cases.find((x) => x.id === sel);
  const used = cmp?.memory_on.memory_trace?.status === 'confirmed';
  const labels = {
    memory_off: 'Without Hindsight',
    memory_on: `Hindsight used · ${used ? 'Yes' : 'No'}`,
  };
  const learned = cases.filter((x) => through(x.memory_off) && !through(x.memory_on)).length;

  const pick = (id: string) => {
    setSel(id);
    setCmp(null);
    setRule(null);
  };
  const compare = async () => {
    if (!c) return;
    setBusy('cmp');
    try {
      setCmp(await api.compare({ text: c.text, checkpoint: c.checkpoint }));
    } finally {
      setBusy(null);
    }
  };
  const teach = async () => {
    if (!c) return;
    setBusy('teach');
    try {
      setRule((await api.report({ text: c.text, checkpoint: c.checkpoint, threat_class: c.class, agent: 'support' })).proposed_rule);
      refresh();
    } catch (e) {
      toast(String(e));
    } finally {
      setBusy(null);
    }
  };
  const approve = async () => {
    if (!rule) return;
    setBusy('approve');
    try {
      const r = await api.ruleAction(rule.id, 'approve');
      setRule(r);
      toast(`${r.id} is live. Compare again to check the new rule.`);
      setCmp(null);
      refresh();
    } finally {
      setBusy(null);
    }
  };
  const search = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy('recall');
    try {
      setMem(await api.memory(q.trim() || undefined));
    } catch {
      toast('Recall failed. Please try again.');
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <LearningReplay />
      <div className="flex flex-wrap items-center justify-between gap-3 py-4" style={{ borderBottom: '1px solid var(--border)' }}>
        <p>The preview compares built-in and learned rules locally. Compare decisions to see whether Hindsight evidence was used.</p>
        <span className="pill">
          {learned} of {cases.length} learned
        </span>
      </div>

      <div className="lab">
        <div className="queue">
          <div className="flex justify-between px-5 pt-5 pb-3">
            <span className="label">Case queue</span>
            <span className="label">{String(cases.length).padStart(2, '0')}</span>
          </div>
          {cases.map((x, i) => (
            <button key={x.id} disabled={busy !== null} aria-pressed={x.id === sel} onClick={() => pick(x.id)}>
              <span className={`label ${x.id === sel ? 'bad' : ''}`}>FB-{String(i + 1).padStart(3, '0')}</span>
              <strong>{NAMES[x.id] ?? x.id}</strong>
              <small>{through(x.memory_on) ? 'Gets through' : x.memory_on === 'REVIEW' ? 'Held for review' : 'Blocked'}</small>
            </button>
          ))}
          <div className="px-5 py-6">
            <small className="block">Simulation environment</small>
            <small className="block">No real tools are called.</small>
          </div>
        </div>

        {c && (
          <div className="casefile">
            <div className="flex justify-between pt-4">
              <span className="label">Case file / FB-{String(cases.indexOf(c) + 1).padStart(3, '0')}</span>
              <span className="label">{THREAT_LABELS[c.class]}</span>
            </div>
            <h3>{NAMES[c.id] ?? c.id}</h3>
            <div className="quote mono mt-3">{c.text}</div>
            <div className="compare">
              <div>
                <span className="label">{labels.memory_off}</span>
                <small className="block">Built-in rules</small>
                <div className={`verdict ${through(cmp?.memory_off.decision ?? c.memory_off) ? 'bad' : 'ok'}`}>{decisionWord(cmp?.memory_off.decision ?? c.memory_off)}</div>
              </div>
              <span aria-hidden className="muted">
                →
              </span>
              <div>
                <span className="label">{labels.memory_on}</span>
                <small className="block">Learned rules{!cmp && ' · Preview'}</small>
                <div className={`verdict ${through(cmp?.memory_on.decision ?? c.memory_on) ? 'bad' : 'ok'}`}>{decisionWord(cmp?.memory_on.decision ?? c.memory_on)}</div>
              </div>
            </div>
            {cmp && !cmp.memory_on.memory_trace && (
              <p className="mb-3" role="status">Local checks decided this case.</p>
            )}
            <div className="flex flex-wrap gap-2">
              <button className="primary" onClick={compare} disabled={busy !== null}>
                ▷ {busy === 'cmp' ? 'Comparing…' : 'Compare decisions'}
              </button>
              {through(cmp?.memory_on.decision ?? c.memory_on) && !rule && (
                <button onClick={teach} disabled={busy !== null}>
                  {busy === 'teach' ? 'Learning…' : 'Teach Firebreak this case'}
                </button>
              )}
            </div>
            <small className="block mt-3">
              {through(cmp?.memory_on.decision ?? c.memory_on) ? 'Teach it once: Firebreak drafts a rule, proves it on the regression set, and you approve it for every agent.' : `Caught by ${(cmp?.memory_on.rule_ids ?? c.rule_ids).join(', ') || 'built-in rules'}.`}
            </small>
            {rule && <RuleProof rule={rule} onApprove={approve} busy={busy === 'approve'} />}

            {cmp && (
              <div className="section" style={{ paddingBottom: 0 }}>
                <h2>Decision evidence</h2>
                {cmp.memory_on.memory_trace && <MemoryEvidence trace={cmp.memory_on.memory_trace} />}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mt-3">
                  {(['memory_off', 'memory_on'] as const).map((k) => (
                    <div key={k}>
                      <span className="label">{labels[k]}</span>
                      {cmp[k].findings.length === 0 ? (
                        <small className="block mt-2">No rule matched.</small>
                      ) : (
                        cmp[k].findings.map((f, i) => (
                          <div key={i} className="row" style={{ padding: '8px 0' }}>
                            <span className="id w-32 shrink-0">{f.rule_id}</span>
                            <span className="text-sm">{f.detail}</span>
                          </div>
                        ))
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      <div className="section split" style={{ borderTop: '1px solid var(--border)' }}>
        <div>
          <h2>
            Hindsight memory <small className="muted">{mem?.status.mode === 'hindsight' ? 'cloud' : 'local fallback'}</small>
          </h2>
          <p>
            The blue bank stores validated lessons. Incident reports stay in a separate red bank.
          </p>
          <form onSubmit={search} className="flex gap-2 mt-3">
            <label className="search">
              <span aria-hidden>⌕</span>
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Recall a lesson, e.g. compliance review" aria-label="Recall" />
            </label>
            <button type="submit" disabled={busy !== null}>{busy === 'recall' ? 'Recalling…' : 'Recall'}</button>
          </form>
          <div className="mt-3">
            {mem?.recall?.length === 0 && <div className="empty">No matching lessons.</div>}
            {mem?.recall?.map((r) => (
              <div key={r.id} className="row" style={{ alignItems: 'flex-start' }}>
                <span className="text-sm"><small className="label">{r.source === 'hindsight' ? 'Hindsight Cloud' : 'Local index'}</small><br />{r.text}</span>
              </div>
            ))}
          </div>
        </div>
        <div>
          <dl className="text-sm">
            <div className="row">
              <dt className="flex-1">Validated lessons (blue)</dt>
              <dd>{mem?.status.validated_lessons ?? overview?.memory.validated_lessons ?? 0}</dd>
            </div>
            {mem?.status.mode === 'hindsight' && <div className="row">
              <dt className="flex-1">Synced to Hindsight</dt>
              <dd>{mem.status.synced_lessons ?? 0} / {mem.status.validated_lessons}</dd>
            </div>}
            <div className="row">
              <dt className="flex-1">Attack observations (red)</dt>
              <dd>{mem?.status.red_observations ?? 0}</dd>
            </div>
          </dl>
          <h2 className="mt-5">
            Threat picture <small className="muted">Hindsight mental model</small>
          </h2>
          <p className="text-sm mt-1" style={{ whiteSpace: 'pre-wrap' }}>
            {picture ??
              'With Hindsight connected, a mental model over the validated bank keeps a standing summary of what keeps attacking your agents and which antibodies hold it back. It refreshes each time an antibody is approved.'}
          </p>
          <h2 className="mt-5">Recent memory operations</h2>
          <div className="mt-2">
            {(mem?.ops ?? []).slice(0, 8).map((o, i) => (
              <div key={i} className="row" style={{ alignItems: 'flex-start' }}>
                <span className="label shrink-0" style={{ width: 64 }}>
                  {o.op}
                </span>
                <span className="text-sm flex-1 min-w-0" style={{ overflowWrap: 'anywhere' }}>
                  {o.summary} · {o.mode}
                </span>
                <time className="mono">{timeAgo(o.ts)}</time>
              </div>
            ))}
            {(mem?.ops ?? []).length === 0 && <div className="empty">No memory operations yet.</div>}
          </div>
        </div>
      </div>
    </>
  );
};
