# AGENTS.md — rules for AI coding agents

This file is for any AI agent working on this repository (Claude Code,
Codex, Cursor, Copilot, Aider, …). The same rules apply to human
contributors; contribution rules are in `CONTRIBUTING.md`.

## Read first
- `SPEC.md` is the **source of truth** for design decisions.
  Read it before changing anything.
- If the code and the spec disagree, or a task requires a decision the
  spec doesn't cover, **ask the human** before changing either.
- When a design decision changes, update `SPEC.md` in the same
  change.
- Ideas and features postponed "for later" go to `TODO.md`, not into
  the code and not into the spec.

## Reading the developer
- The developer often writes casually: jokes, irony, slang, swearing,
  emoji, half-sentences. Read intent, not literal words.
- Only an explicit, unambiguous request authorizes an action that
  changes state (files outside the current task, git, remotes,
  anything on other machines). Jokes, rhetorical remarks, praise,
  "ok", "nice", "=)" and thinking out loud are **not** requests.
- If you can't tell whether something is an instruction, ask one short
  question before acting. Asking is cheap; an unwanted commit is not.
- A casual or rough tone is not urgency and not permission to skip
  the rules in this file.
- Several messages in a row may describe one problem. Don't act on
  the first one if the picture is clearly still coming.
- Don't write code until it is asked for; agree on the idea first.

## Hard rules
- **Keep it simple.** This is a script, not a library for the ages: no
  speculative "for the future" fields, tables, options or mechanisms.
- **Python 3.10+.** Third-party packages are fine; they are managed
  with pipenv: `Pipfile` (what we need) and `Pipfile.lock` (exact
  versions with hashes, committed). Add or remove them with
  `pipenv install` / `pipenv uninstall`, never by editing the lock.
- **Name:** `nebo_alert` exactly — the project, the command, the
  entry point, the database. No hyphenated variants. The code
  directory is `app/` (an internal import name nobody types).
- **Layout:** the code lives in the package `app/`, one module per
  concern (see `SPEC.md`, "Implementation"); a concern made of several
  parts of the same kind (e.g. threat sources, one class each) gets
  its own sub-package. The tests live in `tests/`, a file per area
  (`test_<module>.py`), with shared fixtures in `tests/conftest.py`
  and shared data and helpers in `tests/common.py`. The thin entry
  point `nebo_alert.py`, the docs, `Pipfile` and the database stay in
  the repo root.
- **Scripts hold only their own logic.** Environment and dependency
  handling (creating or switching virtualenvs, installing packages)
  belongs to pipenv, not to the code.
- **Style:** PEP-8, max line length 79. Every `.py` file must pass
  `pylint` with the **default config at 10/10**. Only targeted
  `# pylint: disable=...` with a justification comment next to them;
  no global disables, no pylint config files.
- **Language:** code, comments, docstrings, docs and tool output in
  English, without transliteration (region/district/community, not
  oblast/raion/hromada). Names from the data stay in the original
  Cyrillic, unabbreviated. No Cyrillic literals in the code. The human
  may talk to you in any language.
- **Names by meaning:** tables, fields and variables are named after
  what they hold, not after the data source. Use the terms of
  `SPEC.md`, "Terms": a **threat** flies, a **target** is where it
  flies on the ground, **home** is the settlement watched for.
- **Network:** every network call retries with pauses 1, 2, 4 … 128 s,
  restarting from 1 s after any progress; long downloads resume.
  Long-running steps are fault-tolerant from the start, not after the
  first failure.
- **Database:** built once by `nebo_alert init`; refreshed by deleting
  the file and running init again. No migrations.
- **Comment generously** so the code is easy to find one's way in:
  every module starts with a docstring saying what it is for and how
  it fits in; comments explain *why*, not just *what*.

## Development environment
- pipenv with the environment in `.venv` in the repo root
  (`pipenv install --dev`; the committed `.env` sets
  `PIPENV_VENV_IN_PROJECT=1`, no shell export needed). Editors
  (VS Code) pick it up by that name; don't put it anywhere else and
  don't commit editor settings for it.
- Run the tool with `pipenv run nebo_alert ...`, or `./nebo_alert.py`
  inside `pipenv shell`. Lint with `pipenv run lint`, test with
  `pipenv run test`, see what the tests miss with `pipenv run cov`.

## Before you say "done"
1. `pipenv run lint` → 10.00/10.
2. `pipenv run test` passes; new behaviour comes with its tests.
3. `pipenv run nebo_alert --help` runs.
4. `SPEC.md` updated if behaviour changed.

## Versioning
- Version lives in `__version__` in `app/__init__.py`.
- There is no changelog file: **the git history is the changelog.**
  Every change is described in its commit message.

## Git
- **No git-changing actions without an explicit request from the
  developer.** No `commit`, `push`, `amend`, `rebase`, `reset`,
  `merge`, `tag`, `stash`, branch creation/deletion — nothing that
  changes the repository or a remote — unless the developer asked for
  that specific action. Finishing a task is not a request to commit.
  Read-only git commands (`status`, `diff`, `log`, `show`) are fine.
- **No AI attribution in commits or PRs**: no `Co-Authored-By`
  trailers, no "Generated with …" lines. AI co-authors are listed once
  in `AUTHORS.md`. If your model contributed and isn't listed there,
  add one line to `AUTHORS.md` instead.
- Commit messages: English, imperative mood, short subject
  (≤ 72 chars), body explains *why* when not obvious.
- **Commits describe the change to the project and nothing else.** No
  noise: no tool or model names, session links, "as requested",
  chat context or other meta.
- Never commit the database (`nebo_alert.db`) or the map (`*.osm.pbf`).
  The one exception is the small piece of the map the tests read,
  `tests/data/sample.osm.pbf` (see `tests/data/README.md`).
- Secrets (API tokens) live only in `.secrets` in the repo root: never
  commit it and never copy it anywhere but the local machine. `.env` is
  committed and holds only pipenv settings — no secrets in it.
- Keep the GPLv3 header in every `.py` file.
