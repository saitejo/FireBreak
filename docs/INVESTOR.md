# Firebreak investor brief

## Pitch

Firebreak gives support engineering teams a self-hosted gateway for authorizing AI tool actions against backend-approved, run-specific grants.

## Initial wedge

Target teams building support agents that read customer records, send messages, edit tickets or share files. The engineering lead is the proposed champion, with security and data owners reviewing the deployment. Qualify teams that control the execution path and have a current authorization or review problem. Refunds remain an optional specialized Stripe integration.

A trusted backend approves exact tool arguments and issues an expiring grant bound to an agent and run. The gateway checks the binding and call count, reserves the invocation and calls the configured customer HTTPS handler with isolated credentials. Request IDs support replay handling. Unknown outcomes require reconciliation. The action ledger records decisions and status transitions. Deployment must prevent agents from bypassing the gateway. The system cannot establish whether a trusted issuer made a good decision or guarantee immunity to prompt injection.

## Offer and business model

Propose a $2,500 paid, 30-day design-partner pilot for one support workflow. Include one handler integration, a threat and bypass review, a test matrix and a final outcome review. The proposed annual subscription is $18,000 per deployment with support. Both prices are hypotheses. Additional workflows require evidence of value and explicit scope. Self-hosting puts deployment, credential management and upgrades partly on the buyer.

No signed customers, revenue, production results or market-size estimates are claimed. An illustrative acquisition scenario assumes 200 qualified accounts reached per year, 10% converting to paid pilots and 40% of pilots converting to annual contracts. That yields 20 pilots, $50,000 one-time pilot receipts and eight annual contracts at $18,000 each, or $144,000 new ARR. This excludes sales costs, churn, discounts and pilot credits. Validate account availability and sales cycle before extrapolating.

## Buyer economics

Illustrative assumptions for one team in USD. Measure eligible cases and time saved in a pilot.

| Input | Assumption |
| --- | --- |
| Eligible reviewed cases | 3,000 per month |
| Review time potentially avoided | 2 minutes per case |
| Loaded reviewer cost | $60 per hour |
| Realized share of potential capacity | 60% |
| Realized monthly capacity | 3,000 × 2 / 60 × $60 × 0.60 = $3,600 |
| Subscription and operating effort | $1,500 + $400 per month |
| Integration | 60 engineering hours × $100 = $6,000 |

The illustrative recurring surplus is $1,700 per month and simple integration payback is 3.53 months. First-year break-even including integration is 2,000 eligible cases per month at $1.20 realized capacity per case. If the $2,500 pilot is incremental, first-year break-even rises to 2,174 cases per month. Capacity becomes cash savings only when staffing or throughput changes. The estimate excludes incident losses and residual review costs beyond the realization adjustment.

Build versus buy matters. Assume an internal implementation takes 160 hours at $100 and 8 maintenance hours per month at $100. First-year cost is $25,600. Firebreak costs $28,800 in year one including subscription, integration and $400 monthly operations, before pilot fees. If both deliver equal results, internal build wins by $3,200. A buyer needs evidence of faster deployment, lower maintenance or better controls to justify the premium. Obtain a real internal estimate and compare scope and support obligations.

## Competition

[OPA](https://www.openpolicyagent.org/docs) is an open-source policy engine that separates decisions from enforcement. A team can implement its own grant ledger and handler execution around it. [Amazon Verified Permissions](https://aws.amazon.com/verified-permissions/pricing/) lists $0.000005 per single authorization request and $0.00004 per policy-management request. These prices exclude the surrounding application and infrastructure. [Permit MCP Gateway](https://www.permit.io/mcp-gateway/pricing) lists a free community plan and Pro starting at $25 per month, with enterprise pricing custom. Its authorization and logging features overlap with Firebreak. [AWS AgentCore Policy](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy.html) evaluates tool access and includes session-scoped temporal policies. A general gateway plus custom code may be sufficient.

Our proposed advantage is the integrated workflow of exact-argument grants, bounded execution, credential isolation and reconciliation. Compare against existing systems on implementation hours, operational burden and tested authorization cases. The price premium remains unproven.

## Validation and kill criteria

1. Interview five qualified support engineering and security owners. If fewer than two have an active agent workflow and an unresolved execution-control problem, revisit the wedge.
2. Offer two paid pilots. If neither buyer accepts $2,500, reconsider willingness to pay. Baseline existing controls, review time and internal build cost.
3. Test mismatched arguments, expired grants, concurrent calls, duplicate requests, handler timeouts and bypass paths. Any unauthorized execution in the tested boundary blocks rollout.
4. Measure integration hours, review time, false denials and reconciliation effort. Seek annual conversion after the pilot. If neither pilot converts or existing controls meet needs at lower cost, reject the current offer and investigate the cause before expanding.

See [Evidence](EVIDENCE.md) for source limitations and [Tool integration](TOOLS.md) for the handler contract.
