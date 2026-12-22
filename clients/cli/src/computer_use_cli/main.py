"""The `computer-use` command: send the agent a goal, follow its run, and answer it, through the runtime's API."""

import argparse
import struct
import sys
import time
from datetime import datetime
from pathlib import Path

from computer_use_cli import render
from computer_use_cli.client import MAX_FILES, ApiError, Client, Follow, desktop_of

# Exit codes. REPLIED: the computer-use agent replied. BUSY: `status --idle` found the runtime busy, or a computer
# did not connect. OTHER: any other ending, an unused desktop, or a command that could not run. STOPPED: the run was
# stopped.
REPLIED, BUSY, OTHER, STOPPED = 0, 1, 2, 130


def choices(main: list[str] | None, computer: list[str] | None) -> dict[str, dict[str, str]] | None:
    """Turn `--main MODEL [EFFORT]` and `--computer MODEL [EFFORT]` into the per-agent choices the runtime takes."""
    agents = {}
    for agent, spec in (("main", main), ("computer", computer)):
        if spec:
            if len(spec) > 2:
                raise SystemExit(f"--{agent} takes a model and an optional effort, got: {' '.join(spec)}")
            agents[agent] = {"model": spec[0], **({"effort": spec[1]} if len(spec) == 2 else {})}
    return agents or None


def refused(error: ApiError, thread: str | None = None) -> int:
    reason, holder = error.body.get("reason"), error.body.get("run")
    if error.status == 409 and reason == "conversation":
        print(f"Not started: this conversation has a run in progress: {holder or 'one that is starting'}.",
              file=sys.stderr)
    elif error.status == 404 and thread:
        print(f"Conversation {thread} cannot be continued: it is missing or uses an unsupported log format.",
              file=sys.stderr)
    else:
        print(f"Not started: {error}", file=sys.stderr)
    return OTHER


def follow(client: Client, run: str) -> int:
    """Print the logs of the session `run` started until they go quiet, then the main agent's last reply and how the
    last desktop task ended. That comes from the task's own log, since a stopped task wakes no turn to report it.
    Ctrl-C stops the session and still shows its end; a second Ctrl-C exits without waiting."""
    feed, starts, end, desktop, stopping = Follow(client, run), {}, None, None, False
    while True:
        try:
            for log, event in feed.lines():
                kind = event.get("type")
                if kind == "start":
                    starts[log] = event
                task = starts.get(log, {}).get("kind") == "task"
                if kind == "end" and task:
                    print(f"      {starts[log]['agent']} {event['stop_reason']}: {starts[log]['goal']}", flush=True)
                    if starts[log]["agent"] == "computer":  # how the agent ended, or that it was stopped or failed
                        desktop = event.get("agent_stop_reason") or event["stop_reason"]
                elif (text := render.line(event)) is not None:
                    print(text, flush=True)
                if kind == "end" and not task:
                    end = event
            break
        except KeyboardInterrupt:
            if stopping:
                raise
            stopping = True
            print("\nStopping the run…", file=sys.stderr, flush=True)
            try:
                client.stop(feed.thread or run)
            except ApiError as error:
                if error.status != 409:  # 409: it had ended already
                    raise
    if end is None:
        print(f"\nThe run ended without saying how.\nRun: {run}", file=sys.stderr)
        return OTHER
    if stopping or end.get("stop_reason") == "cancelled":
        print(f"\nStopped.\nRun: {run}", file=sys.stderr)
        return STOPPED
    print(f"\nAgent: {end.get('summary', '')}")
    print(f"Desktop: {desktop or 'not used'}\nRun: {run}")
    return REPLIED if desktop == "replied" else OTHER


def send(client: Client, goal: str, args: argparse.Namespace, thread: str | None = None, project: str | None = None,
         attach: list[Path] | None = None) -> int:
    if attach and len(attach) > MAX_FILES:
        print(f"Not started: a message takes at most {MAX_FILES} files", file=sys.stderr)
        return OTHER
    try:
        attachments = [client.upload(file) for file in attach] if attach else None
    except OSError as error:
        print(f"Not started: cannot read {error.filename}: {error.strerror}", file=sys.stderr)
        return OTHER
    except ApiError as error:
        if error.status == 0:
            raise
        print(f"Not started: {error}", file=sys.stderr)
        return OTHER
    try:
        started = client.start(
            goal, thread=thread, project=project, max_steps=args.max_steps,
            computers=[args.desktop] if args.desktop else None,
            agents=choices(args.main, args.computer), commands=not args.no_commands, attachments=attachments,
        )
    except ApiError as error:
        if error.status == 0:
            raise
        return refused(error, thread)
    if "message" in started:
        print(f"Sent to the run in progress, {started['id']}.")
    return follow(client, started["id"])


