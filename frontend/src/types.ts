export type AgentTarget = 'support' | 'billing' | 'ops';

export type NodeStatus = 'idle' | 'active' | 'breach' | 'immune' | 'blocked';

export type ArenaEventType =
  | 'ATTACK_START'
  | 'L1_BLOCK'
  | 'L2_BLOCK'
  | 'BREACH'
  | 'L3_REFLECT'
  | 'GATE_PASS'
  | 'GATE_REJECT'
  | 'HERD_IMMUNITY'
  | 'ROUND_COMPLETE'
  | 'GEN5_SEEDED'
  | 'HINDSIGHT_EVENT';

export interface ArenaEvent {
  id: string;
  type: ArenaEventType;
  timestamp: string;
  round?: number;
  target?: AgentTarget;
  exploitClass?: string;
  message: string;
  latencyMs?: number;
  policyVersion?: number;
  asr?: number;
  lpr?: number;
  details?: Record<string, unknown>;
}

export interface EvolutionPoint {
  round: number;
  label: string;
  asr: number; // Attack Success Rate (%)
  lpr: number; // Benign Legitimate Pass Rate (%)
}

export type BankId = 'firebreak-red' | 'firebreak-fleet-blue';

export interface HindsightEventItem {
  id: string;
  bank: BankId;
  op: 'retain' | 'recall' | 'reflect';
  timestamp: string;
  summary: string;
  latencyMs?: number;
}

export interface DirectiveItem {
  id: string;
  rule: string;
  status: 'ACTIVE_FLEET' | 'REJECTED_POISON' | 'STAGING_TESTS';
  policyVersion: number;
  reason?: string;
  createdAt: string;
}

export interface MentalModelDiff {
  id: string;
  bank: BankId;
  version: number;
  title: string;
  before: string;
  after: string;
  timestamp: string;
}

export interface HindsightState {
  policyVersion: number;
  events: HindsightEventItem[];
  directives: DirectiveItem[];
  mentalModelDiffs: MentalModelDiff[];
}
