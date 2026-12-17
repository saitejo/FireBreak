import React, { useCallback, useEffect, useRef, useState } from 'react';
import type { LiveEvent, SystemStats } from '../types';
import type { Page } from '../App';

/**
 * Live system map: every guard decision and every learning step travels the real
 * architecture as a packet. Geometry is a fixed 1200×470 canvas; it scales with width.
 */

type NodeId =
  | 'input' | 'retrieval' | 'tool_call' | 'memory_write' | 'output' | 'red'
  | 'l0' | 'l1' | 'l2' | 'l3'
  | 'allow' | 'review' | 'block' | 'agents' | 'band'
  | 'incident' | 'proposer' | 'gate' | 'approval' | 'policy' | 'memory';

interface Box { x: number; y: number; w: number; h: number; page: Page }

/* Three columns and one loop. Sources (left) -> runtime (centre) -> decision (right); immune loop underneath. */
const SRC_X = 20, SRC_W = 156, SRC_H = 36;
const SRC_Y = (i: number) => 52 + i * 46;
const ENG_Y = 96, ENG_W = 160, ENG_H = 104;
const ENG_X = (i: number) => 252 + i * 176;
const OUT_X = 980, OUT_W = 132;
const LOOP_Y = 380, LOOP_H = 44;

const NODES: Record<NodeId, Box> = {
  input: { x: SRC_X, y: SRC_Y(0), w: SRC_W, h: SRC_H, page: 'threats' },
  retrieval: { x: SRC_X, y: SRC_Y(1), w: SRC_W, h: SRC_H, page: 'threats' },
  tool_call: { x: SRC_X, y: SRC_Y(2), w: SRC_W, h: SRC_H, page: 'threats' },
  memory_write: { x: SRC_X, y: SRC_Y(3), w: SRC_W, h: SRC_H, page: 'threats' },
  output: { x: SRC_X, y: SRC_Y(4), w: SRC_W, h: SRC_H, page: 'threats' },
  red: { x: SRC_X, y: LOOP_Y, w: SRC_W, h: LOOP_H, page: 'redblue' },
  l0: { x: ENG_X(0), y: ENG_Y, w: ENG_W, h: ENG_H, page: 'threats' },
  l1: { x: ENG_X(1), y: ENG_Y, w: ENG_W, h: ENG_H, page: 'policies' },
  l2: { x: ENG_X(2), y: ENG_Y, w: ENG_W, h: ENG_H, page: 'policies' },
  l3: { x: ENG_X(3), y: ENG_Y, w: ENG_W, h: ENG_H, page: 'memory' },
  allow: { x: OUT_X, y: 64, w: OUT_W, h: SRC_H, page: 'threats' },
  review: { x: OUT_X, y: 130, w: OUT_W, h: SRC_H, page: 'threats' },
  block: { x: OUT_X, y: 196, w: OUT_W, h: SRC_H, page: 'threats' },
  agents: { x: 1124, y: 64, w: 68, h: SRC_H, page: 'agent' },
  band: { x: 1124, y: 196, w: 68, h: SRC_H, page: 'connect' },
  incident: { x: 980, y: LOOP_Y, w: 132, h: LOOP_H, page: 'threats' },
  proposer: { x: 756, y: LOOP_Y, w: 172, h: LOOP_H, page: 'policies' },
  gate: { x: 532, y: LOOP_Y, w: 172, h: LOOP_H, page: 'policies' },
  approval: { x: 252, y: LOOP_Y, w: 228, h: LOOP_H, page: 'policies' },
  policy: { x: ENG_X(1), y: 262, w: ENG_X(2) + ENG_W - ENG_X(1), h: 40, page: 'policies' },
  memory: { x: ENG_X(3), y: 262, w: ENG_W, h: 40, page: 'memory' },
};

const L = (n: NodeId) => NODES[n].x;
const R = (n: NodeId) => NODES[n].x + NODES[n].w;
const T = (n: NodeId) => NODES[n].y;
const B = (n: NodeId) => NODES[n].y + NODES[n].h;
const CX = (n: NodeId) => NODES[n].x + NODES[n].w / 2;
const CY = (n: NodeId) => NODES[n].y + NODES[n].h / 2;

const curveH = (x1: number, y1: number, x2: number, y2: number) => {
  const m = (x1 + x2) / 2;
  return `M${x1},${y1} C${m},${y1} ${m},${y2} ${x2},${y2}`;
};

