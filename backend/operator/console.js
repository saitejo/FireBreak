'use strict';
const byId = id => document.getElementById(id);
const el = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (className) node.className = className;
  return node;
};
let mode = '';
let credential = '';
let busy = false;
let review = null;
let previewArguments = null;
let reconciliation = null;
const money = cents => new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(Number(cents) / 100);
const date = seconds => new Date(Number(seconds) * 1000).toLocaleString();
function notice(message, error = false) {
  byId('notice').textContent = message;
  byId('notice').className = error ? 'error' : '';
}
async function api(path, method = 'GET', data) {
  const headers = { Authorization: 'Bearer ' + credential };
  if (data !== undefined) headers['Content-Type'] = 'application/json';
  const response = await fetch(path, { method, headers, cache: 'no-store', body: data === undefined ? undefined : JSON.stringify(data) });
  const result = await response.json();
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Request failed (' + response.status + ')');
  return result;
}
function empty(container, message) {
  container.append(el('p', message, 'empty'));
}
function tableRows(id, rows, render, columns) {
  const body = byId(id);
  body.replaceChildren();
  if (!rows.length) {
    const row = el('tr');
    const cell = el('td', 'No records yet.', 'muted');
    cell.colSpan = columns;
    row.append(cell); body.append(row); return;
  }
  rows.forEach(item => {
    const row = el('tr');
    render(item).forEach(value => {
      const cell = el('td');
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value == null ? '—' : String(value);
      row.append(cell);
    });
    body.append(row);
  });
}
async function action(fn, message) {
  if (busy) return;
  busy = true;
  try { await fn(); await refresh(); notice(message); }
  catch (error) { notice(error.message || 'Request failed', true); }
  finally { busy = false; }
}
function button(label, fn) {
  const b = el('button', label, 'outline');
  b.type = 'button';
  b.addEventListener('click', fn);
  return b;
}
function renderInbox(rows) {
  const box = byId('applications');
  box.replaceChildren();
  if (!rows.length) empty(box, 'No pilot applications yet.');
  rows.forEach(item => {
    const card = el('article', null, 'card');
    card.append(el('div', item.reference + ' · ' + date(item.created), 'eyebrow'), el('h3', item.company), el('p', item.email), el('p', item.workflow));
    card.append(button('Delete application', () => {
      if (window.confirm('Permanently delete application ' + item.reference + '?')) {
        action(() => api('/v1/pilots/' + encodeURIComponent(item.reference), 'DELETE'), 'Application deleted.');
      }
    }));
    box.append(card);
  });
}
function renderActions(data) {
  byId('tool-count').textContent = data.tools.length;
  byId('call-count').textContent = data.grants.reduce((sum, grant) => sum + grant.used_calls, 0);
  byId('action-count').textContent = data.unresolved.length;
  tableRows('tools', data.tools, tool => [tool.name, tool.effect, tool.version, tool.url], 4);
  tableRows('tool-grants', data.grants, grant => {
    const identity = el('div');
    identity.append(el('strong', grant.grant_id), el('div', grant.tool, 'mono'));
    const state = grant.stopped_at != null ? 'Run stopped' : grant.revoked ? 'Revoked' : Date.now() / 1000 >= grant.expires_at ? 'Expired' : grant.used_calls >= grant.max_calls ? 'Exhausted' : 'Active';
    const revoke = button('Revoke tool grant', () => {
      if (window.confirm('Revoke tool grant ' + grant.grant_id + '? Future requests will be denied.')) {
        action(() => api('/v1/action-grants/' + encodeURIComponent(grant.grant_id), 'DELETE'), 'Tool grant revoked.');
      }
    });
    revoke.disabled = state !== 'Active';
    const controls = el('div', null, 'grant-controls');
    const tool = data.tools.find(item => item.name === grant.tool);
    identity.append(el('div', 'Private-read generation: ' + grant.generation, 'muted'));
    if (state === 'Active' && tool && tool.effect === 'external' && grant.generation > 0) {
      controls.append(button('Review external grant', () => openReview(grant, tool)));
    }
    if (grant.approved_until) identity.append(el('div', 'One-call approval until ' + date(grant.approved_until), 'muted'));
    controls.append(revoke);
    if (grant.stopped_at == null) controls.append(button('Stop run', () => {
      if (window.confirm('Permanently stop tool run ' + grant.run_id + ' for every agent? Already admitted actions can finish. Separate refund grants are unchanged.')) {
        action(() => api('/v1/action-runs/' + encodeURIComponent(grant.run_id), 'DELETE'), 'Tool run stopped.');
      }
    }));
    return [identity, grant.agent + ' / ' + grant.run_id, grant.used_calls + ' / ' + grant.max_calls, date(grant.expires_at), state, controls];
  }, 6);
  const unresolved = byId('tool-unresolved');
  unresolved.replaceChildren();
  if (!data.unresolved.length) empty(unresolved, 'No unresolved actions.');
  data.unresolved.forEach(op => {
    const card = el('article', null, 'card');
    card.append(el('div', op.status.toUpperCase(), 'eyebrow'),
      el('h3', op.operation_id, 'mono'), el('p', 'Grant: ' + op.grant_id + ' · Agent: ' + op.agent + ' · Run: ' + op.run_id, 'mono'),
      el('p', 'Request: ' + op.request_id, 'mono'));
    const grant = data.grants.find(item => item.grant_id === op.grant_id);
    const tool = grant && data.tools.find(item => item.name === grant.tool);
    if (grant && tool) {
      card.append(button('Verify handler receipt', () => openReconciliation(op, grant, tool)));
    } else {
      card.append(el('p', 'Receipt verification is unavailable for this tool in the current registry.', 'muted'));
    }
    unresolved.append(card);
  });
  tableRows('tool-events', data.events, event => [date(event.timestamp), event.event, event.run_id, event.grant_id, event.operation_id, event.reason], 6);
}
function renderGateway(data) {
  byId('workspace-name').textContent = data.workspace;
  byId('action-section').hidden = !data.actions;
  byId('refund-section').hidden = !Array.isArray(data.grants);
  byId('environment').textContent = Array.isArray(data.grants) ? (data.live ? 'LIVE STRIPE' : 'TEST STRIPE') : 'TOOL GATEWAY';
  if (data.actions) renderActions(data.actions);
  if (!Array.isArray(data.grants)) return;
  byId('limits').textContent = 'Unresolved ' + money(data.outstanding_cents) + ' of ' + money(data.unresolved_limit_cents) + ' · Burst capacity ' + money(data.burst_cents);
  byId('spent').textContent = money(data.used_cents);
  byId('daily').textContent = money(data.daily_limit_cents);
  byId('unresolved-count').textContent = data.unresolved.length;
  tableRows('grants', data.grants, g => {
    const info = el('div');
    info.append(el('strong', g.grant_id), el('div', g.charge, 'mono'));
    const state = g.revoked ? 'Revoked' : Date.now() / 1000 >= g.expires_at ? 'Expired' : 'Active';
    const revoke = button('Revoke', () => {
      if (window.confirm('Revoke grant ' + g.grant_id + '? Future requests will be denied.')) {
        action(() => api('/v1/grants/' + encodeURIComponent(g.grant_id), 'DELETE'), 'Grant revoked.');
      }
    });
    revoke.disabled = state !== 'Active';
    return [info, g.agent, money(g.spent_cents) + ' / ' + money(g.limit_cents), date(g.expires_at), state, revoke];
  }, 6);
  const unresolved = byId('unresolved');
  unresolved.replaceChildren();
  if (!data.unresolved.length) empty(unresolved, 'No unresolved operations.');
  data.unresolved.forEach(op => {
    const card = el('article', null, 'card');
    card.append(el('div', op.status.toUpperCase(), 'eyebrow'), el('h3', money(op.amount_cents)), el('p', 'Operation: ' + op.operation_id, 'mono'), el('p', 'Grant: ' + op.grant_id + ' · Charge: ' + op.charge, 'mono'));
    const form = el('form');
    const label = el('label', 'Verified Stripe refund ID');
    const input = el('input');
    input.required = true; input.pattern = 're_[A-Za-z0-9]{1,120}'; input.placeholder = 're_…'; input.autocomplete = 'off';
    label.append(input);
    const submit = el('button', 'Reconcile'); submit.type = 'submit';
    form.append(label, submit);
    form.addEventListener('submit', event => {
      event.preventDefault();
      const refundId = input.value.trim();
      if (window.confirm('Verify and reconcile this operation with ' + refundId + '?')) {
        action(() => api('/v1/operations/' + encodeURIComponent(op.operation_id) + '/reconcile', 'POST', { refund_id: refundId }), 'Operation reconciled.');
      }
    });
    card.append(form); unresolved.append(card);
  });
  tableRows('events', data.events, e => [date(e.timestamp), e.event, [e.grant_id, e.agent].filter(Boolean).join(' / ') || '—', e.operation_id, e.reason], 5);
}
function clearReview() {
  review = null;
  previewArguments = null;
  byId('review-arguments').value = '';
  byId('review-json').textContent = '';
  byId('review-context').replaceChildren();
  byId('review-error').textContent = '';
  byId('review-preview').hidden = true;
  if (byId('tool-review').open) byId('tool-review').close();
}
function openReview(grant, tool) {
  clearReview();
  review = { grant_id: grant.grant_id, agent: grant.agent, run_id: grant.run_id, tool: grant.tool,
    generation: grant.generation, used_calls: grant.used_calls };
  const context = byId('review-context');
  for (const [label, value] of [
    ['Grant', grant.grant_id], ['Tool', grant.tool], ['Agent', grant.agent], ['Run', grant.run_id],
    ['Private-read generation', grant.generation], ['Calls used', grant.used_calls],
    ['Version', tool.version], ['Handler URL', tool.url]
  ]) context.append(el('div', label + ': ' + value));
  byId('tool-review').showModal();
  byId('review-arguments').focus();
}
function canonical(value, depth = 0) {
  if (depth > 16) throw new Error('Arguments are nested too deeply.');
  if (Array.isArray(value)) return value.map(item => canonical(item, depth + 1));
  if (value !== null && typeof value === 'object') {
    return Object.fromEntries(Object.keys(value).sort().map(key => [key, canonical(value[key], depth + 1)]));
  }
  if (typeof value === 'number' && !Number.isSafeInteger(value)) throw new Error('Use safe integers or decimal strings.');
  return value;
}
byId('review-form').addEventListener('submit', event => {
  event.preventDefault();
  if (!review) return;
  try {
    const parsed = JSON.parse(byId('review-arguments').value);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('Enter a JSON object.');
    previewArguments = canonical(parsed);
    byId('review-json').textContent = JSON.stringify(previewArguments, null, 2);
    byId('review-error').textContent = '';
    byId('review-preview').hidden = false;
    byId('approve-call').focus();
  } catch (error) {
    previewArguments = null;
    byId('review-preview').hidden = true;
    byId('review-json').textContent = '';
    byId('review-error').textContent = error instanceof SyntaxError ? 'Enter valid JSON.' : error.message;
  }
});
byId('review-arguments').addEventListener('input', () => {
  previewArguments = null;
  byId('review-preview').hidden = true;
  byId('review-json').textContent = '';
  byId('review-error').textContent = '';
});
byId('approve-call').addEventListener('click', () => {
  if (!review || previewArguments === null || busy) return;
  const { grant_id, ...scope } = review;
  const body = { ...scope, arguments: previewArguments };
  clearReview();
  action(() => api('/v1/action-grants/' + encodeURIComponent(grant_id) + '/approve', 'POST', body), 'One-call approval recorded.');
});
byId('cancel-review').addEventListener('click', clearReview);
byId('tool-review').addEventListener('cancel', event => { event.preventDefault(); clearReview(); });
function clearReconciliation() {
  reconciliation = null;
  byId('reconcile-arguments').value = '';
  byId('reconcile-context').replaceChildren();
  byId('reconcile-error').textContent = '';
  if (byId('operation-reconcile').open) byId('operation-reconcile').close();
}
function openReconciliation(op, grant, tool) {
  clearReconciliation();
  reconciliation = { operation_id: op.operation_id, tool: grant.tool };
  const context = byId('reconcile-context');
  for (const [label, value] of [
    ['Operation', op.operation_id], ['Grant', op.grant_id], ['Tool', grant.tool],
    ['Agent', op.agent], ['Run', op.run_id], ['Version', tool.version], ['Handler URL', tool.url]
  ]) context.append(el('div', label + ': ' + value));
  byId('operation-reconcile').showModal();
  byId('reconcile-arguments').focus();
}
byId('reconcile-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (!reconciliation || busy) return;
  let args;
  try {
    args = JSON.parse(byId('reconcile-arguments').value);
    if (!args || typeof args !== 'object' || Array.isArray(args)) throw new Error('Enter a JSON object.');
    args = canonical(args);
  } catch (error) {
    byId('reconcile-error').textContent = error instanceof SyntaxError ? 'Enter valid JSON.' : error.message;
    return;
  }
  const { operation_id, tool } = reconciliation;
  busy = true;
  byId('verify-receipt').disabled = true;
  byId('reconcile-error').textContent = '';
  try {
    await api('/v1/action-operations/' + encodeURIComponent(operation_id) + '/reconcile', 'POST', { tool, arguments: args });
    clearReconciliation();
    await refresh();
    notice('Handler receipt verified. Operation reconciled.');
  } catch (error) {
    if (reconciliation) byId('reconcile-error').textContent = 'Receipt could not be verified: ' + (error.message || 'Request failed') + '. No action was resent.';
    else notice('Receipt verification completed, but refresh failed: ' + (error.message || 'Request failed'), true);
  } finally {
    busy = false;
    byId('verify-receipt').disabled = false;
  }
});
byId('cancel-reconcile').addEventListener('click', () => { if (!busy) clearReconciliation(); });
byId('operation-reconcile').addEventListener('cancel', event => {
  event.preventDefault();
  if (!busy) clearReconciliation();
});
async function refresh() {
  clearReview();
  clearReconciliation();
  if (mode === 'site') renderInbox(await api('/v1/pilots'));
  else if (mode === 'gateway') renderGateway(await api('/v1/overview'));
}
function disconnect() {
  clearReview();
  clearReconciliation();
  credential = '';
  byId('token').value = '';
  byId('workspace').hidden = true;
  byId('session').hidden = true;
  byId('connect-form').hidden = false;
  for (const id of ['applications', 'grants', 'unresolved', 'events', 'workspace-name', 'spent', 'daily', 'unresolved-count', 'environment', 'limits', 'tool-count', 'call-count', 'action-count', 'tools', 'tool-grants', 'tool-unresolved', 'tool-events']) byId(id).replaceChildren();
  notice('Disconnected.');
}
byId('connect-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (busy) return;
  busy = true;
  credential = byId('token').value.trim();
  try {
    await refresh();
    byId('token').value = '';
    byId('connect-form').hidden = true;
    byId('session').hidden = false;
    byId('workspace').hidden = false;
    byId(mode === 'site' ? 'inbox' : 'gateway').hidden = false;
    notice('Connected. Data is up to date.');
  } catch (error) { credential = ''; notice(error.message || 'Connection failed', true); }
  finally { busy = false; }
});
byId('refresh').addEventListener('click', async () => {
  if (busy) return;
  busy = true;
  try { await refresh(); notice('Data refreshed.'); }
  catch (error) { notice(error.message || 'Refresh failed', true); }
  finally { busy = false; }
});
byId('disconnect').addEventListener('click', () => { if (!busy) disconnect(); });
(async () => {
  try {
    const response = await fetch('/health', { cache: 'no-store' });
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (!['site', 'gateway'].includes(data.mode)) throw new Error();
    mode = data.mode;
    byId('mode').textContent = mode === 'site' ? 'Website deployment · pilot application inbox' : 'Gateway deployment · authorized operations';
    byId('connect-button').disabled = false;
  } catch {
    byId('mode').textContent = 'Deployment status unavailable. Reload to retry.';
    notice('Could not determine deployment mode.', true);
  }
})();
