# Telegram approvals: suggested rollout

Start with a dedicated private bot that receives one brief per scheduled run. Test delivery and denials with fictional moves first. The public Mytasy runner does **not** include live Telegram sends, callback hosting, roster writes, or standing auto-approval. Do not connect the demo to a real write adapter.

## Message layout

- **Hold:** what to do (nothing), snapshot time, score, and whether any evidence was missing.
- **Blocked:** what failed, whether a manual check is needed, and no approval buttons.
- **Recommendation only:** the exact proposed move if a trusted local system has verified it, the benefit, what could make it a bad choice, and the verified deadline. If the platform adapter cannot apply it, say to act manually and omit buttons.
- **Approval required** (with a separately validated execution adapter only): show the exact transaction, benefit, downsides, and expiry. Provide **Approve once** and **Deny** inline buttons, and send a verified result or a clear failure afterward.

## Private approval relay

Keep the bot token and user/chat allowlist in the deployment secret store, never Git. The relay receives [Telegram Bot API callback queries](https://core.telegram.org/bots/api#callbackquery); verify the webhook secret if using webhooks, the sender ID, the private chat ID, and the message ID. Treat callback data as untrusted. Put only a short opaque, single-use proposal ID in the button. The server stores the exact plan, its digest, original revision, deadline, permitted identities, and state. Deduplicate and record the decision atomically, answer the callback, and remove or disable its buttons.

Approval is not execution. Before applying anything, re-check account, roster revision, eligibility, ownership, cap, and actual lock; invalidate old proposals if any material fact changed. Denial closes the old proposal and can trigger a fresh **read-only** review. Show a materially different alternative with its own expiry and rationale, or report no better option. Cap retries and stop at lock. Expiration, timeout, authorization failure, unavailable adapter, and ambiguous write receipt must fail closed; do not retry an ambiguous write without verifying the platform state.

## Test the approval state machine offline

```sh
python3 -m mytasy.approval_demo
python3 -m unittest discover -s tests -p 'test_approval_gate.py'
```

The bundled `ApprovalGate` is an example of a persistent single-use approval boundary. It records the exact canonical plan digest and original private sender/chat/message identifiers in SQLite. An atomic database claim changes a pending card to processing exactly once; repeated, expired, denied, completed, unknown or wrong-message events cannot produce a second execution. A saved processing/uncertain state blocks new activity until reconciliation. The offline demo uses fictional IDs and a mocked provider; it sends no Telegram or ESPN requests. A delivery adapter must authenticate Telegram events before calling this gate, then validate the roster and deadline again before any write. Never use the simulated result to establish a successful live transaction.

## Optional, scoped auto-approval

Default off. If implemented separately, ask explicitly for a named automation, account, allowed action types, guardrails, and end time. Keep trades, drops, paid actions, and new permissions out of the automatic policy. Allow revocation and send an audit for every run. A model, callback payload, or prior one-time approval can never expand these permissions.


## Duplicate receipts and add/drop safeguards

A completed or expired NBA card may receive another button tap or typed reply. Poll recently closed cards for a bounded period and return the saved outcome to the authenticated user, without executing again. Persist received update IDs so polling after a restart cannot cause repeat actions. An approved acquisition requiring a drop must bind both players and the verified acquisition mechanism. Use a separately validated atomic transaction or keep it manual; never drop a player as a first step of an uncertain two-action sequence. Recheck the incoming player's availability, outgoing ownership, daily cap, and locks immediately before the write; independently verify both roster legs afterward. Do not assume a waiver claim or a server's HTTP response is a completed pickup.

## ESPN acquisition API integration reference

The public client currently describes an immediate FREEAGENT add/drop as one combined request, with the ADD and DROP items in the same payload. The read-only `mytasy.freeagent_contract.preview()` shows the minimal request structure without an authenticated member ID; it never sends HTTP. `mytasy.acquisition_executor.execute_claim()` is an injectable reference boundary for a separately validated private deployment. It reserves a transport call durably, revalidates the exact pair, daily cap, source evidence and original expiry, then accepts only complete independent roster/counter/FAAB readback as success. A timeout or partial result remains uncertain and blocks further actions. A new proposal requires a new exact approval. Passing a mock or successful HTTP status is not evidence of an actual live acquisition.

- Source: [current public ESPN basketball client bundle](https://cdn1.espn.net/kona/39d8c12d1154-1.538/_next/static/commons/main-2527664404540a8c9d5c.js); SHA-256 `0df291887dc2aef3c3f6a331bbfeeac4d0b57900e51bb31a448567194de35711`.
- ESPN official [add free agents](https://support.espn.com/hc/en-us/articles/360029528351-Adding-Free-Agents) and [lineup/roster lock timing](https://support.espn.com/hc/en-us/articles/360055424451-Lineup-and-Roster-Lock-Times) describe the user-visible behavior, not an officially supported write API. The implementation can change; validate the current contract and first individually approved live transaction before trusting an adapter.
- Per-scoring-period cap: `mytasy.acquisition_cap` distinguishes daily and weekly limits, deduplicates exact executed acquisition events and verifies history against the platform counter. Missing history or unresolved acquisitions hold.

Private deployment pattern: an existing scheduled research run saves a fresh exact plan; a trusted reviewer corroborates current official player availability and sets an explicit local reply deadline; a private bot authenticates sender/chat/original card, atomically claims only a pending approval; a private authenticated API adapter verifies conditions and sends one combined request; readback confirms both players, the single acquisition charge and unchanged fantasy budget; final receipt and audit are saved. Do not publish your bot credentials, private policy, league data, or real account IDs. No live transport is wired into the public command runner.
