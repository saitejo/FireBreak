import Budget from './Budget';
import OperatorConsole from './OperatorConsole';
import PolicyBuilder from './PolicyBuilder';
import { useState, type SyntheticEvent } from 'react';

function Mark({ small = false }: { small?: boolean }) {
  return <svg className={small ? 'mark small' : 'mark'} viewBox="0 0 40 40" aria-hidden="true">
    <path d="M20 1 38 11.5v17L20 39 2 28.5v-17L20 1Z" fill="currentColor"/>
    <path d="m10 25 10-17 10 17h-6l-4-7-4 7h-6Zm0 3h20l-10 6-10-6Z" fill="#f5f2eb"/>
  </svg>;
}

function Arrow() {
  return <svg viewBox="0 0 20 20" width="19" height="19" fill="none" aria-hidden="true"><path d="M3 10h13m-5-5 5 5-5 5" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"/></svg>;
}

function GateVisual() {
  return <div className="gate-visual" role="img" aria-label="Architecture illustration. An agent submits a scoped tool request to Firebreak. The gateway verifies the grant and dispatches to a registered customer-hosted handler.">
    <div className="visual-top"><span><i/> ARCHITECTURE / 01</span><span>FIG. 01</span></div>
    <svg className="gate-art" viewBox="0 0 520 345" fill="none" aria-hidden="true">
      <defs>
        <pattern id="grid" width="24" height="24" patternUnits="userSpaceOnUse"><path d="M24 0H0v24" fill="none" stroke="#6e6876" strokeOpacity=".21"/></pattern>
        <linearGradient id="face" x1="200" y1="70" x2="320" y2="250" gradientUnits="userSpaceOnUse"><stop stopColor="#ffb293"/><stop offset=".48" stopColor="#ff694d"/><stop offset="1" stopColor="#bf342c"/></linearGradient>
        <linearGradient id="side" x1="250" y1="60" x2="350" y2="260" gradientUnits="userSpaceOnUse"><stop stopColor="#a84134"/><stop offset="1" stopColor="#5c2329"/></linearGradient>
        <radialGradient id="glow"><stop stopColor="#e64a34" stopOpacity=".32"/><stop offset="1" stopColor="#e64a34" stopOpacity="0"/></radialGradient>
      </defs>
      <rect width="520" height="345" fill="url(#grid)"/>
      <ellipse cx="265" cy="184" rx="167" ry="145" fill="url(#glow)"/>
      <g stroke="#766b77" strokeOpacity=".4" strokeWidth="1">
        <path d="m41 240 218 88 222-91M43 221l216 89 219-91M45 202l214 88 216-89M62 189l197 82 199-82"/>
        <path d="m85 224 174-71 175 71M119 239l140-57 142 57M158 254l101-41 103 41M201 272l58-24 60 24"/>
      </g>
      <path d="M39 183h102l48 22h49" stroke="#ff7658" strokeWidth="2" strokeDasharray="4 5"/>
      <path d="M284 202h53l44-24h100" stroke="#ff7658" strokeWidth="2"/>
      <path d="m469 173 10 5-10 5" stroke="#ff7658" strokeWidth="2"/>
      <g>
        <path d="m155 232 100-45 112 43-103 47-109-45Z" fill="#38272c" stroke="#a94b3f"/>
        <path d="m155 232 109 45v12l-109-45v-12Zm109 45 103-47v12l-103 47v-12Z" fill="#50262b" stroke="#ad493c"/>
        <path d="m171 211 88-39 96 37-91 42-93-40Z" fill="#65312e" stroke="#d45c43"/>
        <path d="m171 211 93 40v12l-93-40v-12Zm93 40 91-42v12l-91 42v-12Z" fill="#51242a" stroke="#d45c43"/>
        <path d="m190 190 69-31 78 30-72 34-75-33Z" fill="#8a3e32" stroke="#ed7252"/>
        <path d="m190 190 75 33v11l-75-33v-11Zm75 33 72-34v11l-72 34v-11Z" fill="#67292a" stroke="#ed7252"/>
      </g>
      <g strokeLinejoin="round">
        <path d="m199 173 0-84 61-28 58 23v88l-17 8v-78l-40-16-44 20v77l-18-10Z" fill="url(#side)" stroke="#f47b59"/>
        <path d="m199 89 61-28 58 23-61 29-58-24Z" fill="#ff9470" stroke="#ffb399"/>
        <path d="m199 89 58 24v88l-18 8v-73l-22-9v73l-18-8V89Z" fill="url(#face)" stroke="#ff9c78"/>
        <path d="m257 113 61-29v88l-18 9v-74l-25 12v73l-18 9v-88Z" fill="url(#face)" stroke="#ff9770"/>
        <path d="m275 119 25-12v74l-25 11v-73Z" fill="#281c25" stroke="#ed7654"/>
        <path d="m205 103 44 18m-44-10 44 18m-44-10 44 18m-44 0 8 3m-8 4 8 3m-8 4 8 3m-8 4 8 3m30-7 6 3m-6 4 6 3m-6 4 6 3" stroke="#9b382b" strokeOpacity=".7"/>
        <path d="m264 120 46-22m-46 30 7-3m-7 11 7-3m-7 11 7-3m-7 11 7-3m-7 11 7-3m-7 11 7-3m-7 11 7-3" stroke="#a6402d"/>
      </g>
      <g fill="#ff9a77"><circle cx="42" cy="183" r="4"/><circle cx="478" cy="178" r="4"/></g>
      <g stroke="#ff8463" strokeOpacity=".65"><path d="M258 60V34h61"/><path d="M263 277v30"/><path d="M32 45h15m-7-7v14M474 292h15m-7-7v14"/></g>
      <g fill="#ffad91" fontFamily="monospace" fontSize="9" letterSpacing="1.2"><text x="323" y="37">POLICY GATE</text><text x="273" y="309">ENFORCEMENT</text></g>
    </svg>
    <div className="visual-flow"><div><span>01 / REQUEST</span><strong>AI agent</strong></div><b>→</b><div className="flow-active"><span>02 / VERIFY</span><strong>Firebreak</strong></div><b>→</b><div><span>03 / EXECUTE</span><strong>Tool handler</strong></div></div>
  </div>;
}

