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

## Optional, scoped auto-approval

Default off. If implemented separately, ask explicitly for a named automation, account, allowed action types, guardrails, and end time. Keep trades, drops, paid actions, and new permissions out of the automatic policy. Allow revocation and send an audit for every run. A model, callback payload, or prior one-time approval can never expand these permissions.


## Duplicate receipts and add/drop safeguards

A completed or expired NBA card may receive another button tap or typed reply. Poll recently closed cards for a bounded period and return the saved outcome to the authenticated user, without executing again. Persist received update IDs so polling after a restart cannot cause repeat actions. An approved acquisition requiring a drop must bind both players and the verified acquisition mechanism. Use a separately validated atomic transaction or keep it manual; never drop a player as a first step of an uncertain two-action sequence. Recheck the incoming player's availability, outgoing ownership, daily cap, and locks immediately before the write; independently verify both roster legs afterward. Do not assume a waiver claim or a server's HTTP response is a completed pickup.
