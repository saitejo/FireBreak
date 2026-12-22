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
        </div>
      </div>
    </section>
  );
}