function PilotForm() {
  const [status, setStatus] = useState<'idle' | 'sending' | 'success' | 'error'>('idle');
  const [reference, setReference] = useState('');
  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    if (status === 'sending') return;
    const data = new FormData(event.currentTarget);
    setStatus('sending');
    try {
      const response = await fetch('/v1/pilots', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email: String(data.get('email')).trim(), company: String(data.get('company')).trim(), workflow: String(data.get('workflow')).trim() }) });
      if (response.status !== 201) throw new Error('Submission failed');
      const result: { reference?: string } = await response.json();
      if (!result.reference) throw new Error('Missing reference');
      setReference(result.reference);
      setStatus('success');
    } catch { setStatus('error'); }
  }
  if (status === 'success') return <div className="form-success" role="status"><h3>Application received.</h3><p>Your reference is <strong>{reference}</strong>. We’ll use your email to follow up.</p><button className="secondary-button" onClick={() => { setStatus('idle'); setReference(''); }}>Submit another application</button></div>;
  return <form className="pilot-form" onSubmit={submit}>
    <label>Work email<input name="email" type="email" autoComplete="email" required maxLength={254} placeholder="you@company.com"/></label>
    <label>Company<input name="company" autoComplete="organization" required maxLength={100} placeholder="Company name"/></label>
    <label>Describe your agent workflow<textarea name="workflow" required minLength={10} maxLength={1000} rows={4} placeholder="Which tool actions should your agent be allowed to perform?"/></label>
    {status === 'error' && <p className="form-error" role="alert">We couldn’t submit your application. Check your details and try again.</p>}
    <button className="primary-button" disabled={status === 'sending'}>{status === 'sending' ? 'Submitting…' : 'Apply for the pilot'} <Arrow/></button>
    <p className="form-note">We store these details in our private inbox to follow up about your pilot. Leave out credentials and customer data. No payment is collected here.</p>
  </form>;
}

