# Contributing

- Read [`SPEC.md`](SPEC.md) first: it holds the design decisions. To
  change one, [open an issue](https://github.com/g3ar/nebo_alert/issues)
  before writing code.
- The technical rules (style, pylint, Python version) are in
  [`AGENTS.md`](AGENTS.md) and apply to people and AI agents alike.
- Commits describe the change to the project and nothing else: no
  `Co-Authored-By` trailers, no "Generated with …" lines.
- Add yourself, or the AI model you worked with, to
  [`AUTHORS.md`](AUTHORS.md) in your first PR.
- Never commit the database, the downloaded map or `.secrets`.
- Development setup:

  ```sh
  pipenv install --dev    # adds the dev tools (pylint, pytest, pytest-cov)
  pipenv run lint         # pylint must say 10.00/10
  pipenv run test         # all tests must pass
  pipenv run cov          # the same, plus the lines no test runs
  pipenv run live         # ~6 min on live data from the sources
  ```

  VS Code finds `.venv` by itself and uses it for running, linting and
  its terminal. Add a dependency with `pipenv install PACKAGE`: it
  updates `Pipfile` and `Pipfile.lock` together.
- By contributing you agree that your work is licensed under the
  [GNU GPL v3](LICENSE).
