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
function renderGateway(data) {
  byId('workspace-name').textContent = data.workspace;
  byId('environment').textContent = data.live ? 'LIVE STRIPE' : 'TEST STRIPE';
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
async function refresh() {
  if (mode === 'site') renderInbox(await api('/v1/pilots'));
  else if (mode === 'gateway') renderGateway(await api('/v1/overview'));
}
function disconnect() {
  credential = '';
  byId('token').value = '';
  byId('workspace').hidden = true;
  byId('session').hidden = true;
  byId('connect-form').hidden = false;
  for (const id of ['applications', 'grants', 'unresolved', 'events', 'workspace-name', 'spent', 'daily', 'unresolved-count', 'environment', 'limits']) byId(id).replaceChildren();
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
    byId('mode').textContent = mode === 'site' ? 'Website deployment · pilot application inbox' : 'Gateway deployment · refund operations';
    byId('connect-button').disabled = false;
  } catch {
    byId('mode').textContent = 'Deployment status unavailable. Reload to retry.';
    notice('Could not determine deployment mode.', true);
  }
})();
