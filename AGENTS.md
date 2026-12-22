# computer-use

Runtime (`runtime/`, Python, uv), web client (`clients/web/`, React, Bun), CLI (`clients/cli/`, stdlib only), eval
(`eval/`). Each area's README has its layout.

- Before you finish, run `scripts/check` from the repository root: the lints, tests and build for what changed.
- Ask before committing, pushing, rebuilding or restarting containers, running `eval/ev`, or sending input to a
  desktop. Other sessions may share this checkout: stage only your own files.
- Before anything that types on a desktop, restarts or rebuilds the runtime, run
  `uv run --project clients/cli computer-use status --idle` and stop if it fails. Never `rm -rf` under
  `runtime/data`; move things to `runtime/data/trash`.
- The repository is public: no personal or machine details in code, docs or commit messages.