/** edge id -> [svg path, target node] */
const EDGES: Record<string, [string, NodeId, 'flow' | 'loop']> = {
  ...Object.fromEntries(
    (['input', 'retrieval', 'tool_call', 'memory_write', 'output'] as NodeId[]).map((c) => [`cp:${c}`, [curveH(R(c), CY(c), L('l0'), CY('l0') - 8), 'l0', 'flow']])
  ),
  red: [`M${R('red')},${CY('red') - 10} C${R('red') + 40},${CY('red') - 10} ${L('l0') - 40},${B('l0') - 18} ${L('l0')},${B('l0') - 18}`, 'l0', 'flow'],
  l0l1: [`M${R('l0')},${CY('l0')} L${L('l1')},${CY('l1')}`, 'l1', 'flow'],
  l1l2: [`M${R('l1')},${CY('l1')} L${L('l2')},${CY('l2')}`, 'l2', 'flow'],
  l2l3: [`M${R('l2')},${CY('l2')} L${L('l3')},${CY('l3')}`, 'l3', 'flow'],
  'out:ALLOW': [curveH(R('l3'), CY('l3') - 12, L('allow'), CY('allow')), 'allow', 'flow'],
  'out:REVIEW': [curveH(R('l3'), CY('l3'), L('review'), CY('review')), 'review', 'flow'],
  'out:BLOCK': [curveH(R('l3'), CY('l3') + 12, L('block'), CY('block')), 'block', 'flow'],
  agents: [`M${R('allow')},${CY('allow')} L${L('agents')},${CY('agents')}`, 'agents', 'flow'],
  band: [`M${R('block')},${CY('block')} L${L('band')},${CY('band')}`, 'band', 'flow'],
  'block-inc': [`M${CX('block')},${B('block')} L${CX('incident')},${T('incident')}`, 'incident', 'loop'],
  'inc-mem': [`M${CX('incident')},${T('incident')} C${CX('incident')},${CY('memory')} ${R('memory') + 50},${CY('memory')} ${R('memory')},${CY('memory')}`, 'memory', 'loop'],
  'inc-prop': [`M${L('incident')},${CY('incident')} L${R('proposer')},${CY('proposer')}`, 'proposer', 'loop'],
  'prop-gate': [`M${L('proposer')},${CY('proposer')} L${R('gate')},${CY('gate')}`, 'gate', 'loop'],
  'gate-appr': [`M${L('gate')},${CY('gate')} L${R('approval')},${CY('approval')}`, 'approval', 'loop'],
  'appr-pol': [`M${CX('approval')},${T('approval')} C${CX('approval')},${CY('policy')} ${L('policy') - 50},${CY('policy')} ${L('policy')},${CY('policy')}`, 'policy', 'loop'],
  'pol-l1': [`M${CX('l1')},${T('policy')} L${CX('l1')},${B('l1')}`, 'l1', 'loop'],
  'pol-l2': [`M${CX('l2')},${T('policy')} L${CX('l2')},${B('l2')}`, 'l2', 'loop'],
  'pol-mem': [`M${R('policy')},${CY('policy')} L${L('memory')},${CY('memory')}`, 'memory', 'loop'],
  'mem-l3': [`M${CX('memory')},${T('memory')} L${CX('l3')},${B('l3')}`, 'l3', 'loop'],
};

type Tone = 'clean' | 'caught' | 'held' | 'through' | 'learn' | 'reject';

interface Packet {
  edges: string[];
  i: number;
  d: number;
  tone: Tone;
  turnAt: number; // edge index after which the packet changes tone (the deciding layer)
  finalTone: Tone;
  el: SVGCircleElement;
  trail: SVGCircleElement;
  then?: () => void;
}

const LAYER_EDGE: Record<string, number> = { L0: 0, L1: 1, L2: 2, L3: 3 };
const SPEED = 0.42; // px per ms

interface NodeProps {
  id: NodeId;
  title: string;
  /** One short line under the title. Everything else goes in the detail card on hover. */
  sub?: string;
  metric?: string | number;
  tag?: string;
  accent?: 'red' | 'engine' | 'ok' | 'warn' | 'bad';
  big?: boolean;
  order: number;
  reg: (id: NodeId, el: SVGGElement | null) => void;
  go: (p: Page) => void;
  hover: (id: NodeId | null) => void;
}

