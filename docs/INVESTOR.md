# Firebreak investor brief

## Thesis

Support agents can recommend refunds and invoke tools. A mistaken or manipulated action can move money. Firebreak aims to give engineering teams a self-hosted enforcement point for Stripe refunds, with credentials held outside the agent runtime.

A trusted backend issues charge-specific grants. The gateway validates scope and expiry, enforces cumulative budgets with atomic reservations, records decisions and uses durable idempotency. Provider uncertainty requires reconciliation. Deployment must remove direct agent access to Stripe credentials for the boundary to hold.

## Initial buyer and offer

Target B2B software and commerce teams already piloting support agents with refund access. The likely champion is the support engineering lead, with security and payments owners reviewing deployment. Qualify whether the team controls its refund execution path and has enough volume to justify integration.

Offer a 30-day paid design-partner pilot at $2,500 for one Stripe refund workflow. Price is a hypothesis. Scope integration support, test cases and a final decision review. No signed customers, revenue or production outcomes are claimed here.

## Business model

Proposed annual subscription for self-hosted software and support after the pilot. Test $18,000 per year per deployment as an initial price hypothesis. Charge separately for additional workflows only after evidence of value. Self-hosting may reduce data exposure while increasing deployment and support costs.

Illustrative bottom-up scenario, not a market estimate or forecast

| Input | Assumption |
| --- | --- |
| Qualified accounts reached annually | 200 |
| Paid pilot conversion | 10% |
| Pilot to annual conversion | 40% |
| Annual contract value | $18,000 |
| New annual contracts | 8 |
| New annual recurring revenue | $144,000 |
| Pilot receipts | $50,000 |

The scenario assumes 20 paid pilots and eight annual conversions. Pilot receipts are one-time and exclude any credit against annual contracts. Validate account availability, sales cycle and implementation effort before extrapolating. No retention or expansion assumptions are included.

## Competition and risks

[Auth0](https://auth0.com/blog/auth0-for-ai-agents-generally-available/) and [Permit](https://agent.security/) cover adjacent identity and authorization needs. Stripe supplies [refund APIs](https://docs.stripe.com/api/refunds/create) and [idempotency](https://docs.stripe.com/api/idempotent_requests). Internal services are a serious alternative. Our proposed differentiation is a ready-to-integrate refund workflow with charge-bound grants, cumulative accounting and evidence for reviewers. This is a hypothesis requiring customer comparison.

The biggest risks are bypass paths, incorrect grant issuance, inconsistent state after provider timeouts, integration friction and low willingness to pay for a narrow control. A general gateway or payment platform could absorb the feature. Avoid broad platform claims until repeatable adoption exists.

## Milestones

Recruit five qualified discovery interviews, then seek two paid pilots. For each pilot, agree on baseline integration time, legitimate refund completion, blocked unauthorized test cases and reconciliation behavior. Track support hours and buyer willingness to renew. Expand only if buyers pay and the integration is repeatable.

## Evidence

See [Evidence and assumptions](EVIDENCE.md) for research, practical guidance, vendor sources and limitations. Firebreak has no independently verified security efficacy claim in this brief.

## Founder pitch

Firebreak gives support teams a self-hosted way to let AI agents issue Stripe refunds within backend-approved limits, with credentials isolated and a local record of reservations, denials and receipts.

## Buyer economics

Illustrative assumptions for one buyer, in USD. These are inputs to test, not observed savings.

| Input | Assumption |
| --- | --- |
| Eligible refunds | 1,000 per month |
| Manual review time avoided | 3 minutes per eligible refund |
| Loaded reviewer cost | $40 per hour |
| Gross labor capacity | 1,000 × 3 / 60 × $40 = $2,000 per month |
| Annual subscription | $18,000 per year = $1,500 per month |
| One-time integration | 40 engineering hours × $100 = $4,000 |

At full realization the recurring surplus is $500 per month and simple payback on integration is eight months. First-year gross capacity is $24,000 against $22,000 in subscription and integration costs. At 75% realization, recurring savings equal subscription cost and integration never pays back from labor alone. Capacity only becomes cash savings if staffing or throughput changes. Excludes maintenance, infrastructure, residual reviews and incident losses. Measure those costs before quoting ROI.

At full realization the recurring break-even is 750 eligible refunds per month at three minutes and $40 per hour. First-year break-even including integration is approximately 917 per month. Pilot fees are excluded from this steady-state comparison. If the $2,500 pilot is incremental, first-year break-even rises to approximately 1,021 per month.

## Validation plan

1. Interview five qualified support engineering and payments owners. Ask for current volumes, review time, existing controls and ownership. Disconfirm the wedge if fewer than two have an active refund-agent project and a gap in existing controls.
2. Seek two $2,500 paid pilots for 30 days each. Establish baseline review time and an internal-build comparison before integration. Disconfirm near-term willingness to pay if neither qualified buyer accepts the offer.
3. Run a scoped test matrix for valid grants, mismatched charges, expiry, concurrent budget use, retries and provider timeouts. Require zero unauthorized executions in the tested cases and record false denials. Any unauthorized execution blocks production rollout.
4. Measure integration hours and realized review time against baseline. Reconsider pricing or scope if the buyer cannot reach break-even or prefers its existing stack. Seek a signed annual conversion after the review. Two failed conversions are a signal to revisit the buyer and workflow, not proof of a large market.

## What we can show a buyer today

The [local evidence](../ARCHITECTURE_COMPARISONS.md) includes an executable comparison where a UTC-day-only policy admits $480 across midnight while a $60 burst capacity admits $60. The same setting rejects half of a legitimate concentrated peak, which is why deployment starts with [trace sizing](SIZING.md). The self-hosted gateway, SDK, operations console and first-party pilot intake have local tests. Provider requests use a synthetic transport in testing. Customer adoption, provider sandbox behavior, protected volume and integration time remain unverified.

A standalone business depends on repeating this integration across customers with low marginal support cost. Measure pilot engineer hours, exception rates and how quickly customers can configure a policy without support. If every deployment requires a custom payment stack, sell the scoped integration as a service while testing whether a reusable control can emerge. Expansion candidates are cancellation credits and billing adjustments. Each needs its own authorization, receipt and failure semantics.
