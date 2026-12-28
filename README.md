# Mytasy

A read-only fantasy basketball review runner for ESPN head-to-head points leagues. Mytasy gathers the evidence, runs the same check every time, and gives your scheduler a decision it can summarize. It never changes a roster.

## Try a review in 30 seconds

Requires Python 3.10+; the core uses only the standard library. No account, API key, subscription, or network is needed for the demo.

```sh
python3 -m mytasy --demo --pretty
python3 -m mytasy --demo --format report --pretty
python3 -m mytasy.approval_demo
python3 -m unittest discover -s tests
```

The fictional review demo reports a 20–21 matchup and an advisory recommendation without making a move. The offline approval demo verifies a single-use approval and a harmless repeat after restart. New peer acquisition research shows anonymous activity counts in the default brief; the opt-in private report includes recent executed pickup/drop context, projected minutes/points and clearly marked possible motives. The daily acquisition-cap logic reconciles scoring-period counts with provider history. The NBA engine checks custom scoring, slot eligibility and locks, matchup schedule, roster capacity, and acquisition limits. It estimates player output from roles and recent stats and evaluates possible changes against holding. Simulation results are estimates, not calibrated predictions. When data is missing or stale, review the gaps rather than treating a hold as evidence that your team is fine.

## Run against your league

Set `ESPN_S2` and `ESPN_SWID` in a private scheduler secret store or use the collector's mounted secret files. Never paste credentials into an agent prompt. Supply your own ESPN season, league and team IDs. The unofficial ESPN read endpoint may change or reject requests; there is no roster write client wired into the public command runner. Optional pure request preview and single-use approval/execution reference are provided for separately validated private adapters.

```sh
./scripts/review-espn.sh SEASON LEAGUE TEAM /absolute/private/run-directory
```

The runner uses a temporary private snapshot and prints a compact, minimized JSON brief. Use `--pretty` for the same information in human-readable JSON. To inspect a privately saved snapshot in detail, run `python3 -m mytasy --snapshot /private/snapshot.json --format report`. A detailed report contains league information. Do not upload it or enable CI artifact retention for runs against real accounts.

## Schedule it with the tools you use

- **ChatGPT / Codex:** Run the same command from an automation with shell access to the connected checkout, or let a local scheduler run it and pass the brief to ChatGPT for summarization. Ordinary chat cannot assume access to your local repo or secret store.
- **Claude or another agent:** Hand the scheduler's JSON stdout to the model as data, not as permission to act. A local command runner, cron, launchd, Windows Task Scheduler, or a private CI runner works without any model.
- **Optional API summaries:** Run `python3 -m mytasy --snapshot /private/snapshot.json --explain-with openai --model MODEL_ID` or substitute `claude` and your model ID. Configure `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` separately. This sends only the brief, not raw roster or credentials. The brief still includes scores and timestamps; opt in only if you are comfortable sharing them and with provider API billing. If the provider fails, the core report still prints with an explanation status of unavailable. Model replies are text only and never control execution.

Start with the [full setup and feature walkthrough](docs/setup.md). See [scheduling examples and an agent prompt](docs/scheduling.md) and [a private Telegram approval design](docs/telegram-approvals.md). ESPN NBA is implemented; UEFA/UCL or other games need their own data and lock adapters. Live ESPN and provider calls are opt-in and are not required by the tests.

## Repository boundaries

Tracked: reusable code, fictional test cases, and integration docs. Not tracked: credentials, private league IDs, bot/chat IDs, account-specific configuration, workbooks, logs, snapshots, or output artifacts. Keep live configuration outside the public checkout. A model score, an advisory recommendation, an approval, and a verified platform write are four different things.