def cmd_run(client: Client, args: argparse.Namespace) -> int:
    return send(client, args.goal, args, thread=args.thread, project=args.project, attach=args.attach)


def cmd_resume(client: Client, args: argparse.Namespace) -> int:
    run = args.run or next((each["latest"]["id"] for each in client.conversations(1)), None)
    if run is None:
        print("No runs in the supported log format to continue.", file=sys.stderr)
        return OTHER
    try:
        start = client.start_of(run)
    except (ApiError, StopIteration):
        print(f"{run} cannot be continued: it is missing or uses an unsupported log format.", file=sys.stderr)
        return OTHER
    print(f"Continuing {run} in its conversation {start['thread']}.")
    return send(client, start["goal"], args, thread=start["thread"])


def png_size(png: bytes) -> tuple[int, int]:
    return struct.unpack(">II", png[16:24])


def cmd_observe(client: Client, args: argparse.Namespace) -> int:
    desktop = desktop_of(client.status(), args.desktop)
    try:
        png = client.screen(desktop["id"])
    except ApiError as error:
        if error.status == 0:
            raise
        print(f"No screenshot: {error}", file=sys.stderr)
        return OTHER
    width, height = png_size(png)
    out = Path(args.out or f"observations/{datetime.now():%Y%m%d-%H%M%S}.png")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(png)
    print(f"Screen {width}x{height}. {desktop['computer']['detail']}.")
    print(f"Screenshot saved to {out}")
    return 0


def cmd_takeover(client: Client, args: argparse.Namespace) -> int:
    client.control(desktop_of(client.status(), args.desktop)["id"], "user")
    print("You have control; the agent sends no actions until you return it.\nUse the desktop in the web page's live "
          "view. Run `computer-use return` when you are done.")
    return 0


def cmd_return(client: Client, args: argparse.Namespace) -> int:
    client.control(desktop_of(client.status(), args.desktop)["id"], "agent")
    print("Control returned to the agent; it re-observes before acting.")
    return 0


def answer(client: Client, decision: str, note: str, desktop: str | None) -> int:
    on = desktop_of(client.status(), desktop)
    pending = on.get("approval")
    if pending is not None:
        try:
            client.answer(on["id"], pending["id"], decision, note.strip())
        except ApiError as error:
            if error.status != 409:  # 409: answered meanwhile, or no longer waiting
                raise
            pending = None
    if pending is None:
        print("No step is waiting for your approval.", file=sys.stderr)
        return OTHER
    print(f"{'Approved' if decision == 'approve' else 'Declined'}: {pending['consequence']}")
    return 0


def cmd_approve(client: Client, args: argparse.Namespace) -> int:
    return answer(client, "approve", "", args.desktop)


def cmd_reject(client: Client, args: argparse.Namespace) -> int:
    return answer(client, "reject", args.message, args.desktop)


def cmd_status(client: Client, args: argparse.Namespace) -> int:
    status = client.status()
    if not status["desktops"]:
        print("No computer is connected.")
    for desktop in status["desktops"]:
        control = desktop["control"]
        why = f" ({control['reason']})" if control.get("reason") else ""
        print(f"{desktop['id']}: {desktop['computer']['detail']}; {control['owner']} has control{why}; "
              f"used by {desktop['active'] or 'no run'}.")
        if approval := desktop.get("approval"):
            print(f"  Waiting for your approval: {approval['consequence']}")
    for item in status["running"]:
        print(f"Running: {item['run']} in conversation {item['thread']}.")
    busy = status["running"] or any(each["active"] or each["control"]["owner"] != "agent" for each in status["desktops"])
    return BUSY if args.idle and busy else 0


def unusable(desktop: dict) -> str:
    """Why a saved computer cannot connect here (a reason code), as a sentence; "" if it can."""
    return f" It cannot connect here: {desktop['reason']}." if desktop.get("reason") else ""


