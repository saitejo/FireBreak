import React, { useState } from 'react';
import { Plug, Copy, Check } from 'lucide-react';
import { apiBase } from '../api';
import type { Overview } from '../types';
import { Card } from './ui';

const Snippet: React.FC<{ title: string; code: string }> = ({ title, code }) => {
  const [copied, setCopied] = useState(false);
  return (
    <div>
      <div className="flex items-center justify-between mb-1">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">{title}</span>
        <button
          type="button"
          onClick={() => {
            navigator.clipboard.writeText(code);
            setCopied(true);
            setTimeout(() => setCopied(false), 1200);
          }}
          className="text-slate-400 hover:text-slate-200 cursor-pointer"
          aria-label="Copy"
        >
          {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
        </button>
      </div>
      <pre className="rounded-lg border border-slate-800 bg-[#0a0c10] p-3 text-[11px] leading-relaxed text-slate-300 overflow-x-auto">{code}</pre>
    </div>
  );
};

const Dot: React.FC<{ on: boolean; label: string; detail: string }> = ({ on, label, detail }) => (
  <div className="flex items-center gap-2 rounded-lg border border-slate-800 bg-[#11151e] px-3 py-2">
    <span className={`h-2 w-2 rounded-full ${on ? 'bg-emerald-400' : 'bg-slate-600'}`} />
    <span className="text-xs text-slate-200">{label}</span>
    <span className="ml-auto text-[11px] text-slate-500">{detail}</span>
  </div>
);

export const Connect: React.FC<{ overview: Overview | null }> = ({ overview }) => {
  const base = apiBase();
  const i = overview?.integrations;
  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <div className="lg:col-span-8 flex flex-col gap-4">
        <Card
          title="Protect your agent in three lines"
          icon={<Plug className="h-3.5 w-3.5 text-indigo-300" />}
          subtitle="Call Firebreak before the model reads anything, before every tool call, and before every memory write. Works with any framework or model."
        >
          <div className="space-y-4">
            <Snippet
              title="Python (sdk/firebreak_client.py, no dependencies)"
              code={`from firebreak_client import Firebreak, Blocked

fb = Firebreak("${base}", api_key="fb_...")

fb.check_input(user_message, session_id=chat_id)            # jailbreaks, multi-turn escalation
page = fb.check_retrieval(web_page, session_id=chat_id)     # hidden instructions in data
fb.check_tool("send_email", {"to": addr}, session_id=chat_id)  # tainted or unauthorized tool use
fb.check_memory_write(note, session_id=chat_id)             # memory poisoning`}
            />
            <Snippet
              title="Any language (HTTP)"
              code={`curl -X POST ${base}/v1/guard \\
  -H "Authorization: Bearer fb_..." -H "Content-Type: application/json" \\
  -d '{"checkpoint": "retrieval", "text": "<email body>", "agent": "support", "session_id": "chat-42"}'

# → {"decision": "BLOCK" | "REVIEW" | "SANITIZE" | "ALLOW", "threats": [...], "rule_ids": [...], "latency_ms": 1.4}`}
            />
            <Snippet
              title="CI: fail a pull request that reopens an old hole"
              code={`curl --fail-with-body -X POST ${base}/v1/regression -H "Authorization: Bearer $FIREBREAK_KEY"
# or: python -m backend.cli regress --url ${base} --key $FIREBREAK_KEY   (see examples/github-action.yml)`}
            />
            <Snippet
              title="Found an attack that got through? Teach Firebreak"
              code={`fb.report_miss(text, threat_class="indirect_injection", checkpoint="retrieval")
# Firebreak proposes a rule, proves it in the regression gate, and asks a human to approve it.`}
            />
          </div>
        </Card>
      </div>
      <div className="lg:col-span-4 flex flex-col gap-4">
        <Card title="Integrations">
          <div className="space-y-2">
            <Dot on={i?.hindsight === 'hindsight'} label="Hindsight memory" detail={i?.hindsight === 'hindsight' ? 'Cloud' : 'Local fallback'} />
            <Dot on={!!i?.groq} label="Groq semantic judge" detail={i?.groq ? 'On' : 'Set GROQ_API_KEY'} />
            <Dot on={!!i?.band} label="Band AI alerts" detail={i?.band ? 'On' : 'Set BAND_API_KEY + BAND_ROOM_ID'} />
            <Dot on={!!i?.webhook} label="Webhook alerts" detail={i?.webhook ? 'On' : 'Optional'} />
          </div>
        </Card>
        <Card title="Checkpoints">
          <ul className="space-y-1.5 text-[11px] text-slate-300">
            <li><b className="text-slate-100">input</b> · user message before the model sees it</li>
            <li><b className="text-slate-100">retrieval</b> · documents, emails, web pages, tool results</li>
            <li><b className="text-slate-100">tool_call</b> · tool name + arguments before execution</li>
            <li><b className="text-slate-100">memory_write</b> · anything saved to long-term memory</li>
            <li><b className="text-slate-100">output</b> · the agent's reply (leaks, exfiltration links)</li>
          </ul>
          <p className="mt-3 text-[11px] text-slate-500">
            Decisions: <b>ALLOW</b>, <b>SANITIZE</b> (pass the spotlighted text), <b>REVIEW</b> (hold for a human), <b>BLOCK</b>. Tool calls and memory writes fail closed.
          </p>
        </Card>
      </div>
    </div>
  );
};
