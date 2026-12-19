# Contributing to Mudder

Thank you for looking. This page says what every change carries and how it moves; releases are described in
[docs/releasing.md](docs/releasing.md).

## Before you start
- Open an issue first for anything beyond a typo: What, Why, Done when, References (the issue forms ask for it).
  "Done when" is what the pull request is checked against.
- A security weakness never goes in a public issue: see [SECURITY.md](SECURITY.md).
- Everything posted here is public at once and cannot be withdrawn. Leave out names, addresses, hosts and anything
  from a live system.

## Every change
- Keeps the gate green: `uv run pytest -q && uv run mud help --audit && uv run mud canary && python tools/bom.py check`. The pre-commit hook in the hooks folder runs `mud help --audit` only (see its header to enable it).
- One issue, one branch, one pull request, with `Closes #N`.
- Adds a changelog fragment, `changelog.d/<issue>.<section>.md`, instead of editing `CHANGELOG.md`
  ([changelog.d/README.md](changelog.d/README.md)).
- Comes with tests that fail without it.
- Says what happened, why, and what to do next in every error a user can meet.
- Design decisions are discussed in the issue that proposes them; the closing comment states the decision.

## AI-assisted contributions
Welcome, when disclosed and understood by their author. Tick the AI-use level in the pull request template and add an
`Assisted-by: <tool>` trailer to commits an assistant helped write. The level tells the reviewer where to look harder;
it does not decide whether a change is accepted. The maintainer's own work is "Human-designed, AI-coded".

## Licence and contribution terms
Mudder is licensed under EUPL-1.2. Outside contributions are accepted under the contributor licence agreement in CLA.md once it is in force (CLA.md is a draft).

## Conduct
This project follows the [Code of Conduct](CODE_OF_CONDUCT.md).