export default function App() {
  return <div className="site">
    <header className="site-header"><div className="header-inner">
      <a className="brand" href="/" aria-label="Firebreak home"><Mark/> <span>Firebreak</span></a>
      <nav aria-label="Main navigation"><a href="#architecture">Architecture</a><a href="#policy-builder">Policy builder</a><a href="/guide">Integration guide</a><a href="/console">Console <span aria-hidden="true">↗</span></a></nav>
      <a className="header-cta" href="#pilot">Apply for pilot <Arrow/></a>
    </div></header>
    <main>
      <section className="hero wrap">
        <div className="hero-copy"><div className="eyebrow"><span className="eyeline"/> AGENT SECURITY / TOOL GATEWAY</div>
          <h1>Secure every<br/>agent <em>tool call.</em></h1>
          <p className="hero-description">Firebreak is a private authorization gateway for AI agents. Your backend grants specific tool calls. Your agents act within those boundaries, with a local record of reservations and outcomes.</p>
          <div className="hero-actions"><a className="primary-button" href="#pilot">Apply for the $2,500 pilot <Arrow/></a><a className="text-link" href="#architecture">See how it works <span>↓</span></a></div>
          <div className="hero-foot"><span className="status-dot"/> SELF-HOSTED FIRST <span className="foot-divider"/> REGISTERED TOOLS</div>
        </div>
        <GateVisual/>
      </section>
      <section className="principles"><div className="wrap principle-grid">
        <div><span>01 / AUTHORITY</span><strong>Exact-argument grants</strong></div>
        <div><span>02 / CONTROL</span><strong>Bounded call counts</strong></div>
        <div><span>03 / EVIDENCE</span><strong>Auditable decisions</strong></div>
      </div></section>
      <section id="architecture" className="architecture wrap">
        <div className="section-heading"><div className="eyebrow"><span className="eyeline"/> THE CONTROL PATH</div><h2>One workflow. Clear boundaries.</h2><p>Keep authorization in your infrastructure, where your backend can define exactly what an agent may do.</p></div>
        <div className="steps">
          <article><span className="step-number">01</span><h3>Issue a grant</h3><p>Your trusted backend issues an expiring grant for one agent, one run, a registered tool and exact arguments, with a maximum call count.</p></article>
          <article><span className="step-number">02</span><h3>Request the tool</h3><p>The agent submits its grant ID and tool request. Firebreak denies unregistered tools, mismatched arguments and revoked authority.</p></article>
          <article><span className="step-number">03</span><h3>Enforce and record</h3><p>The gateway dispatches once to the fixed HTTPS endpoint for the registered tool. It records the outcome and holds ambiguous attempts for review.</p></article>
        </div>
        <a className="text-link" href="/guide">Read the integration guide <Arrow/></a>
      </section>
      <section className="tool-section"><div className="wrap">
        <div className="section-heading"><div className="eyebrow"><span className="eyeline"/> REGISTERED TOOLS</div><h2>One boundary for every action.</h2><p>Connect customer-hosted JSON HTTPS handlers to fixed tool endpoints. Register only the actions your agents need.</p></div>
        <div className="tool-grid">
          {[['email.send', 'Send a message to an approved recipient.'], ['records.read', 'Retrieve a specific record for a task.'], ['files.share', 'Share a file with a defined destination.'], ['tickets.update', 'Update a ticket with approved fields.']].map(([name, detail]) => <article key={name}><code>{name}</code><p>{detail}</p></article>)}
        </div>
        <p className="tool-note">Examples of tools you can register. Custom workflows use your own handlers.</p>
      </div></section>
      <PolicyBuilder/>
      <OperatorConsole/>
      <Budget/>
      <section className="limits"><div className="wrap limits-inner"><div><div className="eyebrow"><span className="eyeline"/> SECURITY BOUNDARY</div><h2>Authority stays with your backend.</h2></div><p>Your backend decides which actions qualify. Keep handler credentials in the gateway and restrict direct access to your handlers. A model cannot issue grants or expand its own authority. Stripe refunds are available as a separate specialized workflow.</p></div></section>
      <section id="pilot" className="pilot wrap"><div className="pilot-copy"><div className="eyebrow"><span className="eyeline"/> DESIGN PARTNER PILOT</div><h2>Bring one agent workflow.</h2><p>A paid, hands-on design pilot for teams deploying agents with real tool access.</p><div className="price"><strong>$2,500</strong><span> / 30 days</span></div><p className="pilot-detail">We’ll map one workflow, help install the gateway in your test environment, and deliver a report on allowed calls, blocked requests and recovery after timeouts.</p></div><PilotForm/></section>
    </main>
    <footer className="site-footer"><div className="wrap footer-inner"><a className="brand" href="/"><Mark small/> <span>Firebreak</span></a><span>Agent tool authorization for engineering teams.</span><a href="/guide">Integration guide</a></div></footer>
  </div>;
}
