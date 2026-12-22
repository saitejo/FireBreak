# Evidence and assumptions

## Research

- [AgentDojo, NeurIPS 2024](https://arxiv.org/abs/2406.13352) evaluates agents using untrusted tool data. Its initial benchmark includes 97 tasks and 629 security test cases. The paper reports failures even on benign tasks and attacks that break some defenses. This supports testing authorization separately from model behavior. It does not establish Firebreak effectiveness or market demand.
- [The Task Shield](https://arxiv.org/abs/2412.16682) studies task alignment as a defense and reports results on AgentDojo. Model-based alignment checks may complement deterministic controls. Results depend on benchmark and model settings.
- [OWASP AI Agent and MCP Security](https://owasp.github.io/DevSecOpsGuideline/2-Process/2-2-Develop/2-2-5-AI-Agent-and-MCP-Security/) recommends least privilege and reviewable permissions. This is practitioner guidance, not a certification or proof of security.

## Integration realities

[Stripe refund creation](https://docs.stripe.com/api/refunds/create) accepts a charge or payment intent and optional amount. [Stripe idempotency](https://docs.stripe.com/api/idempotent_requests) supports retrying requests with the same key and parameters. Provider idempotency alone cannot enforce a cumulative authorization budget across distinct keys. Firebreak must reserve budget atomically and reconcile uncertain provider outcomes. Stripe key retention is finite, so local durable records matter.

[Auth0 for AI Agents](https://auth0.com/blog/auth0-for-ai-agents-generally-available/) offers token management and human approvals. [Permit MCP Gateway](https://agent.security/) advertises per-tool authorization and audit logs. These vendor descriptions show adjacent competition. They do not establish feature gaps or comparative superiority. A team can also build a narrow refund service with its existing authorization stack. Validate whether integration time and financial controls justify a separate purchase.

## Memory decision

[Hindsight retain](https://docs.hindsight.ai/cloud/retain/) and [recall](https://docs.hindsight.ai/cloud/recall/) describe memory extraction and retrieval. [Hindsight Memory Defense](https://docs.hindsight.ai/enterprise/security/overview/) describes screening new retains, with a policy enabled per bank and no retrospective rescanning. These are vendor claims. Memory can support context and investigation, but retrieved content is not an authorization grant. Remote memory adds another data processor and availability dependency. Keep it off the refund execution path. A future optional integration would need retention controls, tenant isolation and explicit consent for data transfer.

## Practitioner signals

A [discussion of tool-call authorization](https://www.reddit.com/r/LLMDevs/comments/1wh7tz7/how_are_you_handling_authorization_for_tool_calls/) asks how user identity travels through agent tools. A [discussion of human approval](https://www.reddit.com/r/AI_Agents/comments/1yaz8py/where_do_you_draw_the_line_between_what_your/) raises review fatigue. These are self-selected anecdotes, not evidence of willingness to pay or representative prevalence.

## What to validate

Test a trusted backend grant against mismatched charges, expired grants, concurrent requests, duplicate retries and ambiguous provider responses. Measure approved task completion and false denials alongside unauthorized execution. Verify the agent cannot reach Stripe with an alternative credential. The gateway cannot protect bypass paths or correct a backend that issues overly broad grants.

## Competitive teardown

Source review 21 December 2026. Capabilities below are vendor or project descriptions, not hands-on comparative tests. Product details can change.

| Alternative | Overlap and advantage | Firebreak hypothesis and unknown |
| --- | --- | --- |
| [Stripe AI tools](https://github.com/stripe/ai/blob/main/tools/README.md) | Stripe's toolkit integrates payment actions into agents. The older agent-toolkit packages are deprecated. Native integration and existing payment relationships are strong advantages. | Add charge-specific grants and atomic cumulative accounting around execution. Verify current tool configuration and whether Stripe supplies equivalent controls before claiming a gap. |
| [Stripe restricted keys](https://docs.stripe.com/keys/restricted-api-keys) | Limit API permissions for a key. A customer can pair restricted credentials with its own refund service. | Key permissions alone do not express our proposed per-grant budget ledger. A custom service may be cheaper and already satisfy the buyer. |
| [AWS AgentCore Policy](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy.html) | Evaluates Cedar policies on tool calls through the gateway, including conditions on request attributes and session-scoped temporal rules. AWS customers can reuse an established control plane. | Offer refund-specific state and reconciliation as a ready-made integration. Test whether AgentCore plus a custom handler is sufficient. Session history is a meaningful overlap. Verify atomic accounting across sessions and provider reconciliation in a working comparison. |
| [Agentgateway](https://github.com/agentgateway/agentgateway) | Open-source proxy with authentication, RBAC, rate limiting and telemetry. Strong option for teams operating their own gateway. | Position as a refund handler that can sit behind a gateway. General rate limiting and an authorization budget have different units. Verify implementation options and operational costs. |
| [Auth0](https://auth0.com/blog/auth0-for-ai-agents-generally-available/) and [Permit](https://agent.security/) | Identity, token handling, approvals or tool authorization overlap. Existing procurement and policy investments may win. | Integrate with identity providers where useful. Demonstrate a lower time to safe deployment and better refund reconciliation before claiming differentiation. |

## Research and field evidence

[CaMeL, 2025](https://arxiv.org/abs/2503.18813) separates trusted control flow from untrusted data and uses capabilities to constrain data flows. Its reported AgentDojo result is specific to its evaluation and assumptions. Firebreak uses a narrower application authorization boundary and makes no claim to implement CaMeL or inherit its guarantees.

[Moffatt v. Air Canada, 14 February 2024](https://www.canlii.org/en/bc/bccrt/doc/2024/2024bccrt149/2024bccrt149.html) concerned inaccurate chatbot advice about a bereavement fare. The tribunal found negligent misrepresentation. The [contemporary reporting](https://globalnews.ca/news/10297307/air-canada-chatbot-error-bc-ruling/) describes the refund dispute. This is an example of customer-facing accountability. It involved advice, and does not demonstrate an autonomous payment execution failure or demand for this gateway.

Open questions include how often support agents execute refunds today, whether backend teams already enforce equivalent limits, which buyer owns the budget, what integration effort is acceptable, and how many exceptions require human review. Interview evidence and paid pilots must answer these questions.

## Firecrawl literature audit

On 21 December 2026, three relevance searches in Firecrawl Research returned 25 records each, 73 distinct arXiv IDs after deduplication. The [discovery register](research-index.json) retains IDs, titles, dates, ranks and passage availability. Query numbers in its rank pairs correspond to the following searches.

1. AI agent authorization spending limits payments budgets capabilities transaction intent runtime enforcement
2. Secure LLM agents tool authorization information flow reference monitor plan control policies capability delegation
3. Agent safety benchmark realistic tool use financial transactions refunds policy compliance utility

Eight papers were selected for direct relevance to action binding, financial ambiguity, scheduling and account-level limits. Seven returned indexed passages. One returned metadata only. The remaining 65 records are discovery leads. This is a targeted literature review, with retrieval and selection bias. No comprehensive coverage, peer review or independent replication is implied. The passage API did not return version identifiers. Links below use the arXiv records, with version 1 where independently confirmed. None of the studies tested Firebreak.

| Evidence read | Decision or limit |
| --- | --- |
| [The Irreversibility Budget, v1](https://arxiv.org/abs/2609.00275v1), fleet admission and liveness discussion | Per-agent permission can coexist with aggregate overspend. Share the daily and outstanding counters across principals. Monetary exposure is a narrow special case. We do not implement the paper’s full risk framework. |
| [FinalityBench, v1](https://arxiv.org/abs/2609.04706v1), delayed evidence and excess-loss definition | Distinguish reservation, receipt and settlement. Test a lost response and database failure following provider acceptance. A receipt cannot prove a final bank credit. |
| [Approve What, Exactly?, v1](https://arxiv.org/abs/2610.21063v1), trusted rendering and binding comparison | Keep the grant issuer independent from model text. Match the stored charge to a provider record. A spending ceiling is weaker than human approval for an exact economic effect. |
| [DelegateGuard, v1](https://arxiv.org/abs/2610.16005v1), runtime monitor and delegation discussion | Keep agent identity out of the request body and omit grant delegation from the API. A trusted backend is still required to issue a correct grant. |
| [Before the Tool Call](https://arxiv.org/abs/2603.20953), pre-action policy design | Deterministic pre-action authorization has prior art. A durable refund operation and recovery process are the narrower product hypothesis. |
| [Agent Money Benchmark, v1](https://arxiv.org/abs/2611.28610v1), repeated-payment tasks | Test replay after a restart. A fresh request ID for the same business intent still requires upstream deduplication. |
| [Agentic Commerce Bench, v1](https://arxiv.org/abs/2609.35886v1), request-level and history-level signals | Add a continuous rate limit over a series of locally valid requests. A policy-compliant payment can still be commercially unwise. |
| [FinVault](https://arxiv.org/abs/2601.07853), abstract only | Candidate for later evaluation of mutable financial state. No benchmark number or implementation claim is drawn from it. |

The mathematical controls draw on [RFC 3290's traffic envelope](https://www.rfc-editor.org/rfc/rfc3290.html#appendix-A) and [Little's queueing formula](https://doi.org/10.1287/opre.9.3.383). The [derivation](ARCHITECTURE.md) uses cents instead of packet counts. The potentially useful contribution here is a reproducible method to size limits and test a deployment's residual exposure. The literature does not establish novelty or willingness to pay.

## General tool authorization alternatives

Source review 21 December 2026. Published prices are vendor-listed and may change. They cover different units and cannot be compared directly with a full deployment subscription.

- [OPA documentation](https://www.openpolicyagent.org/docs) describes a general-purpose policy engine that separates decision-making from enforcement. A customer can build execution and durable accounting around it.
- [Amazon Verified Permissions pricing](https://aws.amazon.com/verified-permissions/pricing/) lists $0.000005 per single authorization request and $0.00004 per policy-management request. Application integration and infrastructure are additional costs.
- [Permit MCP Gateway pricing](https://www.permit.io/mcp-gateway/pricing) lists Community at $0, Pro starting at $25 per month and custom Enterprise pricing. It advertises authorization, logging and other gateway capabilities. Feature and deployment comparisons require a hands-on evaluation.
- [AWS AgentCore Policy](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy.html) describes tool-call policy evaluation and session-scoped temporal policies. A policy engine plus customer code is a serious alternative to Firebreak.

Firebreak's proposed advantage is a packaged execution path for run-bound, exact-argument grants and customer handlers. The gateway records its own decisions and transitions. It cannot observe calls that bypass it or validate every downstream effect. Measure implementation and support effort against the alternatives before asserting differentiation.

## Scope of general enforcement

[OWASP Excessive Agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/) motivates minimizing available capabilities and requiring independent authorization of impactful operations. [MCP security guidance](https://modelcontextprotocol.io/specification/latest/basic/security_best_practices) describes risks of passing caller tokens through to downstream services. Firebreak separates handler credentials from agent credentials. This is a custom HTTP protocol. No native MCP compatibility, standards certification or independent assurance follows from these design choices.

## Retry and duplicate-effect review

The [intent design](INTENTS.md) connects a partial paper read, an engineering article and a practitioner report to distinct tests. Firecrawl located [AWS guidance on idempotent retries](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/) and [an agent-specific discussion of occurrence scope](https://www.reddit.com/r/AI_Agents/comments/1uldys5/agent_idempotency_keys_should_identify_the/). The latter informed an example, with no inference about prevalence. A targeted Firecrawl retrieval of the first five pages of [Lee et al.'s RIFL paper](https://web.stanford.edu/~ouster/cgi-bin/papers/rifl.pdf) highlighted the requirement to durably associate an effect and its completion record. Firebreak and arbitrary remote tools do not share such a transaction. The resulting claim is restricted to local admission. The work does not establish novelty over the literature.
