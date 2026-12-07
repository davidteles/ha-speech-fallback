# Contributing and branching

The full rules for every stage, with and without AI, are in [SDLC.md](SDLC.md).

## Branching strategy (GitHub flow)

- **`main` is protected and always releasable.** Nothing is pushed to it directly. Every change arrives as a pull request.
  A ruleset enforces it: no direct pushes, no force-pushes or deletion, and pull requests need the code owner's approval.
- Work happens on short-lived branches, named by type:

  | Prefix | For |
  |---|---|
  | `feat/…` | New features |
  | `fix/…` | Bug fixes |
  | `docs/…` | Documentation only |
  | `chore/…` | Tooling, CI, housekeeping |
  | `release/…` | Release pull requests (version bump + `CHANGELOG.md` entry) |

- **Pull requests:**
  - Must pass the checks.
  - Must be approved by the code owner (`@davidteles`). Only the owner approves and merges.
  - Are **squash-merged**, so `main` gets one clean commit per PR, titled after the PR. The branch is deleted after merging.
- **Releases** are tagged `vMAJOR.MINOR.PATCH` (semantic versioning) on `main`, with release notes. The release PR also adds a short entry at the top of `CHANGELOG.md`, so the tag includes it.
  - Patch: fixes.
  - Minor: new features.
  - Major: anything that breaks existing setups.

## Commit messages

Imperative and short ("Add water tank sensor"), with a body explaining *why* when it isn't obvious.

## Privacy

No personal data, keys, tokens, codes or private hostnames, ever. Screenshots are people-free, with maps and balances blurred.

## Tests

`pip install -r requirements_test.txt && pytest` (Python 3.14). The tests run Home Assistant with a fake Azure Speech (mocked HTTP, so the real request code runs) and fake fallback engines (`tests/conftest.py`). They check what was sent to Azure (locale, voice, audio format), which engine answered, the skip rule after an outage, the setup and options screens, and that the key never shows in diagnostics. They run on every pull request, on the current and the oldest supported Home Assistant.

## Real-world checklist

A fake Azure can't show real latency, the free-tier quota or a real network outage. Before releasing a change to the speech, fallback or skip code, check on a real Home Assistant with a real (free) Speech resource and say in the pull request which you did:

1. **Speech-to-text:** ask Assist something; the right text comes back from Azure (Settings → Voice assistants → ⋮ → Debug shows the engine's text).
2. **Text-to-speech:** Assist answers with the Azure voice of the language.
3. **Any language:** set a pipeline to a language you never customized; it works with an automatic voice.
4. **Outage:** block the Speech endpoint (or unplug the internet): the first request falls back after the timeout, the next ones go straight to the fallback, and a single warning is logged. Restore it: after the skip time Azure answers again and the log says so.
5. **Refused key:** regenerate the key in Azure; Home Assistant asks for the new one (Repairs / re-authenticate) and the fallback keeps Assist working meanwhile.
6. **Comparison log:** off by default (no file); when turned on, one line per request.

## Working with AI agents

AI coding agents (Claude Code) follow the same rules, plus the agent rules in [SDLC.md](SDLC.md) (section 3) and [CLAUDE.md](CLAUDE.md):

- Only the owner merges, releases, deletes or makes anything public. An agent never approves or merges a pull request.
- Commits an agent wrote end with a `Co-Authored-By: Claude …` line, and its pull request bodies end with the "Generated with Claude Code" line.
- An agent's "tests pass" or "released" is checked (CI, the tag), not taken on its word.
