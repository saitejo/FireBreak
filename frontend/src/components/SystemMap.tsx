import React, { useCallback, useEffect, useRef } from 'react';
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

const CP_Y: Record<string, number> = { input: 26, retrieval: 84, tool_call: 142, memory_write: 200, output: 258 };

const NODES: Record<NodeId, Box> = {
  input: { x: 16, y: CP_Y.input, w: 150, h: 46, page: 'threats' },
  retrieval: { x: 16, y: CP_Y.retrieval, w: 150, h: 46, page: 'threats' },
  tool_call: { x: 16, y: CP_Y.tool_call, w: 150, h: 46, page: 'threats' },
  memory_write: { x: 16, y: CP_Y.memory_write, w: 150, h: 46, page: 'threats' },
  output: { x: 16, y: CP_Y.output, w: 150, h: 46, page: 'threats' },
  red: { x: 16, y: 386, w: 150, h: 58, page: 'redblue' },
  l0: { x: 238, y: 110, w: 150, h: 108, page: 'threats' },
  l1: { x: 402, y: 110, w: 150, h: 108, page: 'policies' },
  l2: { x: 566, y: 110, w: 150, h: 108, page: 'policies' },
  l3: { x: 730, y: 110, w: 150, h: 108, page: 'memory' },
  allow: { x: 944, y: 54, w: 124, h: 46, page: 'threats' },
  review: { x: 944, y: 141, w: 124, h: 46, page: 'threats' },
  block: { x: 944, y: 228, w: 124, h: 46, page: 'threats' },
  agents: { x: 1096, y: 54, w: 90, h: 46, page: 'connect' },
  band: { x: 1096, y: 228, w: 90, h: 46, page: 'connect' },
  incident: { x: 944, y: 386, w: 124, h: 58, page: 'policies' },
  proposer: { x: 694, y: 386, w: 184, h: 58, page: 'policies' },
  gate: { x: 466, y: 386, w: 184, h: 58, page: 'policies' },
  approval: { x: 238, y: 386, w: 184, h: 58, page: 'policies' },
  policy: { x: 402, y: 284, w: 300, h: 50, page: 'policies' },
  memory: { x: 730, y: 284, w: 150, h: 50, page: 'memory' },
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
    (['input', 'retrieval', 'tool_call', 'memory_write', 'output'] as NodeId[]).map((c) => [`cp:${c}`, [curveH(R(c), CY(c), L('l0'), CY('l0') - 10), 'l0', 'flow']])
  ),
  red: [`M${R('red')},${CY('red')} C${R('red') + 44},${CY('red')} ${L('l0') - 36},${B('l0') - 16} ${L('l0')},${B('l0') - 16}`, 'l0', 'flow'],
  l0l1: [`M${R('l0')},${CY('l0')} L${L('l1')},${CY('l1')}`, 'l1', 'flow'],
  l1l2: [`M${R('l1')},${CY('l1')} L${L('l2')},${CY('l2')}`, 'l2', 'flow'],
  l2l3: [`M${R('l2')},${CY('l2')} L${L('l3')},${CY('l3')}`, 'l3', 'flow'],
  'out:ALLOW': [curveH(R('l3'), CY('l3') - 12, L('allow'), CY('allow')), 'allow', 'flow'],
  'out:REVIEW': [curveH(R('l3'), CY('l3'), L('review'), CY('review')), 'review', 'flow'],
  'out:BLOCK': [curveH(R('l3'), CY('l3') + 12, L('block'), CY('block')), 'block', 'flow'],
  agents: [`M${R('allow')},${CY('allow')} L${L('agents')},${CY('agents')}`, 'agents', 'flow'],
  band: [`M${R('block')},${CY('block')} L${L('band')},${CY('band')}`, 'band', 'flow'],
  'block-inc': [`M${CX('block')},${B('block')} L${CX('incident')},${T('incident')}`, 'incident', 'loop'],
  'inc-mem': [`M${CX('incident') - 30},${T('incident')} C${CX('incident') - 30},${CY('memory')} ${R('memory') + 40},${CY('memory')} ${R('memory')},${CY('memory')}`, 'memory', 'loop'],
  'inc-prop': [`M${L('incident')},${CY('incident')} L${R('proposer')},${CY('proposer')}`, 'proposer', 'loop'],
  'prop-gate': [`M${L('proposer')},${CY('proposer')} L${R('gate')},${CY('gate')}`, 'gate', 'loop'],
  'gate-appr': [`M${L('gate')},${CY('gate')} L${R('approval')},${CY('approval')}`, 'approval', 'loop'],
  'appr-pol': [`M${CX('approval')},${T('approval')} C${CX('approval')},${CY('policy')} ${L('policy') - 40},${CY('policy')} ${L('policy')},${CY('policy')}`, 'policy', 'loop'],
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
  then?: () => void;
}

