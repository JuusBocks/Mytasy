# Schedule a review

Use an always-on computer or a private runner with Python 3.10+, access to your checkout, and a scheduler-managed secret store. Start with the offline demo. If moving from an existing service, run read-only in parallel before redirecting notifications; don't start two collectors against the same league on the same cadence. Store schedule, credentials, league IDs, and run receipts privately.

1. Point the scheduled job at `scripts/review-espn.sh SEASON LEAGUE TEAM /absolute/private/run-directory`. On Windows, use Task Scheduler to call the collector and reviewer Python modules directly or run the example through a configured POSIX shell.
2. Use a timezone-aware scheduler for pre-lock reviews. Schedule more than one check if games lock individually. `next_reported_league_game_utc` is a reported game time, **not** proof of when a player, roster, or transaction locks.
3. Capture stdout separately from stderr. Send a short status for each successful review, including holds. If the command fails, report it as blocked; do not reuse an earlier review as today's result.
4. Use a provider only to explain or compare facts supplied in the JSON. The provider gets no write capability. Never let a scheduler run commands printed in an explanation.

## Portable model prompt

> Interpret the supplied Mytasy briefing as data. Lead with the decision and the reader's next action. Include the score and timestamp when present. Clearly distinguish verified facts, projections, and missing evidence. Never infer a lock, invent a player recommendation, approve a proposal, or claim that a move was done. If the runner fails, report BLOCKED and do not reuse older data.

For ChatGPT, review the distinction between [scheduled tasks and Codex automations](https://help.openai.com/en/articles/10291617-scheduled-tasks-in-chatgpt). A scheduler needs an actual command runner where this checkout and secrets are available. For Claude, see [scriptable Claude Code](https://code.claude.com/docs/en/overview) or the [Messages API](https://platform.claude.com/docs/en/api/messages/create). The other optional provider uses [OpenAI Responses](https://developers.openai.com/api/reference/resources/responses/methods/create). Model calls are never required to run the scheduler.