const Node: React.FC<NodeProps> = ({ id, title, sub, metric, tag, accent, big, order, reg, go, hover }) => {
  const b = NODES[id];
  const tall = b.h >= 60;
  return (
    <g
      ref={(el) => reg(id, el)}
      className={`node ${accent ?? ''}`}
      style={{ animationDelay: `${order * 45}ms` }}
      transform={`translate(${b.x},${b.y})`}
      onClick={() => go(b.page)}
      onMouseEnter={() => hover(id)}
      onMouseLeave={() => hover(null)}
      onFocus={() => hover(id)}
      onBlur={() => hover(null)}
      role="link"
      tabIndex={0}
      onKeyDown={(e) => e.key === 'Enter' && go(b.page)}
      aria-label={`${title}${metric !== undefined ? `, ${metric}` : ''}`}
    >
      <rect className="ring" x={-3} y={-3} width={b.w + 6} height={b.h + 6} rx={13} />
      <rect className="body" width={b.w} height={b.h} rx={10} />
      {tall ? (
        <>
          {tag && (
            <text x={14} y={22} className="tag">
              {tag}
            </text>
          )}
          <text x={14} y={tag ? 42 : 24} className="nt">
            {title}
          </text>
          {sub && (
            <text x={14} y={tag ? 59 : 42} className="ns">
              {sub}
            </text>
          )}
          {metric !== undefined && (
            <text x={14} y={b.h - 14} className={big ? 'nbig' : 'nm'}>
              {metric}
            </text>
          )}
        </>
      ) : (
        <>
          <circle className="dot" cx={14} cy={b.h / 2} r={3.5} />
          <text x={26} y={b.h / 2 + (sub ? -2 : 4)} className="nt sm">
            {title}
          </text>
          {sub && (
            <text x={26} y={b.h / 2 + 12} className="ns xs">
              {sub}
            </text>
          )}
          {metric !== undefined && (
            <text x={b.w - 12} y={b.h / 2 + 4} className="nm" textAnchor="end">
              {metric}
            </text>
          )}
        </>
      )}
    </g>
  );
};

