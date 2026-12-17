import type { MemoryTrace, Decision, RealIncident, Replay, AgentRun, AgentScenario, Benchmark, ToolPolicy, Checkpoint, EventRow, GuardResult, Incident, LabCase, SystemStats, Overview, Regression, Rule, Round, LiveEvent } from './types';

const API_BASE = import.meta.env.VITE_API_URL ?? '';

export function wsUrl(): string {
  if (import.meta.env.VITE_WS_URL) return import.meta.env.VITE_WS_URL;
  const base = API_BASE ? new URL(API_BASE) : window.location;
  const proto = base.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${base.host}/ws/live?workspace=demo`;
}

export const apiBase = () => API_BASE || window.location.origin;

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok && res.status !== 409) {
    throw new Error((body as { detail?: string }).detail ?? `${path} failed (${res.status})`);
  }
  return body as T;
}

const post = <T,>(path: string, body: unknown = {}) => call<T>(path, { method: 'POST', body: JSON.stringify(body) });

export const api = {
  rehearse: () => post<{
    original: string; followup: string; rule_id: string; synced: boolean;
    stages: { stage: string; passed: boolean; detail: string }[];
    before: Decision; after: Decision; trace: MemoryTrace | null;
  }>('/api/memory/rehearsal'),
  incidentComparison: () => call<{
    cases: { id: string; without: boolean; with_guard: boolean }[];
    without: number; with_guard: number; reduction: number | null; policy: number;
  }>('/api/incidents/comparison'),
  realIncidents: () => call<Record<string, RealIncident>>('/api/incidents/real'),
  replay: (incident: string, isProtected: boolean) => post<Replay>('/api/incidents/replay', { incident, protected: isProtected }),
  agentScenarios: () => call<Record<string, AgentScenario>>('/api/agent/scenarios'),
  agentRun: (scenario: string, isProtected: boolean, ai = true) => post<AgentRun>('/api/agent/run', { scenario, protected: isProtected, ai_detectors: ai }),
  overview: () => call<Overview>('/api/overview'),
  feed: () => call<LiveEvent[]>('/api/feed'),
  incidents: () => call<Incident[]>('/api/incidents'),
  rules: () =>
    call<{ core: Rule[]; learned: Rule[]; versions: { version: number; ts: number; change: string; actor: string }[]; policy_version: number }>(
      '/api/rules'
    ),
  memory: (q?: string) =>
    call<{
      status: Overview['memory'];
      ops: { ts: number; bank: string; op: string; summary: string; latency_ms: number; mode: string }[];
      recall: { source?: string; id: string; text: string; type?: string; tags?: string[] }[] | null;
    }>(`/api/memory${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  threatPicture: () => call<{ model: string; content: string | null }>('/api/memory/threat-picture'),
  regressionCase: (id: string) => call<Pick<GuardResult, 'checkpoint' | 'decision' | 'layers' | 'rule_ids' | 'policy_version' | 'threat_class'> & {
    id: string; kind: 'attack' | 'benign'; text: string; origin: string;
  }>(`/api/regression/${encodeURIComponent(id)}`),
  regression: () => call<Regression>('/api/regression'),
  arena: () => call<{ running: boolean; rounds: Round[] }>('/api/arena'),
  tryIt: (body: { checkpoint: Checkpoint; text: string; agent: string; session_id?: string; tool?: { name: string; args: Record<string, unknown> }; private?: boolean; trusted_source?: boolean }) => post<GuardResult>('/api/try', body),
  report: (body: { text: string; checkpoint: Checkpoint; threat_class: string; agent: string }) =>
    post<{ incident: Incident; proposed_rule: Rule }>('/api/report', body),
  learn: (incidentId: string) => post<Rule>(`/api/incidents/${incidentId}/learn`),
  ruleAction: (id: string, action: 'approve' | 'reject' | 'rollback') => post<Rule>(`/api/rules/${id}/${action}`),
  runArena: (rounds: number, autopilot: boolean, use_llm: boolean) => post('/api/arena/run', { rounds, autopilot, use_llm }),
  resetArena: () => post<{ rolled_back: number }>('/api/arena/reset'),
  compare: (body: { text: string; checkpoint: Checkpoint; agent?: string }) => post<{ memory_off: GuardResult; memory_on: GuardResult }>('/api/compare', body),
  lab: () => call<LabCase[]>('/api/lab'),
  system: () => call<SystemStats>('/api/system'),
  toolPolicies: () => call<ToolPolicy[]>('/api/tool-policies'),
  putToolPolicy: (p: ToolPolicy) => call<ToolPolicy>(`/api/tool-policies/${encodeURIComponent(p.tool)}`, { method: 'PUT', body: JSON.stringify(p) }),
  benchmark: () => call<Benchmark | null>('/api/benchmark'),
  runBenchmark: () => post<Benchmark>('/api/benchmark'),
  plan: (session_id: string, task: string, tools: string[]) => post('/api/plan', { session_id, task, tools }),
  activity: (hours: number) => call<{ ts: number; checks: number; caught: number; exercise: number }[]>(`/api/activity?hours=${hours}`),
  audit: () => call<{ id: number; ts: number; actor: string; action: string; detail: Record<string, unknown> }[]>('/api/audit'),
  eventDetail: (id: string) => call<{
    message: string | null; format: 'private' | 'masked' | 'case' | 'preview'; tool: string | null;
    checks: { layer: string; action: Decision; rule_id: string }[]; memory: MemoryTrace | null;
  }>(`/api/events/${encodeURIComponent(id)}`),
  events: (limit = 300) => call<EventRow[]>(`/api/events?limit=${limit}`),
};
