# computer-use runtime

The runtime runs the agents, controls the computers they work on and serves the HTTP API. To start the web UI or CLI, see the [main README](../README.md#quick-start).

## Design

![Runtime architecture](../diagrams/runtime.svg)

The API server and the agents reach everything outside the runtime through six interfaces. Each backend is chosen in the settings and can be swapped without touching the rest:

| Interface | Backend | Options |
| --- | --- | --- |
| Sign-in | — | none, token or proxy ([Sign-in](#sign-in)) |
| Run store | Database | MongoDB, or files under `CU_DATA_DIR` when `CU_DATABASE_URL` is empty |
| File store | Data volume | local files |
| Models | Model APIs | OpenAI or Anthropic models |
| Code runner | Code sandbox | the code-runner container, over a Unix socket |
| Computer | Windows or Linux desktop | RDP, or a Linux desktop this host starts |

## How it works

- **Agents.** The main agent answers, or starts background tasks (up to six, one on each computer): `computer` uses the mouse and keyboard, `coding` runs code in the code runner, which has no network and no access to Windows.
- **Windows Tools** (optional). The desktop agent can also run PowerShell with `run_command`, and act on web pages in Chrome with `browser_*` tools when the host has them installed. A running command or browser call stops when the user takes the desktop; a stopped browser call closes that Chrome. The agent may send several calls in one reply: they run in the order it wrote them and stop at the first that fails. A browser call returns text; the screen follows once before the agent's next step.
- **Takeover.** The user takes the desktop from the web live view or `computer-use takeover`; the agent asks for it for passwords, CAPTCHAs, administrator prompts and payments.
- **Approvals.** A step the agent flags waits for the user's approval; **Settings → Permissions** can send it to an auto reviewer first.
- **Models.** Defaults come from `.env` (`CU_MAIN_MODEL`, `CU_COMPUTER_MODEL`); **Settings → Model** overrides them.
- **Web search.** The main agent can search the web with its model provider's own search tool, where the connection
  has one (`agent/models.py` `WEB_SEARCH`); other agents can't. The provider runs the search and bills it per search,
  shown apart from tokens. The reply links its sources, and the log keeps the provider's search blocks, which are sent
  back unchanged in later calls to the same provider; another provider gets the reply's words with the links. An
  Anthropic organization must allow web search in its Console. The page shows the icons of the sites the searches
  found, which the browser asks Google's favicon service for; other links get a plain globe.

### Long conversations

The runtime keeps the full thread in the log and shapes only what each model call is sent
(`middleware/context.py`). One message's attachments show in full up to 50K tokens; the rest are named for
`read_attachment`, which shows an image or up to 14 PDF pages at a time. Once the provider's measured input passes
100K, or after a refused request, the next message from the user starts from a summary: the main model, at low
effort, summarizes everything before it (or before what the model has yet to read) from a plain transcript (the
user's rules and decisions in their own words), and the summary is logged as a runtime note. Each call then sends the
latest summary and what came after it, so the prompt prefix stays the same between summaries. If a summary fails, the
full history goes as it is, within the hard limit, and the next user message tries again. The log keeps every
message; the summary is only what is sent.

By the runtime's estimate, a request stays under 200K tokens, for any model (`middleware/limits.py`). Past that, it drops whole exchanges
oldest first, then shortens long results, then drops earlier user messages, stopping only where the total removed
crosses a quarter of the limit so that consecutive calls keep their prefix. If the latest message alone does not
fit, the request stops locally; the web page sends a paste over 100 KB as a text file instead.

The main agent searches the thread with `read_history` by name or ID, newest first; a list of terms matches all of
them in one message. Filter by role or read an inclusive message range in order. Pages default to 2,000 characters
and can expand to 8,000. A message number picks among uploads of the same name in `read_attachment`. Only the media
that is sent is loaded, and an upload and a read of the same file share one copy in the request.

## Setup

### Requirements

- Docker Engine 26 or later with Docker Compose (and [uv](https://docs.astral.sh/uv/) for development)
- An OpenAI API key for the default models, and an Anthropic API key (`ANTHROPIC_API_KEY`) for the Claude models
- Optional, a Windows computer for the agent: Windows Pro or Enterprise with Remote Desktop enabled and a dedicated standard account in **Remote Desktop Users**, with English (US) as its keyboard. Without one, the agent works on the Linux desktops this host starts, on by default

### Start the stack

**Upgrading from v7 logs.** The runtime reads only v8 logs. Back up any older records and media you need before running `storage.rebuild`. It deletes older runs and their files.

```bash
cp .env.example .env   # set OPENAI_API_KEY, CU_SECRET_KEY, MONGO_ROOT_PASSWORD, MONGO_RUNTIME_PASSWORD
docker compose up -d --build
```

The web page is at <http://localhost:8080> and the API at <http://localhost:8000>. Everything listens on 127.0.0.1; to open the page from other machines, set `CU_BIND`, `CU_TURN_URL`, `CU_WEB_URL` and `CU_AUTH=token` in `.env`.

### Computers

Users save the computers the agent works on in the page, and the runtime connects each when a desktop task needs it.
Several can be connected at once, each with one task at a time; a message can name which. A computer is a Windows
machine reached over RDP (its address, user, password and domain) or a Linux desktop this host starts. Passwords and
Windows Tools URLs are sealed with `CU_SECRET_KEY` and never sent back; without the key, computers save without them.
Changing a computer's address, user or domain drops them. Computers saved as X displays by earlier versions are no
longer listed. Remote Linux is not supported yet: tested over RDP against xrdp 0.10.1
(Debian 13), text outside the US keyboard layout, such as Chinese, never arrived, and a wrong password showed xrdp's
sign-in screen instead of failing.

- **Linux desktops:** **Add computer → Create Linux computer** starts one in a container of its own, with a dock of
  Chromium, LibreOffice, a terminal and a file manager; two per user, each named like "Curious Otter". The main agent
  can also create one (`create_linux_computer`) and hand it a task in the same turn; the task starts it. A created
  computer, used or not, stays in Settings until the user deletes it. With the launcher on, the main agent always sees
  the user's computers. The desktop launcher (`desktop-launcher/`) runs them: the only service with the Docker socket.
  **Shut down** stops one and keeps its files; **Delete** removes it with its files. Desktops keep running across
  `docker compose down` and runtime restarts; after a restart, a running desktop shows as not connected until it is
  connected or a task uses it. compose.yaml says how to remove them. Desktops are tied to records in the database: after
  a database reset, the ones still running are orphans that nothing stops; remove them with the commands in
  compose.yaml. To turn them off, delete the saved Linux
  computers first (deleting needs the launcher), then leave `COMPOSE_PROFILES` empty in `.env`.
- **Files on Linux desktops:** each conversation has a folder in `~/Shared`: the attached files a task needs are put
  there, and the agent sends the user files it saved there, up to 32 MB each, as download links.
- **Room:** each desktop may use up to 2 GB of memory. A new one starts only while the host has 2 GiB of memory
  available and 2 GiB of disk free under the desktops' volume; otherwise the start is refused (`host_full`). Nothing is
  stopped to make room: users shut down the desktops they no longer need.
- **Network:** desktops reach the internet only: not the host, the LAN, each other or cloud metadata services. They
  share a network of their own whose containers cannot reach each other, and their first program,
  `linux-desktop/guard.sh`, refuses with nftables inside the desktop every private and special address range
  (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 100.64.0.0/10, link-local, 0.0.0.0/8, 192.0.0.0/24, 198.18.0.0/15,
  multicast and reserved, 64:ff9b::/96, fc00::/7 and 168.63.129.16). Port 53 passes to any address, since name servers
  sit on private addresses, so a desktop can query a DNS server on the host or the LAN. The host is out of reach only
  at such addresses: a runtime port opened on a public address (`CU_BIND`) is
  reached like any site, behind the same sign-in. The guard runs as root with `NET_ADMIN`, `SETUID`, `SETGID` and
  `SETPCAP` only while it starts, then runs the desktop as uid 1000 with no capabilities; a desktop whose rules fail
  does not start. A bare `docker exec` into a desktop runs as root with those capabilities and can change its rules.
- **RDP sign-in refused:** the runtime stops trying, so the account is not locked. Fix the computer's user or password
  and connect it again.
- **RDP certificate changed on purpose** (the status shows `ERRCONNECT_TLS_CONNECT_FAILED`): remove the one first
  trusted, `docker compose exec runtime rm /root/.config/freerdp/server/<host>_<port>.pem` (port 3389 unless the
  address names one); the next try connects.

When a computer can't be saved or connected, the API answers with English text and a `reason` code
(`computers/__init__.py`) that the page words in the user's language.

### Windows machine

Optional: Windows Tools v0.3.1 or later, for `run_command`.

1. On Windows, as the RDP account, run its `install-windows-tools.cmd` while no task runs and the live view is closed: the line it prints is the key to that computer.
2. Save that line as the computer's Windows Tools URL, then connect the computer again.

**Settings → Desktop** shows whether it answers. With no **Windows commands** row there, the connected computer has no URL: save it and connect again. To update, run the new release's installer: the line stays the same.

With Windows Tools v0.5.0 or later, a desktop task also gets the attached files the main agent names, in a folder of the conversation's under `%LOCALAPPDATA%\WindowsTools\files` that only that account can read. With v0.6.0 or later, the agent can also send the user files it saved there, as download links. Older hosts still run commands; their tasks are told what they cannot do.

For the browser tools, Windows Tools v0.4.0 or later: install Google Chrome, run its `install-browser-tools.ps1` as the same account, and restart the host. Each desktop task offers them once the host lists them. They drive a Chrome profile of their own, without the user's tabs or sign-ins.

Also optional: Python with pypdf and openpyxl, for PDFs and spreadsheets. On Windows, as the RDP account:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows-setup.ps1
```

### Sign-in

`CU_AUTH` selects it: `none` (default, loopback only), `token` (`CU_AUTH_TOKEN`, generated if unset) or `proxy` (trusts `CU_AUTH_HEADER` from `CU_AUTH_PROXIES`). Each user sees only their own records.

## Layout

```text
runtime/
├── src/computer_use/
│   ├── server.py         # Builds the HTTP API
│   ├── api/              # The API's routes by area: status, conversations, runs, uploads, projects
│   ├── agent/            # Main, desktop and coding agents
│   ├── tools/            # What agents call
│   ├── middleware/       # What runs around model and tool calls, such as what a long conversation sends
│   ├── prompts/          # Everything the agents are told
│   ├── skills/           # Instructions an agent reads when needed, a folder for each agent
│   ├── desktop/          # Screenshots, input and live view
│   ├── computers/        # The desktop port and its RDP and X display backends
│   ├── desktops.py       # Saved computers, connected as tasks need them; local_desktops.py starts Linux ones
│   ├── native/           # Commands and browser tools on Windows through the Windows Tools host
│   ├── sandbox/          # The code runner client
│   ├── storage/          # The run store: files or MongoDB
│   ├── files/            # The file store: each conversation's screenshots and attachments, kept once
│   ├── memory/           # What the agent remembers for each user
│   └── auth/             # Sign-in methods
├── linux-desktop/        # The image of the Linux desktops users create
├── tests/
└── Dockerfile, compose.yaml, windows-setup.ps1
```

`desktop-launcher/`, beside `runtime/`, starts and stops the Linux desktops: the only service with the Docker socket.

## Development

```bash
uv sync --frozen
uv run pytest           # fake screen, no model calls
uv run pytest -m model  # real models, with the API key in .env
```

The store tests also run on MongoDB:

```bash
docker run -d --name cu-mongo-dev --ulimit nofile=64000:64000 -p 127.0.0.1:27017:27017 mongo:8.3.13 --replSet rs0
until docker exec cu-mongo-dev mongosh --quiet --eval 'try { rs.status() } catch (e) { rs.initiate({_id: "rs0", members: [{_id: 0, host: "localhost:27017"}]}) }'; do sleep 1; done
CU_TEST_MONGO_URL="mongodb://localhost:27017/?replicaSet=rs0" uv run pytest -m mongo
```

For tracing, set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `.env`.