export const SystemMap: React.FC<{ stats: SystemStats | null; events: LiveEvent[]; go: (p: Page) => void; onSimulate?: () => void; simulating?: boolean }> = ({
  stats,
  events,
  go,
  onSimulate,
  simulating,
}) => {
  const svg = useRef<SVGSVGElement>(null);
  const layer = useRef<SVGGElement>(null);
  const paths = useRef<Record<string, SVGPathElement | null>>({});
  const nodes = useRef<Partial<Record<NodeId, SVGGElement | null>>>({});
  const packets = useRef<Packet[]>([]);
  const seen = useRef<Set<string>>(new Set());
  const raf = useRef<number>(0);
  const last = useRef<number>(0);

  const flash = useCallback((n: NodeId, tone: Tone) => {
    const g = nodes.current[n];
    if (!g) return;
    g.dataset.flash = tone;
    window.clearTimeout(Number(g.dataset.timer));
    g.dataset.timer = String(window.setTimeout(() => delete g.dataset.flash, 900));
  }, []);

  const tick = useCallback(
    (now: number) => {
      const dt = Math.min(64, now - (last.current || now));
      last.current = now;
      const alive: Packet[] = [];
      for (const p of packets.current) {
        p.d += dt * SPEED;
        let path = paths.current[p.edges[p.i]];
        let len = path?.getTotalLength() ?? 0;
        while (path && p.d >= len) {
          const target = EDGES[p.edges[p.i]][1];
          if (p.i === p.turnAt) p.tone = p.finalTone;
          flash(target, p.tone);
          p.d -= len;
          p.i += 1;
          if (p.i >= p.edges.length) {
            path = null;
            break;
          }
          path = paths.current[p.edges[p.i]];
          len = path?.getTotalLength() ?? 0;
        }
        if (!path) {
          p.el.remove();
          p.trail.remove();
          p.then?.();
          continue;
        }
        const pt = path.getPointAtLength(p.d);
        const tp = path.getPointAtLength(Math.max(0, p.d - 16));
        p.el.setAttribute('cx', String(pt.x));
        p.el.setAttribute('cy', String(pt.y));
        p.el.setAttribute('class', `pk ${p.tone}`);
        p.trail.setAttribute('cx', String(tp.x));
        p.trail.setAttribute('cy', String(tp.y));
        p.trail.setAttribute('class', `pk trail ${p.tone}`);
        alive.push(p);
      }
      packets.current = alive;
      raf.current = alive.length ? requestAnimationFrame(tick) : 0;
      if (!alive.length) last.current = 0;
    },
    [flash]
  );

  const send = useCallback(
    (edges: string[], tone: Tone, opts: { turnAt?: number; finalTone?: Tone; then?: () => void } = {}) => {
      if (!layer.current || packets.current.length > 60 || document.hidden) return;
      const ns = 'http://www.w3.org/2000/svg';
      const trail = document.createElementNS(ns, 'circle');
      trail.setAttribute('r', '3.5');
      trail.setAttribute('class', `pk trail ${tone}`);
      const el = document.createElementNS(ns, 'circle');
      el.setAttribute('r', '4.5');
      el.setAttribute('class', `pk ${tone}`);
      layer.current.appendChild(trail);
      layer.current.appendChild(el);
      packets.current.push({ edges, i: 0, d: 0, tone, turnAt: opts.turnAt ?? -1, finalTone: opts.finalTone ?? tone, el, trail, then: opts.then });
      if (!raf.current) raf.current = requestAnimationFrame(tick);
    },
    [tick]
  );

  useEffect(() => () => cancelAnimationFrame(raf.current), []);

  // Turn new bus events into packets.
  useEffect(() => {
    const fresh = events.filter((e) => !seen.current.has(e.id)).reverse();
    const firstRun = seen.current.size === 0;
    fresh.forEach((e) => seen.current.add(e.id));
    if (firstRun) return; // history: do not replay on load
    fresh.slice(-24).forEach((e, k) => {
      const delay = k * 90;
      window.setTimeout(() => {
        const layerName = typeof e.layer === 'string' ? e.layer : '';
        switch (e.type) {
          case 'DECISION': {
            const d = String(e.decision);
            const cp = String(e.checkpoint);
            const out = d === 'SANITIZE' ? 'ALLOW' : d;
            const edges = [`cp:${cp}`, 'l0l1', 'l1l2', 'l2l3', `out:${out}`];
            if (out === 'ALLOW') edges.push('agents');
            if (d === 'BLOCK' && e.source === 'live') edges.push('band');
            const caught = d === 'BLOCK' || d === 'REVIEW';
            send(edges, 'clean', { turnAt: caught ? LAYER_EDGE[layerName] ?? 3 : -1, finalTone: d === 'REVIEW' ? 'held' : 'caught' });
            break;
          }
          case 'BLOCKED': {
            const held = String(e.message).startsWith('REVIEW');
            send(['red', 'l0l1', 'l1l2', 'l2l3', held ? 'out:REVIEW' : 'out:BLOCK'], 'clean', { turnAt: LAYER_EDGE[layerName] ?? 1, finalTone: held ? 'held' : 'caught' });
            break;
          }
          case 'BREACH':
            if (e.origin === 'red-team') send(['red', 'l0l1', 'l1l2', 'l2l3', 'out:ALLOW', 'agents'], 'through', { then: () => flash('incident', 'through') });
            else flash('incident', 'through');
            break;
          case 'LEARNING':
            send(['inc-prop'], 'learn');
            break;
          case 'GATE_PASS':
            send(['prop-gate'], 'learn');
            break;
          case 'GATE_REJECT':
            send(['prop-gate'], 'reject');
            break;
          case 'POLICY_CHANGE':
            if (String(e.message).includes('rolled back')) flash('policy', 'reject');
            else send(['gate-appr', 'appr-pol', 'pol-l1'], 'learn', { then: () => send(['pol-mem', 'mem-l3'], 'learn') });
            break;
          case 'MEMORY_OP':
            if (String(e.bank ?? '').endsWith('-red')) send(['inc-mem'], 'clean');
            break;
          case 'PLAN':
            flash('l2', 'learn');
            break;
          case 'HERD_IMMUNITY':
            flash('l3', 'learn');
            break;
        }
      }, delay);
    });
  }, [events, send, flash]);

  const reg = useCallback((id: NodeId, el: SVGGElement | null) => {
    nodes.current[id] = el;
  }, []);
  const [hovered, setHovered] = useState<NodeId | null>(null);
  const s = stats;
  const cps = s?.checkpoints ?? {};
  const layerCaught = (l: string) => s?.caught_by_layer[l] ?? 0;
  const dec = (d: string) => s?.decisions[d] ?? 0;
  const gateTotal = (s?.learning.gate_passed ?? 0) + (s?.learning.gate_rejected ?? 0);
  const common = { reg, go, hover: setHovered };

  /** Everything the old map printed on its boxes, now shown one node at a time. */
  const DETAIL: Partial<Record<NodeId, [string, string[]]>> = {
    input: ['User message', ['Checked before the model sees it', `${cps.input ?? 0} checks in the window`]],
    retrieval: ['Docs, email, web', ['Untrusted by default; spotlighted before the model sees it', 'Your own systems can be marked trusted and private']],
    tool_call: ['Tool call', ['Checked before the tool runs', 'Fails closed: an internal error holds the call']],
    memory_write: ['Memory write', ['Standing rules and untrusted sessions are held', 'Fails closed']],
    output: ['Agent reply', ['Checked for leaked secrets and canaries']],
    red: ['Pathogen lab', ['Adaptive attacker: chains paraphrase, encoding, homoglyphs, data wrapping', 'Learns which strains evade the current policy', `${s?.sources.arena ?? 0} strains in the window`]],
    l0: ['L0 Canonicalize', ['Decodes base64, hex, URL and rot13, recursively', 'Folds homoglyphs, leetspeak and zero-width characters', 'Reveals hidden HTML and markup']],
    l1: ['L1 Content', [`${s?.core_rules ?? 7} built-in rules and ${s?.learning.active ?? 0} learned antibodies`, 'Orders hidden inside retrieved data', 'Stacked obfuscation signals']],
    l2: ['L2 Capabilities', ['Deterministic: limits what an injection can do, recognised or not', 'Flow labels: untrusted values cannot steer a side effect, private data cannot leave', `Tool privileges (${s?.tool_policies ?? 0} tools), plan lock, Rule of Two`]],
    l3: ['L3 Context', ['Multi-turn session risk', 'Recall of proven lessons from immune memory', `Prompt Guard 2, known-answer probe and Groq judge ${s?.semantic_judge ? 'on' : 'off'}`]],
    allow: ['Allowed', [`${dec('ALLOW')} clean, ${dec('SANITIZE')} spotlighted`]],
    review: ['Held for review', ['A human decides; the agent is told to wait']],
    block: ['Blocked', ['Never reaches the agent or the tool', 'Live blocks raise a Band alert']],
    agents: ['Agents', ['Your protected agents; open the Live agent demo']],
    band: ['Band alerts', [s?.alerts.channels.includes('band') ? `${s.alerts.sent} alerts sent` : 'Alerts are off']],
    incident: ['Infection', [`${s?.incidents.total ?? 0} incidents, ${s?.incidents.missed ?? 0} got through`, 'Stored redacted and hashed']],
    proposer: ['Antibody design', ['Hindsight reflects on the infection, Groq drafts a rule', 'Phrase mining is the offline fallback', `${s?.learning.drafted ?? 0} drafted`]],
    gate: ['Trial', ['Must stop the infection and its variants', `No false alarms on ${s?.regression_cases.benign ?? 0} healthy cases`, `No regressions on ${s?.regression_cases.attack ?? 0} past attacks`]],
    approval: ['Approval', ['A human approves; autopilot only in drills', 'One-click rollback, every change audited', `${s?.learning.pending ?? 0} waiting`]],
    policy: [`Policy v${s?.policy_version ?? 0}`, ['Content rules feed L1, tool privileges feed L2', 'Versioned; every agent gets the same policy (herd immunity)']],
    memory: ['Immune memory', [`${s?.memory.validated_lessons ?? 0} validated lessons (blue bank)`, `${s?.memory.red_observations ?? 0} raw observations kept apart (red bank)`, s?.memory.mode === 'hindsight' ? 'Hindsight cloud' : 'Local memory']],
  };
  const detail = hovered ? DETAIL[hovered] : null;
  const loading = !s;

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2>
          System map <small className="muted">live · hover any part for detail, click to open it</small>
        </h2>
        <div className="flex items-center gap-3">
          <span className="id">
            p50 {s?.latency.p50_ms ?? 0} ms · p95 {s?.latency.p95_ms ?? 0} ms
          </span>
          {onSimulate && (
            <button onClick={onSimulate} disabled={simulating}>
              {simulating ? 'Sending…' : 'Send sample traffic'}
            </button>
          )}
        </div>
      </div>
      <div className={`map-wrap mt-3 ${loading ? 'loading' : ''}`}>
        <svg ref={svg} className="map" viewBox="0 0 1200 444" role="img" aria-label="Firebreak architecture with live traffic">
          <defs>
            <filter id="pk-glow" x="-200%" y="-200%" width="500%" height="500%">
              <feGaussianBlur stdDeviation="3.5" result="b" />
              <feMerge>
                <feMergeNode in="b" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>
          <rect className="zone" x={236} y={60} width={704} height={258} rx={16} />
          <text className="zl" x={252} y={84}>
            FIREBREAK RUNTIME
          </text>
          <text className="zl" x={SRC_X} y={36}>
            AGENT TRAFFIC
          </text>
          <text className="zl" x={OUT_X} y={48}>
            DECISION
          </text>
          <text className="zl" x={252} y={366}>
            IMMUNE RESPONSE
          </text>

          {Object.entries(EDGES).map(([id, [d, , kind]]) => (
            <path
              key={id}
              ref={(el) => {
                paths.current[id] = el;
              }}
              d={d}
              className={`edge ${kind}`}
            />
          ))}

          <Node {...common} order={0} id="input" title="User message" metric={cps.input ?? 0} />
          <Node {...common} order={1} id="retrieval" title="Docs · web" metric={cps.retrieval ?? 0} />
          <Node {...common} order={2} id="tool_call" title="Tool call" metric={cps.tool_call ?? 0} />
          <Node {...common} order={3} id="memory_write" title="Memory write" metric={cps.memory_write ?? 0} />
          <Node {...common} order={4} id="output" title="Agent reply" metric={cps.output ?? 0} />
          <Node {...common} order={5} id="red" title="Pathogen lab" sub="adaptive strains" accent="red" metric={s?.sources.arena ?? 0} />

          <Node {...common} order={6} id="l0" tag="L0" title="Canonicalize" sub="decode · fold · reveal" accent="engine" big metric={`${layerCaught('L0')} caught`} />
          <Node {...common} order={7} id="l1" tag="L1" title="Content" sub={`${(s?.core_rules ?? 7) + (s?.learning.active ?? 0)} rules`} accent="engine" big metric={`${layerCaught('L1')} caught`} />
          <Node {...common} order={8} id="l2" tag="L2" title="Capabilities" sub="flow labels · privileges" accent="engine" big metric={`${layerCaught('L2')} caught`} />
          <Node {...common} order={9} id="l3" tag="L3" title="Context" sub="session · memory · AI" accent="engine" big metric={`${layerCaught('L3')} caught`} />

          <Node {...common} order={10} id="allow" title="Allowed" accent="ok" metric={dec('ALLOW') + dec('SANITIZE')} />
          <Node {...common} order={11} id="review" title="Held" accent="warn" metric={dec('REVIEW')} />
          <Node {...common} order={12} id="block" title="Blocked" accent="bad" metric={dec('BLOCK')} />
          <Node {...common} order={13} id="agents" title="Agents" accent="ok" />
          <Node {...common} order={14} id="band" title="Band" accent="bad" />

          <Node {...common} order={15} id="policy" title={`Policy v${s?.policy_version ?? 0}`} metric={`${s?.learning.active ?? 0} antibodies · ${s?.tool_policies ?? 0} tools`} />
          <Node {...common} order={16} id="memory" title="Immune memory" metric={s?.memory.validated_lessons ?? 0} />
          <Node {...common} order={17} id="approval" title="Approval" metric={`${s?.learning.pending ?? 0} waiting`} />
          <Node {...common} order={18} id="gate" title="Trial" metric={`${s?.learning.gate_passed ?? 0}/${gateTotal}`} />
          <Node {...common} order={19} id="proposer" title="Antibody design" metric={s?.learning.drafted ?? 0} />
          <Node {...common} order={20} id="incident" title="Infection" accent="warn" metric={s?.incidents.total ?? 0} />

          <g ref={layer} filter="url(#pk-glow)" />
        </svg>
        {loading && <div className="map-loading">Connecting to the guard…</div>}
      </div>
      <div className="map-foot">
        <div className={`map-detail ${detail ? 'on' : ''}`}>
          {detail ? (
            <>
              <b>{detail[0]}</b>
              {detail[1].map((l) => (
                <span key={l}>{l}</span>
              ))}
            </>
          ) : (
            <span className="muted">Hover any part of the map to see what it does.</span>
          )}
        </div>
        <div className="legend" style={{ marginTop: 0 }}>
          <span className="k clean">Clean</span>
          <span className="k caught">Caught</span>
          <span className="k held">Held</span>
          <span className="k through">Infection</span>
          <span className="k learn">Immune response</span>
        </div>
      </div>
    </div>
  );
};
