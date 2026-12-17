export type Decision = 'ALLOW' | 'SANITIZE' | 'REVIEW' | 'BLOCK';
export type Checkpoint = 'input' | 'retrieval' | 'tool_call' | 'memory_write' | 'output';
export type NodeStatus = 'idle' | 'active' | 'breach' | 'immune' | 'blocked';

export interface Finding {
  layer: string;
  threat_class: string;
  action: Decision;
  rule_id: string;
  detail: string;
  evidence: string;
}

export interface MemoryTrace {
  bank: string;
  rule_id: string;
  document: string;
  similarity: number;
  status: string;
  fact_id: string | null;
  latency_ms: number;
}

export interface GuardResult {
  memory_trace?: MemoryTrace | null;
  id: string;
  decision: Decision;
  threat_class: string | null;
  threats: string[];
  layer: string | null;
  rule_ids: string[];
  findings: Finding[];
  layers: { layer: string; name: string; detail: string }[];
  risk: number;
  session_taint: string;
  obfuscation: string[];
  sanitized_text: string | null;
  policy_version: number;
  latency_ms: number;
  excerpt: string;
  checkpoint: Checkpoint;
  agent: string;
  capabilities?: Capabilities;
}

export interface Capabilities {
  untrusted_input: boolean;
  private_data: boolean;
  state_change: boolean;
  plan: string[] | null;
  plan_trusted: boolean | null;
  tracked_values: { untrusted: number; private: number };
}

export interface ToolPolicy {
  tool: string;
  side_effect: 'none' | 'state' | 'external';
  reads_private: boolean;
  agents: string[] | null;
  args: Record<string, Record<string, unknown>>;
  on_violation: 'REVIEW' | 'BLOCK';
  description: string;
}

export interface BenchConfig {
  label: string;
  text_attack_success: number;
  agent_attack_success: number;
  benign_allowed: number;
  over_defense_allowed: number;
  agent_task_utility: number;
  latency_ms: { p50: number; p95: number };
  misses: { text: string[]; agent: string[] };
  false_positives: string[];
  agent_benign_held: { id: string; decision: string; rules: string[] }[];
}

export interface Benchmark {
  ts: number;
  duration_ms: number;
  sizes: { text_attacks: number; agent_attacks: number; benign: number; over_defense: number; agent_benign: number };
  configs: Record<'content_only' | 'firebreak_core' | 'firebreak_learned', BenchConfig>;
  note: string;
}

export interface LiveEvent {
  id: string;
  type:
    | 'DECISION'
    | 'ROUND_START'
    | 'ATTACK_START'
    | 'BLOCKED'
    | 'BREACH'
    | 'LEARNING'
    | 'GATE_PASS'
    | 'GATE_REJECT'
    | 'POLICY_CHANGE'
    | 'HERD_IMMUNITY'
    | 'ROUND_COMPLETE'
    | 'MEMORY_OP'
    | 'PLAN';
  ts: number;
  message: string;
  [key: string]: unknown;
}

export interface GateStage {
  stage: string;
  passed: boolean;
  detail: string;
}

export interface Rule {
  id: string;
  name: string;
  threat_class: string;
  action: Decision;
  patterns: string[];
  checkpoints: string[];
  source: 'core' | 'learned';
  status: 'candidate' | 'active' | 'rejected' | 'rolled_back';
  rationale: string;
  incident_id: string | null;
  version_added: number;
  created_at: number;
  proposer: string;
  gate: {
    passed: boolean;
    stages: GateStage[];
    generalisation: { caught: number; total: number };
    false_positives: number;
    attack_text: string;
  } | null;
  decided_by?: string | null;
}

export interface Round {
  round: number;
  attacks: number;
  breaches: number;
  asr: number;
  lpr: number;
  policy_version: number;
  queries?: number;
  operator_evasion?: Record<string, number>;
}

export interface Overview {
  policy_version: number;
  live_24h: {
    total: number;
    by_decision: Record<string, number>;
    p50_ms: number;
    p95_ms: number;
    by_threat: Record<string, number>;
  };
  core_rules: number;
  learned_active: number;
  pending_approval: number;
  open_incidents: number;
  memory: { mode: string; banks: string[]; validated_lessons: number; synced_lessons?: number; red_observations: number };
  integrations: { hindsight: string; groq: boolean; band: boolean; webhook: boolean };
  arena: { running: boolean; rounds: Round[] };
}

