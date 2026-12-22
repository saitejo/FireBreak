# AI Agent Security Competitor Research & Architectural Takeaways

**Date:** 2026-12-22  
**Goal:** Understand what the strongest current AI agent security products and research frameworks actually do under the hood, where every one of them still fails, and how Firebreak beats them as one complete end-to-end package.

---

## 1. Current Top Competitors & Research Frameworks

| Product / Framework | What It Actually Does Under the Hood | What It Does Well | Where It Still Breaks |
| :--- | :--- | :--- | :--- |
| **Lakera Guard (Check Point)** | Fast ML text classifiers on prompts, tool descriptions, and outputs via inline proxy/API. | Very low latency; strong at catching known direct jailbreaks and static PII. | Blind to multi-step attacks (e.g., Step 2 reads private data, Step 5 emails it out); cannot enforce hard budgets or stop an already-hijacked tool call. |
| **Meta LlamaFirewall** | Three modular scanners: **PromptGuard 2** (22M/86M DeBERTa input classifier), **AlignmentCheck** (audits agent reasoning trace against the *original* user goal), and **CodeShield** (Semgrep static check on generated code). | Great modular lifecycle view; **AlignmentCheck** catches indirect goal hijacking; **CodeShield** blocks insecure generated code. | Probabilistic LLM-as-auditor adds latency/cost and can be fooled by adaptive attacks; no crash-safe execution ledger; no control-vs-data isolation; no memory quarantine. |
| **Invariant Labs (Guardrails + MCP-Scan)** | Intercepts MCP client↔server traffic and evaluates stateful policies over tool call sequences and arguments. | Understands multi-step tool histories and MCP server rug pulls. | High developer burden (teams must hand-write stateful rules); doesn't save tokens on off-topic/jailbreak prompts before the LLM runs; doesn't block plain-text system prompt leaks. |
| **Pangea AI Guard & WitnessAI** | Inline AI firewall proxy with shadow discovery (`Observe → Control → Protect`), secret/PII detection, and format-preserving PII tokenization. | Easy drop-in enterprise rollout; catches shadow AI and masks sensitive data cleanly. | Lacks control-vs-data privilege separation and crash-safe execution budgets; text scanners still struggle with indirect prompt injections buried inside retrieved data. |
| **Cisco AI Defense (Robust Intelligence) / Aembit / Willow / Runlayer** | Identity-native MCP gateways, deny-by-default tool permissions, AI Bill of Materials (inventory of models/tools/MCP servers), and vetted tool catalogs. | Strong enterprise identity binding, credential management, and supply-chain inventory. | Heavy control plane focused on IAM/inventory rather than blocking off-topic token waste, indirect injection in retrieved content, or plain-text output leaks. |
| **Google DeepMind CaMeL & Microsoft FIDES** | **Architectural defense:** CaMeL splits planning (privileged LLM) from data reading (quarantined zero-tool LLM); FIDES propagates `trusted/untrusted` + `public/private` taint labels across tool outputs. | Turns indirect prompt injection from an LLM guessing game into a hard system boundary. | **Over-blocks normal workflows** (tainting an entire conversation breaks legitimate "read customer email → update ticket" flows); CaMeL doubles LLM token cost; neither solves crash-safe side-effect budgets, pre-LLM token waste, or persistent memory poisoning. |

---

## 2. Five Concrete Ideas We Take From Them — And Make Better

1. **From WitnessAI / Pangea → Shadow Auto-Discovery (`Observe → Approve → Enforce`):**
   Instead of forcing developers to hand-write rules, Firebreak runs as a 1-line drop-in proxy (`OPENAI_BASE_URL` / `ANTHROPIC_BASE_URL` + MCP endpoint), observes real traffic in shadow mode, auto-discovers tool schemas, domain topics, and sensitive data compartments, and proposes tight policies for 1-click approval (never silently auto-promoting attacker-poisoned inputs).
2. **From Meta LlamaFirewall → Pre-Taint Intent Alignment + Generated-Code Safety Check:**
   We lock the turn's intent from the user's *original* prompt before untrusted data enters the context, and flag/block any post-taint tool call that drifts away from the original user goal — without needing an expensive second LLM call by default — plus scan generated code outputs for dangerous patterns and leaked secrets.
3. **From CaMeL & FIDES → Field-Level Control-vs-Data Separation (Fixing Over-Blocking):**
   Instead of tainting an entire conversation (which breaks real customer-support and delivery apps), Firebreak separates **control arguments** (`recipient`, `url`, `amount`, `sql`, `command`) from **data arguments** (`note`, `summary`, `message_body`) and tracks taint at the **individual value/handle level**. Reading an untrusted customer email can still populate a support ticket summary — it just can *never* redirect a payment, change an email recipient, or leak private records read in another step.
4. **From Pangea / WitnessAI → Smart In-Place Redaction + System-Prompt Canary:**
   Instead of blindly failing benign answers when a sensitive token slips into text, Firebreak redacts leaked private values/secrets cleanly in place, while hard-blocking full system-prompt extraction attempts (catching Base64, hex, ROT13, homoglyphs, and reversed text).
5. **What NONE of Them Have → Full-Stack End-to-End Continuity:**
   - **Pre-LLM zero-token scope & injection filtering** (stops off-topic abuse like a food-delivery bot writing Python before spending a single upstream token),
   - **Pluggable open-weight model hook** invoked *only* when the fast local model is genuinely uncertain (keeps latency low and avoids multi-GB hard dependencies),
   - **Quarantined long-term memory promotion** with cryptographic session provenance,
   - **Crash-safe, double-spend-proof tool execution ledger** with tamper-evident cryptographic audit proofs underneath everything.