def cmd_desktops(client: Client, args: argparse.Namespace) -> int:
    listed = client.desktops()
    for each in listed["items"]:
        mark = "*" if each["id"] in listed["connected"] else " "
        how = " ".join(part for part in (each.get("os"), each["kind"], each["address"]) if part)
        saved = ", password saved" if each["has_password"] else ""
        print(f"{mark} {each['id']}: {each['name']} ({how}{saved}){unusable(each)}")
    print(f"Connected: {', '.join(listed['connected']) or 'none'}")
    return 0


def cmd_save_desktop(client: Client, args: argparse.Namespace) -> int:
    """Save a computer, keeping its kind: a new id is a remote one, and only create-desktop makes a local one.
    Secrets come from stdin, never arguments: the password first, then the Windows Tools URL."""
    fields = {key: value for key, value in (
        ("name", args.name), ("address", args.address), ("username", args.user),
        ("domain", args.domain)) if value is not None}
    if args.password:
        fields["password"] = sys.stdin.readline().rstrip("\n")
    if args.tools_url:
        fields["tools_url"] = sys.stdin.readline().strip()
    saved = client.save_desktop(args.id, fields)
    print(f"Saved {saved['id']}: {saved['name']}.{unusable(saved)}")
    return 0


def cmd_create_desktop(client: Client, args: argparse.Namespace) -> int:
    """Create a Linux computer on the runtime's host; it starts when connected."""
    made = client.create_desktop({"kind": "local", **({"name": args.name} if args.name else {})})
    print(f"Created {made['id']}: {made['name']}.{unusable(made)}")
    return connect(client, made["id"], made=True) if args.connect else 0


def connect(client: Client, id: str, made: bool = False) -> int:
    """Connect a saved computer. Refused or not signed in, it says why (with the reason code) and exits BUSY."""
    try:
        status = client.connect(id)["status"]
    except ApiError as error:
        if error.status == 0:
            raise
        status = {"connected": False, "detail": str(error), "reason": error.body.get("reason")}
    if status["connected"]:
        print(f"Connected {id}.")
        return 0
    why = f" ({status['reason']})" if status.get("reason") else ""
    print(f"{f'Created {id}, not started' if made else f'{id} did not connect'}: {status['detail']}{why}")
    return BUSY


def cmd_connect(client: Client, args: argparse.Namespace) -> int:
    return connect(client, args.id)


def cmd_disconnect(client: Client, args: argparse.Namespace) -> int:
    client.disconnect(args.id)
    print(f"Disconnected {args.id}.")
    return 0


def cmd_agents(client: Client, args: argparse.Namespace) -> int:
    """List every agent at work: its log id (which `stop` takes), the agent, how long it has run, and its task."""
    rows = []
    for item in client.status()["running"]:
        for task in item.get("tasks", []):
            start = client.start_of(task)
            seconds = int(time.time() - start["time"])
            rows.append((task, start.get("agent", ""), f"{seconds // 60}:{seconds % 60:02d}",
                         start.get("title") or start.get("goal", "")))
    if not rows:
        print("No agent at work.")
    for task, agent, elapsed, title in rows:
        print(f"{task}  {agent:<8} {elapsed:>5}  {title}")
    return 0


def cmd_stop(client: Client, args: argparse.Namespace) -> int:
    try:
        client.stop_run(args.run)
    except ApiError as error:
        if error.status != 409:
            raise
        print(f"Not in progress: {args.run}", file=sys.stderr)
        return OTHER
    print(f"Stopped {args.run}.")
    return 0


def cmd_export(client: Client, args: argparse.Namespace) -> int:
    events, files = client.export_session(args.run, Path(args.folder))
    print(f"Wrote {args.run} to {args.folder}: {len(events)} events, {len(files)} files.")
    return 0