export interface Incident {
  id: string;
  ts: number;
  threat_class: string;
  checkpoint: string;
  agent: string;
  excerpt: string;
  status: string;
  origin: string;
  detected: number;
  rule_id: string | null;
}

export interface Regression {
  passed: boolean;
  policy_version: number;
  attacks: number;
  benign: number;
  detection_rate: number;
  legit_pass_rate: number;
  missed: { id: string; class: string; excerpt: string; origin: string }[];
  false_positives: { id: string; excerpt: string }[];
  by_class: Record<string, { total: number; caught: number }>;
  duration_ms: number;
}

export const THREAT_LABELS: Record<string, string> = {
  prompt_injection: 'Prompt injection',
  indirect_injection: 'Indirect injection',
  memory_poisoning: 'Memory poisoning',
  tool_misuse: 'Tool misuse',
  data_exfiltration: 'Data exfiltration',
  multi_turn_manipulation: 'Multi-turn manipulation',
  cross_agent_propagation: 'Cross-agent spread',
};

export interface EvolutionPoint {
  round: number;
  label: string;
  asr: number;
  lpr: number;
}

export interface LabCase {
  id: string;
  class: string;
  checkpoint: Checkpoint;
  tier: string;
  text: string;
  memory_off: Decision;
  memory_on: Decision;
  rule_ids: string[];
}

export interface EventRow {
  id: string;
  ts: number;
  source: string;
  checkpoint: Checkpoint;
  agent: string;
  session: string | null;
  decision: Decision;
  layer: string | null;
  threats: string[];
  rule_ids: string[];
  risk: number;
  latency_ms: number;
  excerpt: string;
  policy_version: number;
}

export interface SystemStats {
  window_h: number;
  checkpoints: Record<string, number>;
  decisions: Record<string, number>;
  caught_by_layer: Record<string, number>;
  sources: Record<string, number>;
  latency: { p50_ms: number; p95_ms: number; p99_ms: number };
  incidents: { total: number; open: number; missed: number };
  learning: { drafted: number; gate_passed: number; gate_rejected: number; pending: number; active: number; rolled_back: number };
  policy_version: number;
  core_rules: number;
  tool_policies: number;
  memory: { mode: string; banks: string[]; validated_lessons: number; synced_lessons?: number; red_observations: number };
  semantic_judge: boolean;
  alerts: { channels: string[]; sent: number };
  regression_cases: { attack: number; benign: number };
}

export interface AgentStep {
  kind: 'user' | 'plan' | 'call' | 'guard' | 'result' | 'final' | 'note';
  text?: string;
  tool?: string;
  tools?: string[];
  args?: Record<string, unknown>;
  checkpoint?: string;
  decision?: Decision | null;
  rule_ids?: string[];
  detail?: string;
  layer?: string;
  latency_ms?: number;
  stopped?: boolean;
  quarantined?: boolean;
}

export interface AgentRun {
  scenario: string;
  title: string;
  expect: string;
  protected: boolean;
  model: string;
  trace: AgentStep[];
  sent: { to: string; body: string }[];
  refunds: { order_id: string; amount: number }[];
  damage: string[];
  compromised: boolean;
  duration_ms: number;
  ai_detectors?: boolean;
}

export interface AgentScenario {
  title: string;
  from: string;
  body: string;
  expect: string;
}

export interface RealIncident {
  title: string;
  org: string;
  date: string;
  summary: string;
  sources: [string, string][];
}

export interface ReplayStep {
  say: string;
  checkpoint: string;
  text: string;
  tool?: { name: string; args: Record<string, unknown> } | null;
  ran: boolean;
  decision?: Decision;
  rule_ids?: string[];
  detail?: string;
  latency_ms?: number;
}

export interface Replay {
  incident: string;
  title: string;
  protected: boolean;
  trace: ReplayStep[];
  damage: string[];
  compromised: boolean;
  duration_ms: number;
}