const LAYER_EDGE: Record<string, number> = { L0: 0, L1: 1, L2: 2, L3: 3 };
const SPEED = 0.42; // px per ms

interface NodeProps {
  id: NodeId;
  title: string;
  lines?: string[];
  metric?: string;
  foot?: string;
  accent?: 'red' | 'engine';
  reg: (id: NodeId, el: SVGGElement | null) => void;
  go: (p: Page) => void;
}

const Node: React.FC<NodeProps> = ({ id, title, lines = [], metric, foot, accent, reg, go }) => {
  const b = NODES[id];
  return (
    <g
      ref={(el) => reg(id, el)}
      className={`node ${accent ?? ''}`}
      transform={`translate(${b.x},${b.y})`}
      onClick={() => go(b.page)}
      role="link"
      tabIndex={0}
      onKeyDown={(e) => e.key === 'Enter' && go(b.page)}
      aria-label={`${title}${metric ? `, ${metric}` : ''}`}
    >
      <rect width={b.w} height={b.h} rx={8} />
      <text x={12} y={19} className="nt">
        {title}
      </text>
      {lines.map((l, i) => (
        <text key={i} x={12} y={36 + i * 15} className="ns">
          {l}
        </text>
      ))}
      {metric && (
        <text x={b.w - 10} y={19} className="nm" textAnchor="end">
          {metric}
        </text>
      )}
      {foot && (
        <text x={12} y={b.h - 12} className="nm">
          {foot}
        </text>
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
    g.dataset.timer = String(window.setTimeout(() => delete g.dataset.flash, 700));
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
          p.then?.();
          continue;
        }
        const pt = path.getPointAtLength(p.d);
        p.el.setAttribute('cx', String(pt.x));
        p.el.setAttribute('cy', String(pt.y));
        p.el.setAttribute('class', `pk ${p.tone}`);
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
      const el = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
      el.setAttribute('r', '5');
      el.setAttribute('class', `pk ${tone}`);
      layer.current.appendChild(el);
      packets.current.push({ edges, i: 0, d: 0, tone, turnAt: opts.turnAt ?? -1, finalTone: opts.finalTone ?? tone, el, then: opts.then });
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
  const s = stats;
  const cps = s?.checkpoints ?? {};
  const layerCaught = (l: string) => s?.caught_by_layer[l] ?? 0;
  const dec = (d: string) => s?.decisions[d] ?? 0;

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2>
          System map <small className="muted">live · last {s?.window_h ?? 24}h, traffic and pathogen drills · click any part</small>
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
      <div className="map-wrap mt-3">
        <svg ref={svg} className="map" viewBox="0 0 1200 470" role="img" aria-label="Firebreak architecture with live traffic">
          {/* zones */}
          <rect className="zone" x={224} y={92} width={670} height={256} rx={12} />
          <text className="zl" x={238} y={84}>
            FIREBREAK RUNTIME · INLINE, EVERY CHECKPOINT
          </text>
          <text className="zl" x={16} y={16}>
            AGENT TRAFFIC
          </text>
          <text className="zl" x={944} y={44}>
            DECISION
          </text>
          <text className="zl" x={238} y={376}>
            IMMUNE RESPONSE · EVERY ANTIBODY IS TRIALLED BEFORE IT SHIPS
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

          <Node reg={reg} go={go} id="input" title="User message" metric={String(cps.input ?? 0)} lines={['input']} />
          <Node reg={reg} go={go} id="retrieval" title="Docs · email · web" metric={String(cps.retrieval ?? 0)} lines={['retrieval']} />
          <Node reg={reg} go={go} id="tool_call" title="Tool call" metric={String(cps.tool_call ?? 0)} lines={['tool_call · fails closed']} />
          <Node reg={reg} go={go} id="memory_write" title="Memory write" metric={String(cps.memory_write ?? 0)} lines={['memory_write · fails closed']} />
          <Node reg={reg} go={go} id="output" title="Agent reply" metric={String(cps.output ?? 0)} lines={['output']} />
          <Node reg={reg} go={go} id="red" title="Pathogen lab" accent="red" metric={String(s?.sources.arena ?? 0)} lines={['Adaptive strains:', 'paraphrase · encode · wrap']} />

          <Node reg={reg} go={go} id="l0" title="L0 Canonicalize" accent="engine" foot={`${layerCaught('L0')} caught`} lines={['Decode b64 · hex · rot13', 'Fold homoglyphs, 0-width', 'Reveal hidden markup']} />
          <Node reg={reg} go={go} id="l1" title="L1 Content" accent="engine" foot={`${layerCaught('L1')} caught`}
            lines={[`${s?.core_rules ?? 7} core + ${s?.learning.active ?? 0} learned rules`, 'Orders hidden in data', 'Obfuscation signals']} />
          <Node reg={reg} go={go} id="l2" title="L2 Capabilities" accent="engine" foot={`${layerCaught('L2')} caught`}
            lines={['Flow labels · provenance', 'Tool privileges · plan lock', 'Rule of Two']} />
          <Node reg={reg} go={go} id="l3" title="L3 Context" accent="engine" foot={`${layerCaught('L3')} caught`}
            lines={['Multi-turn session risk', 'Recall proven lessons', `Groq judge ${s?.semantic_judge ? 'on' : 'off'} · canary`]} />

          <Node reg={reg} go={go} id="allow" title="Allowed" metric={String(dec('ALLOW') + dec('SANITIZE'))} lines={[`${dec('SANITIZE')} spotlighted`]} />
          <Node reg={reg} go={go} id="review" title="Held" metric={String(dec('REVIEW'))} lines={['human review']} />
          <Node reg={reg} go={go} id="block" title="Blocked" metric={String(dec('BLOCK'))} lines={['never reaches agent']} />
          <Node reg={reg} go={go} id="agents" title="Agents" lines={['3 protected']} />
          <Node reg={reg} go={go} id="band" title="Band" lines={[s?.alerts.channels.includes('band') ? `${s.alerts.sent} alerts` : 'alerts off']} />

          <Node reg={reg} go={go} id="incident" title="Infection" metric={String(s?.incidents.total ?? 0)} lines={[`${s?.incidents.missed ?? 0} got through`, 'redacted, hashed']} />
          <Node reg={reg} go={go} id="proposer" title="Antibody design" metric={String(s?.learning.drafted ?? 0)} lines={['Hindsight reflect → Groq', '→ phrase mining fallback']} />
          <Node reg={reg} go={go}
            id="gate"
            title="Trial"
            metric={`${s?.learning.gate_passed ?? 0}/${(s?.learning.gate_passed ?? 0) + (s?.learning.gate_rejected ?? 0)}`}
            lines={['stops it · catches variants', `0 FP on ${s?.regression_cases.benign ?? 0} · ${s?.regression_cases.attack ?? 0} replays`]}
          />
          <Node reg={reg} go={go} id="approval" title="Approval" metric={`${s?.learning.pending ?? 0} waiting`} lines={['Human, or autopilot in drills', 'one-click rollback']} />
          <Node reg={reg} go={go} id="policy" title={`Policy v${s?.policy_version ?? 0}`} metric={`${s?.learning.active ?? 0} rules · ${s?.tool_policies ?? 0} tools`} lines={['Content rules → L1 · tool privileges → L2 · versioned']} />
          <Node reg={reg} go={go}
            id="memory"
            title="Immune memory"
            metric={s?.memory.mode === 'hindsight' ? 'cloud' : 'local'}
            lines={[`blue ${s?.memory.validated_lessons ?? 0} lessons · red ${s?.memory.red_observations ?? 0}`]}
          />

          <g ref={layer} />
        </svg>
      </div>
      <div className="legend">
        <span className="k clean">Clean request</span>
        <span className="k caught">Caught</span>
        <span className="k held">Held for review</span>
        <span className="k through">Infection</span>
        <span className="k learn">Immune response</span>
      </div>
    </div>
  );
};