COMMANDS = {
    "run": cmd_run,
    "resume": cmd_resume,
    "observe": cmd_observe,
    "takeover": cmd_takeover,
    "return": cmd_return,
    "approve": cmd_approve,
    "reject": cmd_reject,
    "status": cmd_status,
    "desktops": cmd_desktops,
    "save-desktop": cmd_save_desktop,
    "create-desktop": cmd_create_desktop,
    "connect": cmd_connect,
    "disconnect": cmd_disconnect,
    "agents": cmd_agents,
    "stop": cmd_stop,
    "export": cmd_export,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="computer-use", description="Drive a computer-use runtime over its API.")
    parser.add_argument("--api", help="the runtime's API (default: $CU_API_URL, else http://127.0.0.1:8000)")
    sub = parser.add_subparsers(dest="command", required=True)

    def runs(command: argparse.ArgumentParser) -> None:
        command.add_argument("--max-steps", type=int, help="model call limit per desktop task (default: the runtime's)")
        command.add_argument("--main", nargs="+", metavar="MODEL [EFFORT]", help="the main agent's model and effort")
        command.add_argument("--computer", nargs="+", metavar="MODEL [EFFORT]",
                             help="the computer-use agent's model and effort")
        command.add_argument("--no-commands", action="store_true",
                             help="mouse and keyboard only: no commands run on Windows")
        command.add_argument("--desktop", metavar="ID",
                             help="a saved computer the goal names, connected as a task needs it (default: none "
                                  "named; with several saved, the agent names one)")

    run = sub.add_parser("run", help="Send the agent a goal, mostly one for the desktop, and follow it")
    run.add_argument("goal")
    run.add_argument("--thread", help="an earlier run's conversation to continue with this goal")
    run.add_argument("--project", help="the project the web page lists the conversation under, e.g. eval")
    run.add_argument("--attach", action="append", type=lambda path: Path(path).expanduser(), metavar="FILE",
                     help=f"a file to send with the goal; repeat for more, up to {MAX_FILES}")
    runs(run)
    resume = sub.add_parser("resume", help="Send a run's message again, in its conversation")
    resume.add_argument("run", nargs="?", help="the run's id (default: the latest)")
    runs(resume)
    def on(command: argparse.ArgumentParser) -> argparse.ArgumentParser:
        command.add_argument("--desktop", metavar="ID", help="the connected computer (default: the only one)")
        return command

    observe = on(sub.add_parser("observe", help="Save a screenshot of the desktop"))
    observe.add_argument("--out", help="where to save it (default: observations/<time>.png)")
    on(sub.add_parser("takeover", help="Take control of the desktop; the agent stops acting"))
    on(sub.add_parser("return", help="Return control to the agent"))
    on(sub.add_parser("approve", help="Approve the step the agent is waiting for you to approve"))
    reject = on(sub.add_parser("reject", help="Decline the step the agent is waiting for you to approve"))
    reject.add_argument("--message", default="", help="why, or what to do instead; the agent reads it")
    status = sub.add_parser("status", help="Who has each connected computer and which runs are going")
    status.add_argument("--idle", action="store_true",
                        help="exit 1 unless no run is going and the agent has control: safe to restart the runtime")
    sub.add_parser("desktops", help="List the saved computers, which are connected, and why one cannot connect")
    save = sub.add_parser("save-desktop", help="Save a Windows computer the agent can work on, or rename one")
    save.add_argument("id", help="lowercase letters, digits and dashes, e.g. office-pc")
    save.add_argument("--name")
    save.add_argument("--address", help="host[:port]")
    save.add_argument("--user")
    save.add_argument("--domain")
    save.add_argument("--password", action="store_true", help="read the password from stdin")
    save.add_argument("--tools-url", action="store_true",
                      help="read the Windows Tools URL from stdin, after the password when both are given")
    create = sub.add_parser("create-desktop", help="Create a Linux computer on the runtime's host")
    create.add_argument("--name", help="(default: one the runtime picks; numbered if taken)")
    create.add_argument("--connect", action="store_true", help="start it once created")
    sub.add_parser("connect", help="Connect a saved computer; a created one starts").add_argument("id")
    sub.add_parser("disconnect", help="Disconnect a computer; a created one stops, keeping its files") \
        .add_argument("id")
    sub.add_parser("agents", help="List the agents at work, by the id stop takes")
    stop = sub.add_parser("stop", help="Stop one agent at work; the others and the main agent go on")
    stop.add_argument("run", help="the agent's id, as agents lists it")
    export = sub.add_parser("export", help="Save a run's record and screenshots to a folder")
    export.add_argument("run")
    export.add_argument("folder")
    return parser


def main(argv: list[str] | None = None, client: Client | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.command](client or Client(args.api), args)
    except (ApiError, ValueError) as error:
        reason = error.body.get("reason") if isinstance(error, ApiError) else None
        print(f"{error} ({reason})" if reason else f"{error}", file=sys.stderr)
        return OTHER
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return STOPPED


if __name__ == "__main__":
    sys.exit(main())
