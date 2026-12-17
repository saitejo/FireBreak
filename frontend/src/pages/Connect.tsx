import React, { useState } from 'react';
import { apiBase } from '../api';
import type { Ctx } from '../App';

const Snippet: React.FC<{ title: string; code: string }> = ({ title, code }) => {
  const [copied, setCopied] = useState(false);
  return (
    <div className="mt-5">
      <div className="flex items-center justify-between mb-2">
        <span className="label">{title}</span>
        <button
          className="plain"
          onClick={() => {
            navigator.clipboard.writeText(code);
            setCopied(true);
            setTimeout(() => setCopied(false), 1200);
          }}
        >
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <pre className="code">{code}</pre>
    </div>
  );
};

const STEPS = [
  ['User message', 'input', 'Jailbreaks and multi-turn escalation, before the model sees it.'],
  ['Retrieved content', 'retrieval', 'Hidden instructions in emails, documents, web pages and tool results.'],
  ['Tool call', 'tool_call', 'Tool name and arguments, checked against the allowlist and where the data came from. Fails closed.'],
  ['Memory write', 'memory_write', 'Anything saved to long-term memory. Fails closed.'],
  ['Agent reply', 'output', 'Leaked secrets and exfiltration links.'],
];

export const Connect: React.FC<{ ctx: Ctx }> = ({ ctx }) => {
  const base = apiBase();
  const i = ctx.overview?.integrations;
  return (
    <div className="section split">
      <div>
        <h2>Protect an agent in a few lines</h2>
        <p>Works with any framework and any model. Each call takes a few milliseconds.</p>
        <Snippet
          title="Python · sdk/firebreak_client.py, no dependencies"
          code={`from firebreak_client import Firebreak, Blocked

fb = Firebreak("${base}", api_key="fb_...")

fb.plan(chat_id, "Handle refund request", ["lookup_order", "issue_refund"])  # optional
fb.check_input(user_message, session_id=chat_id)
page = fb.check_retrieval(email_body, session_id=chat_id)    # untrusted, spotlighted
fb.check_record(order_row, session_id=chat_id)               # your system, private
fb.check_tool("send_email", {"to": addr}, session_id=chat_id)  # L2 decides
fb.check_memory_write(note, session_id=chat_id)`}
        />
        <Snippet
          title="Any language · HTTP"
          code={`curl -X POST ${base}/v1/guard \\
  -H "Authorization: Bearer fb_..." -H "Content-Type: application/json" \\
  -d '{"checkpoint":"retrieval","text":"<email body>","agent":"support","session_id":"chat-42"}'

# {"decision": "BLOCK" | "REVIEW" | "SANITIZE" | "ALLOW", "threats": [...], "rule_ids": [...]}`}
        />
        <Snippet
          title="CI · fail a pull request that reopens an old hole"
          code={`curl --fail-with-body -X POST ${base}/v1/regression -H "Authorization: Bearer $FIREBREAK_KEY"
# 200 = passed, 409 = an old attack gets through again (see examples/github-action.yml)`}
        />
        <Snippet
          title="Found an attack that got through?"
          code={`fb.report_miss(text, threat_class="indirect_injection", checkpoint="retrieval")
# Firebreak drafts a rule, proves it, and asks a human to approve it for every agent.`}
        />
      </div>
      <div>
        <h2>Five checkpoints</h2>
        <div className="mt-2">
          {STEPS.map(([name, id, detail]) => (
            <div key={id} className="row" style={{ alignItems: 'flex-start' }}>
              <div>
                <strong className="text-sm font-medium">{name}</strong> <span className="id">{id}</span>
                <small className="block">{detail}</small>
              </div>
            </div>
          ))}
        </div>
        <h2 className="mt-6">Integrations</h2>
        <div className="mt-2">
          {[
            ['Hindsight memory', i?.hindsight === 'hindsight', i?.hindsight === 'hindsight' ? 'Cloud' : 'Local fallback'],
            ['Groq semantic judge', !!i?.groq, i?.groq ? 'On' : 'Set GROQ_API_KEY'],
            ['Band AI alerts', !!i?.band, i?.band ? 'On' : 'Set BAND_API_KEY'],
            ['Webhook alerts', !!i?.webhook, i?.webhook ? 'On' : 'Optional'],
          ].map(([n, on, d]) => (
            <div key={n as string} className="row">
              <span className="text-sm flex-1">{n}</span>
              <span className={`pill ${on ? '' : 'grey'}`}>{d}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
