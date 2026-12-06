# CLAUDE.md

This project's agent instructions live in [AGENTS.md](AGENTS.md). Read and follow
them.

@AGENTS.md

Key reminders for this repo:

- Run the full quality gate before committing (see AGENTS.md).
- Branch, open a PR, squash-merge when CI is green.
- Commit as the repository owner.
- The ABS publishes no request rate; the client sends one request a second
  (`ABS_LIMIT`) and every request goes through the throttle. Keep live
  exploration to a handful of requests; the test suite never touches the
  network.
- The API stops queries after 30 s and refuses answers over 10 MB (HTTP 504
  or 500) and keys over 5,000 characters (HTTP 400). Keep these limits
  enforced or explained client-side.
- A wrong number of key dimensions comes back as HTTP 403 with a plain-text
  reason; it is not a ban. The gateway's own 403 (no User-Agent) is
  `BlockedError`.
- Releases bump the version in `pyproject.toml`, `CITATION.cff`, the README
  citation and `uv.lock` together; publishing a GitHub release uploads to
  PyPI (`publish.yml`).
- Citation and data terms: keep `CITATION.cff`, the README citation and the README
  "Data and terms" section up to date; commit or ship nothing that the ABS's terms forbid redistributing.
