import { useState, useCallback } from 'react';

type PolicyRuleStatus = 'active' | 'superseded' | 'quarantined' | 'revoked';

type PolicyRule = {
  rule_id: string;
  status: PolicyRuleStatus;
  effect?: string;
  tool?: string;
  derived_from?: string | null;
  distinct_incident_claims?: number;
  incident_claims?: number;
  signature_prefix?: string;
  policy_epoch?: number;
  created_at?: number;
};

type PolicyRulesResponse = {
  policy_epoch?: number;
  rules?: PolicyRule[];
};

type RiskMode = 'power_law' | 'pohlhausen_bl_cbf';

type RiskState = {
  run_id: string;
  wealth?: number;
  e_process_wealth?: number;
  fatigue?: number;
  attenuation?: number;
  hard_caps?: Record<string, number>;
  effective_caps?: Record<string, number>;
  tau0?: number;
  gamma?: number;
  mode?: RiskMode;
  re_low?: number;
  re_high?: number;
  in_boundary?: number | boolean;
  step_count?: number;
  max_bits?: number | null;
  bits_used?: number;
};

type OverviewTool = {
  name: string;
  effect?: string;
  version?: string;
  schema_hash?: string;
  compartments?: string[];
  effect_units?: Record<string, number>;
  effect_fields?: Record<string, string>;
};

type AuditVerifyResponse = {
  workspace?: string;
  ok: boolean;
  entries: number;
  head_hash?: string;
  broken_seq?: number | null;
};

type SpectralRiskResponse = {
  run_id?: string;
  root_run_id?: string;
  base_r0: number;
  attenuation: number;
  eff_r0: number;
  subcritical: boolean;
  critical_attenuation: number;
};

const PRESET_COMPARTMENT_MATRIX: number[][] = [
  [0.65, 0.35, 0.25, 0.15],
  [0.35, 0.65, 0.30, 0.20],
  [0.25, 0.30, 0.60, 0.30],
  [0.15, 0.20, 0.30, 0.60],
];

type OverviewGrant = {
  grant_id: string;
  tool?: string;
  run_id?: string;
  generation?: number;
  compartments?: string[];
  schema_hash?: string;
  effect_units?: Record<string, number>;
  effect_fields?: Record<string, string>;
  requires_compound_review?: boolean;
  proofread_stages?: number;
  proofread_progress?: number;
};

type RuntimeTelemetry = {
  tokens_saved?: number;
  ingress_blocks?: number;
  taint_blocks?: number;
  output_redactions?: number;
  output_blocks?: number;
  gray_band_rate?: number;
  total_checks?: number;
  gray_band_hits?: number;
};

type RuntimeProposal = {
  proposal_id: string;
  profile_id?: string;
  kind?: string;
  summary?: string;
  status?: string;
  payload?: Record<string, unknown>;
};

type QuarantinedMemory = {
  memory_id: string;
  session_id?: string;
  run_id?: string;
  source_channel?: string;
  policy_epoch?: number;
  provenance_hash?: string;
  content?: string;
  status?: string;
};

type RedTeamReport = {
  promoted?: boolean;
  old_version?: string;
  new_version?: string;
  before_recall?: number;
  after_recall?: number;
  before_benign_fpr?: number;
  after_benign_fpr?: number;
  bypasses_discovered?: number;
  reason?: string;
};

type MerkleRootResponse = {
  workspace?: string;
  count: number;
  root: string;
};

type MerkleProofResponse = {
  workspace?: string;
  seq: number;
  index?: number;
  count?: number;
  entry_hash?: string;
  root?: string;
  steps?: Array<{ direction?: string; hash?: string } | string>;
};

type OverviewResponse = {
  workspace?: string;
  actions?: {
    policy_epoch?: number;
    tools?: OverviewTool[];
    grants?: OverviewGrant[];
  };
};

function shortHash(value?: string): string {
  if (!value) return 'unpinned';
  return value.length > 14 ? value.slice(0, 14) + '…' : value;
}

function formatNum(value: number | undefined, digits = 3): string {
  if (typeof value !== 'number' || Number.isNaN(value)) return '—';
  return value.toFixed(digits);
}

