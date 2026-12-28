# Mytasy setup and walkthrough

Mytasy is the portable, read-only research layer. Run it on an always-on local computer; no paid AI provider is required for the analysis. The production-style approval workflow described below is a separate deployment layer, not a roster-write client shipped by this repository.

## 1. Verify the offline demo

Requires Python 3.10+ and Git. Clone the repository, then from its root:

```sh
python3 -m mytasy --demo --pretty
python3 -m mytasy --demo --format report --pretty
python3 -m mytasy.approval_demo
python3 -m unittest discover -s tests
```

Both demos are entirely fictional. The approval simulation shows one claimed move and a no-op repeat after restarting the ledger. The anonymous summary shows the score (20–21), recommendation state, next reported game time, acquisition activity (your 2 adds vs opponent's 8), and remaining acquisition allowance. The detailed fictional report shows actual sample add/drop events, projected player value, schedule context and possible motives. Neither command performs a live action. For actual leagues, the detailed report contains private league information: keep it local.

### What the report means

| Section | Purpose |
| --- | --- |
| Current roster/score | Match today's scoring period, opponents, eligibility and actual game times. |
| IR and bench | Identify healthy, scheduled players sitting in inactive slots and legal no-drop opportunities. |
| Projections | Estimate points using league scoring, minutes, role and recent performance; compare legal lineups and acquisitions with holding. |
| Acquisition activity | Review up to seven days of executed league-visible pickups and drops; compare seasonal adds and available capacity. |
| Peer motives | Infer streaming, injury replacement or opportunity based on current information, never claim to know a manager's intent. |
| Market candidates | Identify a specific available add and any necessary drop; compare usable games, projection, future cost and uncertainty. |
| Evidence gaps | Show partial data or stale information; no fabricated recommendations or automatic actions. |

Default JSON is compact to reduce repeated scheduler output. `--pretty` displays the same data in human-readable formatting. The optional `mytasy.evidence_delta` helper can losslessly compress repeated JSON against an exact verified baseline; it does not automatically skip a review or action, and refuses a mismatched baseline digest.

## 2. Connect your own ESPN league

Use the existing unofficial authenticated ESPN read endpoint. Keep your own session credentials in a private local scheduler secret store. The collector accepts `ESPN_S2` and `ESPN_SWID` environment variables, or mounted private secret files where supported. Never paste them into prompts, commits, screenshots, or shared reports. Do not access another manager's credentials.

Use your own season, league ID and team ID; obtain identifiers from your ESPN Fantasy league/account UI. Do not reuse the fictional demo values in live setup.

```sh
./scripts/review-espn.sh SEASON LEAGUE TEAM /absolute/private/run-directory
```

The script reads fresh evidence and prints the anonymous brief. To inspect a private full snapshot, invoke the collector from its root with the same own-account configuration and redirect stdout to a restricted local file:

```sh
umask 077
python3 -m mytasy.collector --season SEASON --league LEAGUE --team TEAM > /absolute/private/run-directory/snapshot.json
python3 -m mytasy --snapshot /absolute/private/run-directory/snapshot.json --format report --pretty
```

If ESPN returns an authorization or freshness error, stop and refresh the session via the legitimate sign-in flow. A cached report does not establish today's availability. The collector bounds additional competitor-history probes; partial coverage does not imply zero transactions.

## 3. Configure matchday research

Use your machine's scheduler (launchd, Task Scheduler, cron, or a scheduled Codex task). Pick review times relative to your league's earliest roster/transaction locks and the later individual player locks, not a fixed evening time alone. The full workflow is:

1. Retrieve current teams, player status, schedule, rules, acquisition budget, league-visible transactions and waiver market.
2. Run deterministic local projections and lineup/market optimization; compare each candidate to holding.
3. Corroborate material injury, minutes and role changes with current [official NBA injury reports](https://www.nba.com/players/injury-report) and credible team sources. The standalone collector does not independently parse injury-report PDFs.
4. Review rival pickups and their timing. Distinguish a confirmed add/drop from an inferred motive. Never copy a rival just because they added somebody.
5. Send a clear recommendation or a hold/blocker. Research acquisitions independently of lineup-only changes, because a single pending approval can cause a time-sensitive pickup to disappear.
6. Record dated evidence and review outcome in a private append-only audit log.

The deterministic steps do not require Codex. If using Codex to corroborate evidence or explain decisions, its model activity is metered separately from local Python and network calls. Compact output does not prove a particular bill saving. Do not suppress late injury or lock reviews just to reduce usage.

## 4. Optional Telegram approval and execution layer

The public repository intentionally does **not** send Telegram messages or mutate any fantasy roster. [Telegram approval design](telegram-approvals.md) describes an independently deployed local worker. To implement the full experience in a private deployment:

- Create your own dedicated private bot using the official Telegram Bot API; keep secrets outside all Git repositories. Pair one authorized private chat. Test with fictional requests first.
- Store an immutable, unique proposal ID and exact league/season/team, player/slot or incoming/outgoing pair, acquisition budget, expiry and plan digest. A recommendation is not an approval.
- A pending card presents the actual action, evidence, upside, downside, deadline and Approve/Deny choices. The relay validates the original bot/chat/message and identity, accepts a decision only once, and closes expired or denied proposals.
- After approval, a **separately verified** platform adapter re-reads live roster, lock, eligibility, availability, capacity and ownership. Execute only the exact approved action. An atomic add/drop must be supported before allowing a drop; do not drop first and hope the add succeeds.
- Independently read the platform back and report confirmed, unchanged or uncertain. A duplicate reply acknowledges the original result; it never executes again. If the result is uncertain, reconcile the saved roster; never blindly retry.
- Keep all execution credentials, account-specific settings, league data, audit workbooks and transaction records private. The public project includes a pure request preview and injectable single-use approval/execution reference, not a connected live write adapter. Live acquisitions, lineup moves and UEFA changes require a separately authenticated and validated implementation.

Example of a fictional approval receipt:

```text
NBA FANTASY · APPROVAL NEEDED
Add Player A; drop Player B.
Estimated matchup gain: +22 points, not guaranteed.
Reply by the verified lock: APPROVE 12345678 or DENY 12345678.

NBA FANTASY · LINEUP CONFIRMED
The separate adapter verified the approved transaction in ESPN.
Card 12345678. A repeat approval returns this result; no new write.
```

This is an illustrative message format, not a live bot or transaction.
