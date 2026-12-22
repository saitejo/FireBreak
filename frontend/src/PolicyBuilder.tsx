import { useState } from 'react';

type Effect = 'read' | 'private_read' | 'write' | 'external';
type Tool = { id: number; name: string; url: string; effect: Effect; version: string };
const effects: Effect[] = ['read', 'private_read', 'write', 'external'];
const descriptions: Record<Effect, string> = {
  read: 'Reads non-private information.',
  private_read: 'Reads private information and advances the run’s private-read generation.',
  write: 'Changes a customer-managed resource.',
  external: 'Sends information outside the trusted boundary. After a private read, operator approval is required.',
};

function validUrl(value: string) {
  if (value.length > 2048 || /[^!-~]/.test(value) || !value || /[?#\\@]/.test(value) || !/^https:\/\/[^/]+/i.test(value)) return false;
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && !!url.hostname && !url.username && !url.password && (!url.port || url.port === '443');
  } catch { return false; }
}

function toolError(tool: Tool, tools: Tool[]) {
  if (tool.name.length > 128 || !/^[A-Za-z][A-Za-z0-9_-]*(\.[A-Za-z][A-Za-z0-9_-]*)*$/.test(tool.name)) return 'Use a valid tool name, such as tickets.update.';
  if (tools.some(other => other.id !== tool.id && other.name === tool.name)) return 'Tool names must be unique.';
  if (!validUrl(tool.url)) return 'Use a fixed HTTPS URL with no credentials, query or fragment. Only port 443 is supported.';
  if (!/^[A-Za-z0-9_-]{1,128}$/.test(tool.version)) return 'Use a version of 1–128 letters, digits, underscores or hyphens.';
  return '';
}

export default function PolicyBuilder() {
  const [tools, setTools] = useState<Tool[]>([
    { id: 1, name: 'records.read', url: 'https://tools.example/records/read', effect: 'private_read', version: 'v1' },
    { id: 2, name: 'email.send', url: 'https://tools.example/email/send', effect: 'external', version: 'v1' },
  ]);
  const [nextId, setNextId] = useState(3);
  const [message, setMessage] = useState('');
  const errors = tools.map(tool => toolError(tool, tools));
  const valid = tools.length > 0 && errors.every(error => !error);
  const config = valid ? JSON.stringify(Object.fromEntries(tools.map((tool, index) => [
    tool.name, { url: tool.url, token: 'REPLACE_WITH_UNIQUE_HANDLER_TOKEN_' + (index + 1), effect: tool.effect, version: tool.version },
  ])), null, 2) : '';

  function update(id: number, patch: Partial<Omit<Tool, 'id'>>) {
    setTools(current => current.map(tool => tool.id === id ? { ...tool, ...patch } : tool));
    setMessage('');
  }
  function addTool() {
    setTools(current => [...current, { id: nextId, name: '', url: '', effect: 'read', version: 'v1' }]);
    setNextId(nextId + 1);
    setMessage('');
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(config);
      setMessage('Configuration copied.');
    } catch {
      setMessage('Clipboard unavailable. Select and copy the template below.');
    }
  }
  function download() {
    const url = URL.createObjectURL(new Blob([config + '\n'], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'fb-tools.template.json';
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    setMessage('Configuration template prepared.');
  }

  return <section id="policy-builder" className="policy-builder">
    <div className="wrap">
      <div className="section-heading">
        <div className="eyebrow"><span className="eyeline"/> LOCAL CONFIGURATION</div>
        <h2>Build your tool registry.</h2>
        <p>Define the fixed endpoints your agents may use. Export an FB_TOOLS template and replace its token placeholders in your secret manager.</p>
      </div>
      <div className="builder-layout">
        <div className="builder-tools">
          {tools.map((tool, index) => <fieldset className="builder-tool" key={tool.id}>
            <legend>Tool {index + 1}</legend>
            <div className="builder-fields">
              <label>Tool name {index + 1}<input value={tool.name} maxLength={128} placeholder="tickets.update" onChange={e => update(tool.id, { name: e.target.value })}/></label>
              <label>Version {index + 1}<input value={tool.version} maxLength={128} placeholder="v1" onChange={e => update(tool.id, { version: e.target.value })}/></label>
              <label className="builder-wide">Handler URL {index + 1}<input value={tool.url} maxLength={2048} placeholder="https://tools.example/action" onChange={e => update(tool.id, { url: e.target.value })}/></label>
              <label className="builder-wide">Effect {index + 1}<select value={tool.effect} onChange={e => update(tool.id, { effect: e.target.value as Effect })}>
                {effects.map(effect => <option key={effect} value={effect}>{effect}</option>)}
              </select></label>
            </div>
            <p className="builder-help">{descriptions[tool.effect]}</p>
            {errors[index] && <p className="builder-error" role="status">{errors[index]}</p>}
            <button type="button" className="secondary-button" onClick={() => { setTools(current => current.filter(item => item.id !== tool.id)); setMessage(''); }} disabled={tools.length === 1}>Remove tool {index + 1}</button>
          </fieldset>)}
          <button type="button" className="secondary-button" onClick={addTool} disabled={tools.length >= 128}>Add tool</button>
        </div>
        <aside className="builder-output">
          <div className="eyebrow"><span className="eyeline"/> FB_TOOLS TEMPLATE</div>
          <h3>Review your configuration</h3>
          <p>Use fixed HTTPS endpoints without credentials, query strings or fragments. Keep secrets out of this builder. Values stay in this page.</p>
          <div className="builder-warning"><strong>Private read → external action</strong><p>After a private read in the same run, an external action needs a one-call operator approval. The approval expires within five minutes or at the next private read.</p></div>
          <label htmlFor="builder-output">JSON template</label>
          <textarea id="builder-output" className="builder-json" readOnly value={config} rows={14} placeholder="Complete the tool fields to generate a template." spellCheck={false}/>
          <div className="builder-actions">
            <button type="button" className="primary-button" disabled={!valid} onClick={copy}>Copy JSON</button>
            <button type="button" className="secondary-button" disabled={!valid} onClick={download}>Download JSON</button>
          </div>
          <p className="builder-help" role="status">{message || 'Replace each token placeholder with a distinct random handler credential before deployment.'}</p>
        </aside>
      </div>
      <p className="builder-related"><a className="text-link" href="#budget">Optional Stripe refund calculator ↓</a></p>
    </div>
  </section>;
}