export default function OperatorConsole() {
  const [operatorKey, setOperatorKey] = useState('');
  const [runId, setRunId] = useState('');
  const [policyEpoch, setPolicyEpoch] = useState<number | null>(null);
  const [rules, setRules] = useState<PolicyRule[]>([]);
  const [tools, setTools] = useState<OverviewTool[]>([]);
  const [grants, setGrants] = useState<OverviewGrant[]>([]);
  const [riskState, setRiskState] = useState<RiskState | null>(null);
  const [fatigueDraft, setFatigueDraft] = useState(0);
  const [modeDraft, setModeDraft] = useState<RiskMode>('power_law');
  const [maxBitsDraft, setMaxBitsDraft] = useState('8');
  const [auditState, setAuditState] = useState<AuditVerifyResponse | null>(null);
  const [spectralState, setSpectralState] = useState<SpectralRiskResponse | null>(null);
  const [runtimeEnabled, setRuntimeEnabled] = useState<boolean | null>(null);
  const [telemetry, setTelemetry] = useState<RuntimeTelemetry | null>(null);
  const [proposals, setProposals] = useState<RuntimeProposal[]>([]);
  const [memories, setMemories] = useState<QuarantinedMemory[]>([]);
  const [profileIdDraft, setProfileIdDraft] = useState('default');
  const [redTeamReport, setRedTeamReport] = useState<RedTeamReport | null>(null);
  const [merkleRoot, setMerkleRoot] = useState<MerkleRootResponse | null>(null);
  const [proofSeqDraft, setProofSeqDraft] = useState('1');
  const [merkleProof, setMerkleProof] = useState<MerkleProofResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('Connect with an operator key to load live A24–A27 state.');
  const [error, setError] = useState('');

  const headers = useCallback((): Record<string, string> => {
    const h: Record<string, string> = { 'Content-Type': 'application/json' };
    if (operatorKey.trim()) h.Authorization = 'Bearer ' + operatorKey.trim();
    return h;
  }, [operatorKey]);

  const loadWorkspace = useCallback(async () => {
    setBusy(true);
    setError('');
    try {
      const [ovRes, rulesRes] = await Promise.all([
        fetch('/v1/overview', { headers: headers() }),
        fetch('/v1/policy/rules', { headers: headers() }),
      ]);
      if (ovRes.ok) {
        const ov: OverviewResponse = await ovRes.json();
        setTools(ov.actions?.tools ?? []);
        setGrants(ov.actions?.grants ?? []);
        if (typeof ov.actions?.policy_epoch === 'number') {
          setPolicyEpoch(ov.actions.policy_epoch);
        }
      } else {
        setTools([]);
        setGrants([]);
      }
      if (rulesRes.ok) {
        const data: PolicyRulesResponse | PolicyRule[] = await rulesRes.json();
        if (Array.isArray(data)) {
          setRules(data);
        } else {
          setRules(data.rules ?? []);
          if (typeof data.policy_epoch === 'number') setPolicyEpoch(data.policy_epoch);
        }
      } else {
        setRules([]);
      }
      if (!ovRes.ok && !rulesRes.ok) {
        setError('Gateway returned HTTP ' + ovRes.status + ' / ' + rulesRes.status + '. Verify operator key and gateway mode.');
      } else {
        setNotice('Synced workspace overview and A25 signed policy rules.');
      }
    } catch {
      setError('Unable to reach gateway routes. Showing empty fallback state.');
    } finally {
      setBusy(false);
    }
  }, [headers]);

  const bumpEpoch = useCallback(async () => {
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/policy/epoch/bump', { method: 'POST', headers: headers() });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data: { policy_epoch?: number } = await res.json();
      if (typeof data.policy_epoch === 'number') setPolicyEpoch(data.policy_epoch);
      setNotice('Policy epoch bumped.');
      await loadWorkspace();
    } catch (err) {
      setError('Failed to bump policy epoch: ' + (err instanceof Error ? err.message : 'unknown error'));
      setBusy(false);
    }
  }, [headers, loadWorkspace]);

  const ruleAction = useCallback(async (ruleId: string, action: 'quarantine' | 'revoke') => {
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/policy/rules/' + encodeURIComponent(ruleId) + '/' + action, {
        method: 'POST',
        headers: headers(),
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      setNotice('Rule ' + ruleId + ' marked ' + action + 'd.');
      await loadWorkspace();
    } catch (err) {
      setError('Rule ' + action + ' failed: ' + (err instanceof Error ? err.message : 'unknown error'));
      setBusy(false);
    }
  }, [headers, loadWorkspace]);

  const loadRiskState = useCallback(async () => {
    const trimmed = runId.trim();
    if (!trimmed) {
      setError('Enter a run ID to inspect CARL risk state.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/runs/' + encodeURIComponent(trimmed) + '/risk-state', {
        headers: headers(),
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data: RiskState = await res.json();
      setRiskState(data);
      if (typeof data.fatigue === 'number') setFatigueDraft(data.fatigue);
      if (data.mode === 'power_law' || data.mode === 'pohlhausen_bl_cbf') setModeDraft(data.mode);
      if (typeof data.max_bits === 'number') setMaxBitsDraft(String(data.max_bits));
      setNotice('Loaded A27/A28 CARL risk state for run ' + trimmed + '.');
    } catch (err) {
      setRiskState(null);
      setError('Risk state unavailable for ' + trimmed + ': ' + (err instanceof Error ? err.message : 'unknown error'));
    } finally {
      setBusy(false);
    }
  }, [headers, runId]);

  const updateFatigue = useCallback(async () => {
    const trimmed = runId.trim();
    if (!trimmed) {
      setError('Enter a run ID before updating fatigue.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/runs/' + encodeURIComponent(trimmed) + '/fatigue', {
        method: 'POST',
        headers: headers(),
        body: JSON.stringify({ fatigue: fatigueDraft }),
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data: RiskState = await res.json();
      setRiskState(data);
      setNotice('Updated reviewer fatigue F_t to ' + fatigueDraft.toFixed(2) + '.');
    } catch (err) {
      setError('Fatigue update failed: ' + (err instanceof Error ? err.message : 'unknown error'));
    } finally {
      setBusy(false);
    }
  }, [fatigueDraft, headers, runId]);

  const switchMode = useCallback(async () => {
    const trimmed = runId.trim();
    if (!trimmed) {
      setError('Enter a run ID before switching risk mode.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/runs/' + encodeURIComponent(trimmed) + '/risk-policy', {
        method: 'POST',
        headers: headers(),
        body: JSON.stringify({
          tau0: riskState?.tau0 ?? 1.0,
          gamma: riskState?.gamma ?? 1.0,
          mode: modeDraft,
          re_low: riskState?.re_low ?? 4.0,
          re_high: riskState?.re_high ?? 12.0,
        }),
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data: RiskState = await res.json();
      setRiskState(data);
      setNotice('Switched risk mode to ' + modeDraft + ' for run ' + trimmed + '.');
    } catch (err) {
      setError('Mode switch failed: ' + (err instanceof Error ? err.message : 'unknown error'));
    } finally {
      setBusy(false);
    }
  }, [headers, modeDraft, riskState, runId]);

  const updateBitBudget = useCallback(async () => {
    const trimmed = runId.trim();
    if (!trimmed) {
      setError('Enter a run ID before setting bit budget.');
      return;
    }
    const parsed = Number(maxBitsDraft);
    if (Number.isNaN(parsed) || parsed < 0) {
      setError('Bit budget max_bits must be a non-negative number.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/runs/' + encodeURIComponent(trimmed) + '/bit-budget', {
        method: 'POST',
        headers: headers(),
        body: JSON.stringify({ max_bits: parsed }),
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data: RiskState = await res.json();
      setRiskState(data);
      setNotice('Updated Shannon bit budget to ' + parsed.toFixed(1) + ' bits.');
    } catch (err) {
      setError('Bit budget update failed: ' + (err instanceof Error ? err.message : 'unknown error'));
    } finally {
      setBusy(false);
    }
  }, [headers, maxBitsDraft, runId]);

  const verifyAuditChain = useCallback(async () => {
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/audit/verify', { headers: headers() });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data: AuditVerifyResponse = await res.json();
      setAuditState(data);
      setNotice(data.ok ? 'Audit chain verified (' + data.entries + ' entries).' : 'Audit chain tampered at seq ' + (data.broken_seq ?? 'unknown') + '.');
    } catch (err) {
      setAuditState(null);
      setError('Audit chain verification failed: ' + (err instanceof Error ? err.message : 'unknown error'));
    } finally {
      setBusy(false);
    }
  }, [headers]);

  const confirmProofreadStage = useCallback(async (grantId: string) => {
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/action-grants/' + encodeURIComponent(grantId) + '/proofread-step', {
        method: 'POST',
        headers: headers(),
        body: JSON.stringify({ reviewer: 'operator' }),
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data: { proofread_progress: number; proofread_stages: number; ready: boolean } = await res.json();
      setGrants(current => current.map(g => g.grant_id === grantId ? { ...g, proofread_progress: data.proofread_progress, proofread_stages: data.proofread_stages } : g));
      setNotice('Proofreading stage ' + data.proofread_progress + '/' + data.proofread_stages + ' confirmed for ' + grantId + '.');
    } catch (err) {
      setError('Proofreading confirmation failed: ' + (err instanceof Error ? err.message : 'unknown error'));
    } finally {
      setBusy(false);
    }
  }, [headers]);

  const checkSpectralRisk = useCallback(async () => {
    const trimmed = runId.trim();
    if (!trimmed) {
      setError('Enter a run ID before checking spectral risk.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/runs/' + encodeURIComponent(trimmed) + '/spectral-risk', {
        method: 'POST',
        headers: headers(),
        body: JSON.stringify({ matrix: PRESET_COMPARTMENT_MATRIX }),
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data: SpectralRiskResponse = await res.json();
      setSpectralState(data);
      setNotice('Computed spectral R0_eff=' + data.eff_r0.toFixed(3) + ' for run ' + trimmed + '.');
    } catch (err) {
      setSpectralState(null);
      setError('Spectral risk check failed: ' + (err instanceof Error ? err.message : 'unknown error'));
    } finally {
      setBusy(false);
    }
  }, [headers, runId]);

  const loadRuntimeState = useCallback(async () => {
    setBusy(true);
    setError('');
    try {
      const [telRes, propRes, memRes] = await Promise.all([
        fetch('/v1/runtime/telemetry', { headers: headers() }),
        fetch('/v1/runtime/proposals', { headers: headers() }),
        fetch('/v1/runtime/memory/quarantine', { headers: headers() }),
      ]);
      if (telRes.status === 404 && propRes.status === 404 && memRes.status === 404) {
        setRuntimeEnabled(false);
        setTelemetry(null);
        setProposals([]);
        setMemories([]);
        setNotice('Runtime protection routes are disabled on this gateway (FB_RUNTIME_OS is off).');
        return;
      }
      setRuntimeEnabled(true);
      if (telRes.ok) {
        setTelemetry(await telRes.json());
      } else {
        setTelemetry(null);
      }
      if (propRes.ok) {
        const data: RuntimeProposal[] | { proposals?: RuntimeProposal[] } = await propRes.json();
        setProposals(Array.isArray(data) ? data : (data.proposals ?? []));
      } else {
        setProposals([]);
      }
      if (memRes.ok) {
        const data: QuarantinedMemory[] | { memories?: QuarantinedMemory[] } = await memRes.json();
        setMemories(Array.isArray(data) ? data : (data.memories ?? []));
      } else {
        setMemories([]);
      }
      setNotice('Refreshed runtime protection telemetry, proposals, and memory quarantine.');
    } catch {
      setRuntimeEnabled(false);
      setNotice('Runtime protection routes are unavailable. Showing empty fallback state.');
    } finally {
      setBusy(false);
    }
  }, [headers]);

  const approveProposal = useCallback(async (proposalId: string) => {
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/runtime/proposals/' + encodeURIComponent(proposalId) + '/approve', {
        method: 'POST',
        headers: headers(),
        body: JSON.stringify({ approver: 'operator' }),
      });
      if (res.status === 404) {
        setRuntimeEnabled(false);
        setNotice('Runtime protection routes are disabled on this gateway.');
        return;
      }
      if (!res.ok) throw new Error('HTTP ' + res.status);
      setProposals(current => current.map(p => p.proposal_id === proposalId ? { ...p, status: 'approved' } : p));
      setNotice('Approved discovery proposal ' + proposalId + '.');
    } catch (err) {
      setError('Proposal approval failed: ' + (err instanceof Error ? err.message : 'unknown error'));
    } finally {
      setBusy(false);
    }
  }, [headers]);

  const promoteMemory = useCallback(async (memoryId: string) => {
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/runtime/memory/' + encodeURIComponent(memoryId) + '/promote', {
        method: 'POST',
        headers: headers(),
        body: JSON.stringify({ approver: 'operator' }),
      });
      if (res.status === 404) {
        setRuntimeEnabled(false);
        setNotice('Runtime protection routes are disabled on this gateway.');
        return;
      }
      if (!res.ok) throw new Error('HTTP ' + res.status);
      setMemories(current => current.map(m => m.memory_id === memoryId ? { ...m, status: 'promoted' } : m));
      setNotice('Promoted quarantined memory ' + memoryId + '.');
    } catch (err) {
      setError('Memory promotion failed: ' + (err instanceof Error ? err.message : 'unknown error'));
    } finally {
      setBusy(false);
    }
  }, [headers]);

  const runRedTeamTraining = useCallback(async () => {
    const profile = profileIdDraft.trim() || 'default';
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/runtime/redteam/train', {
        method: 'POST',
        headers: headers(),
        body: JSON.stringify({ profile_id: profile }),
      });
      if (res.status === 404) {
        setRuntimeEnabled(false);
        setNotice('Runtime protection routes are disabled on this gateway.');
        return;
      }
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data: RedTeamReport = await res.json();
      setRedTeamReport(data);
      setNotice(
        data.promoted
          ? 'Red-team test promoted ' + (data.new_version ?? 'new model') + ' for ' + profile + '.'
          : 'Red-team test kept current model for ' + profile + '.'
      );
    } catch (err) {
      setRedTeamReport(null);
      setError('Red-team run failed: ' + (err instanceof Error ? err.message : 'unknown error'));
    } finally {
      setBusy(false);
    }
  }, [headers, profileIdDraft]);

  const loadMerkleRoot = useCallback(async () => {
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/audit/merkle-root', { headers: headers() });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data: MerkleRootResponse = await res.json();
      setMerkleRoot(data);
      setNotice('Loaded audit Merkle root (' + data.count + ' entries).');
    } catch (err) {
      setMerkleRoot(null);
      setError('Merkle root unavailable: ' + (err instanceof Error ? err.message : 'unknown error'));
    } finally {
      setBusy(false);
    }
  }, [headers]);

  const loadMerkleProof = useCallback(async () => {
    const seq = Number(proofSeqDraft);
    if (!Number.isInteger(seq) || seq < 1) {
      setError('Enter a positive whole number for the audit entry sequence.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/v1/audit/proof/' + seq, { headers: headers() });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data: MerkleProofResponse = await res.json();
      setMerkleProof(data);
      setNotice('Loaded Merkle inclusion proof for entry #' + seq + '.');
    } catch (err) {
      setMerkleProof(null);
      setError('Merkle proof unavailable for #' + seq + ': ' + (err instanceof Error ? err.message : 'unknown error'));
    } finally {
      setBusy(false);
    }
  }, [headers, proofSeqDraft]);

  const wealth = riskState?.e_process_wealth ?? riskState?.wealth;
  const hardCaps = riskState?.hard_caps ?? {};
  const effectiveCaps = riskState?.effective_caps ?? {};
  const capKeys = Array.from(new Set([...Object.keys(hardCaps), ...Object.keys(effectiveCaps)]));
  const inBoundary = Boolean(riskState?.in_boundary);
  const bitsUsed = typeof riskState?.bits_used === 'number' ? riskState.bits_used : 0;
  const maxBits = typeof riskState?.max_bits === 'number' ? riskState.max_bits : null;
  const bitPct = maxBits !== null && maxBits > 0 ? Math.max(0, Math.min(100, (bitsUsed / maxBits) * 100)) : 0;

  return (
    <section id="operator-console" className="console-section">
      <div className="wrap">
        <div className="section-heading">
          <div className="eyebrow"><span className="eyeline" /> OPERATOR CONSOLE / A24–A27</div>
          <h2>Live enforcement &amp; risk control.</h2>
          <p>Inspect compound effect vectors, manage signed policy epochs, verify SEAL compartment and schema pins, and tune CARL risk-state attenuation.</p>
        </div>

        <div className="console-toolbar">
          <label>
            Operator Bearer Key
            <input
              type="password"
              value={operatorKey}
              onChange={e => setOperatorKey(e.target.value)}
              placeholder="fb_op_..."
              autoComplete="off"
            />
          </label>
          <button type="button" className="primary-button" disabled={busy} onClick={loadWorkspace}>
            {busy ? 'Syncing…' : 'Sync Workspace'}
          </button>
          <span className="console-epoch" aria-live="polite">
            POLICY EPOCH <strong>{policyEpoch ?? '—'}</strong>
          </span>
          <button type="button" className="secondary-button" disabled={busy} onClick={bumpEpoch}>
            Bump Policy Epoch
          </button>
          <button type="button" className="secondary-button" disabled={busy} onClick={verifyAuditChain}>
            Verify Audit Chain
          </button>
          {auditState && (
            <span
              className={'status-badge ' + (auditState.ok ? 'status-active' : 'status-revoked')}
              role="status"
              title={auditState.head_hash ?? ''}
            >
              {auditState.ok
                ? 'audit ok · ' + auditState.entries + ' · ' + shortHash(auditState.head_hash)
                : 'audit broken @ seq ' + (auditState.broken_seq ?? '?')}
            </span>
          )}
        </div>

        {error && <p className="builder-error" role="alert">{error}</p>}
        <p className="builder-help" role="status">{notice}</p>

        <div className="console-grid">
          {/* A25 Policy Epochs & Signed Provenance */}
          <article className="console-card console-wide">
            <header className="console-card-head">
              <h3>A25 · Signed Policy Rules &amp; Lineage</h3>
              <span className="console-chip">epoch {policyEpoch ?? '—'}</span>
            </header>
            {rules.length === 0 ? (
              <p className="console-empty">No signed policy rules returned yet. Sync workspace or register rules via <code>/v1/policy/rules</code>.</p>
            ) : (
              <div className="console-table-wrap">
                <table className="console-table">
                  <thead>
                    <tr>
                      <th>Rule ID</th>
                      <th>Status</th>
                      <th>Lineage (derived_from)</th>
                      <th>Incident Claims</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rules.map(rule => {
                      const claims = rule.distinct_incident_claims ?? rule.incident_claims ?? 0;
                      return (
                        <tr key={rule.rule_id}>
                          <td><code>{rule.rule_id}</code></td>
                          <td><span className={'status-badge status-' + rule.status}>{rule.status}</span></td>
                          <td>{rule.derived_from ? <code>{rule.derived_from}</code> : <span className="console-muted">root</span>}</td>
                          <td>{claims}</td>
                          <td className="console-actions">
                            <button
                              type="button"
                              className="secondary-button"
                              disabled={busy || rule.status === 'quarantined' || rule.status === 'revoked'}
                              onClick={() => ruleAction(rule.rule_id, 'quarantine')}
                            >
                              Quarantine
                            </button>
                            <button
                              type="button"
                              className="secondary-button danger-button"
                              disabled={busy || rule.status === 'revoked'}
                              onClick={() => ruleAction(rule.rule_id, 'revoke')}
                            >
                              Revoke
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </article>

          {/* A24 Compound Effects & A26 SEAL */}
          <article className="console-card">
            <header className="console-card-head">
              <h3>A24 · Compound Effects &amp; A26 · SEAL Pins</h3>
              <span className="console-chip">{tools.length} tools / {grants.length} grants</span>
            </header>
            {tools.length === 0 && grants.length === 0 ? (
              <p className="console-empty">No tools or grants loaded. Sync workspace to view <code>effect_units</code>, <code>effect_fields</code>, compartments, and pinned schema hashes.</p>
            ) : (
              <div className="console-list">
                {tools.map(tool => {
                  const units = tool.effect_units ? Object.entries(tool.effect_units) : [];
                  const fields = tool.effect_fields ? Object.entries(tool.effect_fields) : [];
                  return (
                    <div key={tool.name} className="console-item">
                      <div className="console-item-head">
                        <code>{tool.name}</code>
                        <span className="console-pin" title={tool.schema_hash ?? 'Unpinned'}>
                          sha256: {shortHash(tool.schema_hash)}
                        </span>
                      </div>
                      <div className="console-tags">
                        {(tool.compartments ?? []).length > 0
                          ? (tool.compartments ?? []).map(c => <span key={c} className="console-chip">{c}</span>)
                          : <span className="console-muted">no compartments</span>}
                      </div>
                      {(units.length > 0 || fields.length > 0) && (
                        <div className="console-meta">
                          {units.length > 0 && (
                            <span>effect_units: {units.map(([k, v]) => k + '=' + v).join(', ')}</span>
                          )}
                          {fields.length > 0 && (
                            <span>effect_fields: {fields.map(([k, v]) => k + '→' + v).join(', ')}</span>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
                {grants.map(grant => {
                  const units = grant.effect_units ? Object.entries(grant.effect_units) : [];
                  const isGen0Compound = (grant.generation ?? 0) === 0 && (grant.requires_compound_review || units.length > 1);
                  const stages = grant.proofread_stages ?? 0;
                  const progress = grant.proofread_progress ?? 0;
                  return (
                    <div key={grant.grant_id} className="console-item">
                      <div className="console-item-head">
                        <code>{grant.grant_id}</code>
                        {isGen0Compound && <span className="status-badge status-quarantined">gen-0 compound review</span>}
                        {stages > 0 && (
                          <span className={'status-badge ' + (progress >= stages ? 'status-active' : 'status-quarantined')}>
                            stage {progress} / {stages}
                          </span>
                        )}
                        <span className="console-pin" title={grant.schema_hash ?? 'Unpinned'}>
                          sha256: {shortHash(grant.schema_hash)}
                        </span>
                      </div>
                      {units.length > 0 && (
                        <div className="console-meta">
                          <span>effect_units: {units.map(([k, v]) => k + '=' + v).join(', ')}</span>
                        </div>
                      )}
                      {stages > 0 && progress < stages && (
                        <div className="console-actions" style={{ marginTop: 8 }}>
                          <button
                            type="button"
                            className="secondary-button"
                            disabled={busy}
                            onClick={() => confirmProofreadStage(grant.grant_id)}
                          >
                            Confirm Stage
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </article>

          {/* A27/A28 CARL & BL-CBF Risk-State Panel */}
          <article className="console-card">
            <header className="console-card-head">
              <h3>A27/A28 · CARL &amp; BL-CBF Risk State</h3>
              <div className="console-tags">
                <span className="console-chip">{riskState?.mode ?? 'power_law'}</span>
                {inBoundary && <span className="status-badge status-quarantined">in_boundary</span>}
              </div>
            </header>
            <div className="console-run-row">
              <label>
                Run ID
                <input
                  value={runId}
                  onChange={e => setRunId(e.target.value)}
                  placeholder="run-123"
                />
              </label>
              <button type="button" className="secondary-button" disabled={busy} onClick={loadRiskState}>
                Load Risk State
              </button>
            </div>

            <div className="console-metrics">
              <div>
                <span>E-process wealth M_t</span>
                <strong>{formatNum(wealth)}</strong>
              </div>
              <div>
                <span>Reviewer fatigue F_t</span>
                <strong>{formatNum(riskState?.fatigue, 2)}</strong>
              </div>
              <div>
                <span>Attenuation A(M_t, F_t)</span>
                <strong>{formatNum(riskState?.attenuation)}</strong>
              </div>
            </div>

            <div className="console-fatigue">
              <label>
                Operator fatigue slider <strong>{fatigueDraft.toFixed(2)}</strong>
                <input
                  type="range"
                  min="0"
                  max="1"
                  step="0.05"
                  value={fatigueDraft}
                  onChange={e => setFatigueDraft(Number(e.target.value))}
                />
              </label>
              <button type="button" className="primary-button" disabled={busy || !runId.trim()} onClick={updateFatigue}>
                Update Fatigue
              </button>
            </div>

            <div className="console-run-row">
              <label>
                Risk Mode
                <select value={modeDraft} onChange={e => setModeDraft(e.target.value as RiskMode)}>
                  <option value="power_law">power_law</option>
                  <option value="pohlhausen_bl_cbf">pohlhausen_bl_cbf</option>
                </select>
              </label>
              <button type="button" className="secondary-button" disabled={busy || !runId.trim()} onClick={switchMode}>
                Switch Mode
              </button>
            </div>

            <div className="console-run-row">
              <label>
                Shannon Bit Budget (max_bits)
                <input
                  type="number"
                  min="0"
                  step="1"
                  value={maxBitsDraft}
                  onChange={e => setMaxBitsDraft(e.target.value)}
                />
              </label>
              <button type="button" className="secondary-button" disabled={busy || !runId.trim()} onClick={updateBitBudget}>
                Set Bit Budget
              </button>
            </div>

            {maxBits !== null && (
              <div className="console-caps" style={{ marginBottom: 14 }}>
                <div className="cap-row">
                  <div className="cap-label">
                    <code>covert_channel_bits</code>
                    <span>{bitsUsed.toFixed(1)} / {maxBits.toFixed(1)} bits</span>
                  </div>
                  <div className="cap-track" role="progressbar" aria-valuenow={bitsUsed} aria-valuemin={0} aria-valuemax={maxBits}>
                    <div className="cap-fill" style={{ width: bitPct + '%' }} />
                  </div>
                </div>
              </div>
            )}

            {capKeys.length === 0 ? (
              <p className="console-empty">No cap telemetry loaded yet. Load a run ID to compare <code>hard_caps</code> vs <code>effective_caps</code>.</p>
            ) : (
              <div className="console-caps">
                {capKeys.map(key => {
                  const hard = hardCaps[key] ?? 0;
                  const eff = effectiveCaps[key] ?? 0;
                  const pct = hard > 0 ? Math.max(0, Math.min(100, (eff / hard) * 100)) : 0;
                  return (
                    <div key={key} className="cap-row">
                      <div className="cap-label">
                        <code>{key}</code>
                        <span>{eff} / {hard}</span>
                      </div>
                      <div className="cap-track" role="progressbar" aria-valuenow={eff} aria-valuemin={0} aria-valuemax={hard}>
                        <div className="cap-fill" style={{ width: pct + '%' }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="console-run-row" style={{ marginTop: 14, marginBottom: 0 }}>
              <button type="button" className="secondary-button" disabled={busy || !runId.trim()} onClick={checkSpectralRisk}>
                Check Spectral R0_eff (4×4 Preset)
              </button>
              {spectralState && (
                <span className={'status-badge ' + (spectralState.subcritical ? 'status-active' : 'status-revoked')}>
                  {spectralState.subcritical ? 'subcritical' : 'supercritical'} · R0_eff {spectralState.eff_r0.toFixed(3)}
                </span>
              )}
            </div>
            {spectralState && (
              <div className="console-meta">
                <span>
                  base_r0: {spectralState.base_r0.toFixed(3)} · eff_r0: {spectralState.eff_r0.toFixed(3)} · critical_attenuation: {spectralState.critical_attenuation.toFixed(3)}
                </span>
              </div>
            )}
          </article>

          {/* 1. Runtime Protection Telemetry */}
          <article className="console-card console-wide">
            <header className="console-card-head">
              <h3>Runtime Protection Telemetry</h3>
              <div className="console-actions">
                {runtimeEnabled === false && <span className="status-badge status-superseded">runtime off</span>}
                <button type="button" className="secondary-button" disabled={busy} onClick={loadRuntimeState}>
                  Refresh Runtime
                </button>
              </div>
            </header>
            {runtimeEnabled === false ? (
              <p className="console-empty">Runtime protection is turned off on this gateway. Enable <code>FB_RUNTIME_OS</code> to view live savings, blocks, and reviews.</p>
            ) : !telemetry ? (
              <p className="console-empty">Click Refresh Runtime to load live token savings, blocked prompts, taint blocks, output redactions, and escalation rate.</p>
            ) : (
              <div className="console-metrics">
                <div>
                  <span>Tokens saved</span>
                  <strong>{telemetry.tokens_saved ?? 0}</strong>
                </div>
                <div>
                  <span>Input blocks</span>
                  <strong>{telemetry.ingress_blocks ?? 0}</strong>
                </div>
                <div>
                  <span>Unsafe tool blocks</span>
                  <strong>{telemetry.taint_blocks ?? 0}</strong>
                </div>
                <div>
                  <span>Output leaks redacted</span>
                  <strong>{telemetry.output_redactions ?? 0}</strong>
                </div>
                <div>
                  <span>Output leaks blocked</span>
                  <strong>{telemetry.output_blocks ?? 0}</strong>
                </div>
                <div>
                  <span>Escalation rate</span>
                  <strong>{typeof telemetry.gray_band_rate === 'number' ? (telemetry.gray_band_rate * 100).toFixed(1) + '%' : '—'}</strong>
                </div>
              </div>
            )}
          </article>

          {/* 2. Shadow Auto-Discovery Proposals */}
          <article className="console-card">
            <header className="console-card-head">
              <h3>Auto-Discovery Proposals</h3>
              <span className="console-chip">{proposals.length} items</span>
            </header>
            {proposals.length === 0 ? (
              <p className="console-empty">No pending tool or data-scope proposals. Observed traffic will suggest rules here for review before enforcing them.</p>
            ) : (
              <div className="console-list">
                {proposals.map(proposal => {
                  const status = proposal.status ?? 'pending';
                  return (
                    <div key={proposal.proposal_id} className="console-item">
                      <div className="console-item-head">
                        <code>{proposal.proposal_id}</code>
                        <span className={'status-badge ' + (status === 'approved' ? 'status-active' : 'status-quarantined')}>
                          {status}
                        </span>
                      </div>
                      <p className="console-empty">{proposal.summary ?? proposal.kind ?? 'Suggested policy update'}</p>
                      <div className="console-meta">
                        <span>profile: {proposal.profile_id ?? 'default'} · type: {proposal.kind ?? 'rule'}</span>
                      </div>
                      {status !== 'approved' && (
                        <div className="console-actions" style={{ marginTop: 8 }}>
                          <button
                            type="button"
                            className="secondary-button"
                            disabled={busy}
                            onClick={() => approveProposal(proposal.proposal_id)}
                          >
                            Approve
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </article>

          {/* 3. Memory Quarantine Queue */}
          <article className="console-card">
            <header className="console-card-head">
              <h3>Memory Quarantine Queue</h3>
              <span className="console-chip">{memories.length} items</span>
            </header>
            {memories.length === 0 ? (
              <p className="console-empty">No quarantined memory entries waiting for review.</p>
            ) : (
              <div className="console-list">
                {memories.map(memory => {
                  const status = memory.status ?? 'quarantined';
                  return (
                    <div key={memory.memory_id} className="console-item">
                      <div className="console-item-head">
                        <code>{memory.memory_id}</code>
                        <span className={'status-badge ' + (status === 'promoted' ? 'status-active' : 'status-quarantined')}>
                          {status}
                        </span>
                      </div>
                      {memory.content && <p className="console-empty">{memory.content}</p>}
                      <div className="console-meta">
                        <span>session: {memory.session_id ?? '—'} · source: {memory.source_channel ?? '—'} · epoch: {memory.policy_epoch ?? '—'}</span>
                        <span>hash: {shortHash(memory.provenance_hash)}</span>
                      </div>
                      {status !== 'promoted' && (
                        <div className="console-actions" style={{ marginTop: 8 }}>
                          <button
                            type="button"
                            className="secondary-button"
                            disabled={busy}
                            onClick={() => promoteMemory(memory.memory_id)}
                          >
                            Promote
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </article>

          {/* 4. Red-Team Self-Immunization */}
          <article className="console-card">
            <header className="console-card-head">
              <h3>Red-Team Self-Immunization</h3>
              <span className="console-chip">auto-test</span>
            </header>
            <div className="console-run-row">
              <label>
                Profile ID
                <input
                  value={profileIdDraft}
                  onChange={e => setProfileIdDraft(e.target.value)}
                  placeholder="default"
                />
              </label>
              <button type="button" className="primary-button" disabled={busy} onClick={runRedTeamTraining}>
                Run Red-Team Test
              </button>
            </div>
            {!redTeamReport ? (
              <p className="console-empty">Run an automated attack test against this profile to find bypasses and check whether a safer update passes review.</p>
            ) : (
              <div className="console-item">
                <div className="console-item-head">
                  <span className={'status-badge ' + (redTeamReport.promoted ? 'status-active' : 'status-superseded')}>
                    {redTeamReport.promoted ? 'promoted' : 'kept current'}
                  </span>
                  <span className="console-pin">
                    {redTeamReport.old_version ?? '—'} → {redTeamReport.new_version ?? '—'}
                  </span>
                </div>
                <div className="console-meta">
                  <span>attack catch rate: {formatNum(redTeamReport.before_recall, 2)} → {formatNum(redTeamReport.after_recall, 2)}</span>
                  <span>false-alarm rate: {formatNum(redTeamReport.before_benign_fpr, 2)} → {formatNum(redTeamReport.after_benign_fpr, 2)}</span>
                  <span>bypasses found: {redTeamReport.bypasses_discovered ?? 0}</span>
                  {redTeamReport.reason && <span>note: {redTeamReport.reason}</span>}
                </div>
              </div>
            )}
          </article>

          {/* 5. Audit Merkle Proof Verifier */}
          <article className="console-card">
            <header className="console-card-head">
              <h3>Audit Proof Verifier</h3>
              <span className="console-chip">merkle</span>
            </header>
            <div className="console-run-row">
              <button type="button" className="secondary-button" disabled={busy} onClick={loadMerkleRoot}>
                Load Audit Root
              </button>
              {merkleRoot && (
                <span className="console-pin" title={merkleRoot.root}>
                  {merkleRoot.count} entries · {shortHash(merkleRoot.root)}
                </span>
              )}
            </div>
            <div className="console-run-row">
              <label>
                Entry sequence #
                <input
                  type="number"
                  min="1"
                  step="1"
                  value={proofSeqDraft}
                  onChange={e => setProofSeqDraft(e.target.value)}
                />
              </label>
              <button type="button" className="secondary-button" disabled={busy} onClick={loadMerkleProof}>
                Verify Entry Proof
              </button>
            </div>
            {merkleProof && (
              <div className="console-item">
                <div className="console-item-head">
                  <code>entry #{merkleProof.seq}</code>
                  <span className="status-badge status-active">proof loaded</span>
                </div>
                <div className="console-meta">
                  <span>entry hash: {shortHash(merkleProof.entry_hash)}</span>
                  <span>root hash: {shortHash(merkleProof.root)}</span>
                  <span>proof steps: {merkleProof.steps?.length ?? 0}</span>
                </div>
              </div>
            )}
          </article>
        </div>
      </div>
    </section>
  );
}
