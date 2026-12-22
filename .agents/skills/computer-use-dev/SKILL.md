---
name: computer-use-dev
description: Investigate and change the computer-use repository across runtime, web, CLI and eval. Use for non-trivial features, bug fixes, performance work, refactors, prompt or model changes, and architecture questions in this repository.
---

# Working on computer-use

Repository paths below are relative to the repository root.

## The system

The runtime (`runtime/`, Python in Docker) runs the agents and serves the HTTP API on port 8000. It drives the
computers the user saved (Windows over RDP, Linux as an X display), several connected at once; one task uses a computer
at a time (its `RunLock`), and conversations without one run in parallel. The web page (`clients/web/`, React, bun) and the CLI (`clients/cli/`, stdlib only) are clients of that API
and nothing else. The eval (`eval/`) serves the version under test on port 8001 beside the main server and drives it
through the CLI's client. Each area's README has its layout table; read it before editing the area.

| You changed | See it on the real surface |
|---|---|
| `runtime/src/` | `eval/ev serve` (replaces an idle server on 8001), then the CLI or the web page with `CU_API_URL=http://127.0.0.1:8001` |
| `runtime/src/computer_use/prompts/` | an eval A/B (`eval/README.md`) |
| `code-runner/` | the container after a rebuild |
| `clients/web/` | the web dev server (`bun run dev` in `clients/web`) in a browser tool |
| `clients/cli/` | `uv run --project clients/cli computer-use …` against 8000 or 8001 |
| `eval/` | `eval/ev tasks`, `eval/ev report` |

## Rules

- **Say the goal first.** Your first message restates the goal and the smallest change you expect to meet it. Do not
  wait for confirmation. If the evidence rules out the change asked for, show it and stop.
- **Subtract before you add.** Ask what can be removed or merged first; choose the smallest change that covers the
  observed cases. Handle an edge case when evidence or an existing contract requires it. Keep a seam when it names a
  real boundary (the ports in `adapters.py`, tools grouped by what they act on); drop one with one caller and nothing
  to vary.
- **Smaller, never harder to read.** Subtraction stops where readability or extensibility would suffer: do not inline
  a named idea into a long function, merge two things that change for different reasons, or shorten code into
  cleverness. The next case extends through an existing entry point by adding an entry, not a branch: a port's adapter
  in `adapters.py`, a tool module in `tools/`, a command in the CLI's `COMMANDS`, a settings page in `PAGES`.
- **Follow the major products.** Before changing the agent loop, the prompts or runtime behaviour, check how OpenAI,
  Anthropic and LangChain do it and cite them. When they agree, follow them; when we differ, say why. Do not build a
  general mechanism for a case only we have.
- **Stay generic.** No prompt rule that fixes one eval task. No setting or code path for one model provider. Hardcode a
  measured default; add a setting only when a real deployment needs to change it. User choices live in the client and
  are sent with each run.
- **Name the data first.** Before logic, name the data shape and the one place it lives.
- **Prove it on the real surface.** Tests prove branches, not that it works. A change is done when you have seen it
  on its surface (table above). "Inconclusive" or the wrong surface is not a pass; say so.
- **Explain the number.** Before reporting a speedup or an eval result, find what limits it and rule out that it
  measured something else.
- **The desktop and the checkout are shared.** Never send input while the user has control. Before committing, run
  `git branch --show-current` and `git log --oneline main..HEAD`, so a peer's commit does not ride along.
- **Test a regression you can name.** Describe a change that would break the promised behaviour and make the
  assertion fail. Extend an existing case if it already exercises that path. Assert the result a caller can observe
  (output, stored state or a request at a boundary). Check call counts or ordering when duplicates or reordering
  would themselves be bugs. Exercise the real code under test and control its external dependencies.
- **Synchronize on the behaviour under test.** For races, use an event or a controlled promise to hold one operation
  while the other reaches the point being checked. Bound waits that could hang. When elapsed time is the feature,
  control the clock where practical. Investigate intermittent failures before changing retries or timeout budgets.
- **Code reads like its neighbours.** Comments are short, give the why, and name no product. Docs and names describe the code, not
  the change that made it. No compatibility code for old conversations: bump `storage.FORMAT` instead.

## Autonomy

Go ahead with reversible work: edits, tests, branches, local servers, `eval/ev serve`.

Require authorization for commits, merges, pushes, container rebuilds or restarts, eval runs (they change the Windows
machine and spend API money), desktop input and data deletion. An explicit request or earlier authorization in the
current session is sufficient within its scope; ask only for an action outside that scope. Complete independent
preparation and checks before asking.

When asked whether to do something, give your real judgment. "This does not earn its place" is a valid answer.

## Bug fixes

Follow [the bug-fix playbook](playbooks/bug-fix.md): reproduce, find the root cause, fix it with evidence. Keep a short
plan for multi-step work; explain a skipped validation when it affects confidence.

## The reply

Short declarative sentences. Lead with what changed for the user of the product, then what the next maintainer
inherits. Every claim carries its evidence (a command's output, a file and line, a number with how it was measured)
or says it is a guess. Never hand the user a check you could run yourself.
