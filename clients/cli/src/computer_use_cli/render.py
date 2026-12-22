"""Render a run's events as terminal lines."""

import json

# Approval fields that every input action carries. The confirm event shows what they asked, so action lines omit them.
CONFIRM_FIELDS = ("needs_confirmation", "consequence")
DECIDED = {"approved": "Approved.", "declined": "Declined", "took_control": "You took the desktop to do it yourself."}
MAIN = "main"


def shown_args(args: dict) -> dict:
    shown = {key: value for key, value in args.items() if key not in CONFIRM_FIELDS and value is not None}
    if isinstance(shown.get("actions"), list):
        shown["actions"] = [
            {key: value for key, value in step.items() if value is not None} if isinstance(step, dict) else step
            for step in shown["actions"]
        ]
    return shown


def asked(args: dict) -> str:
    """The main agent's question with its recommended option marked. The user answers in the next message."""
    multiple = args.get("multiple")
    options = [
        f"  {n}. {option['label']}{' (recommended)' if n == 1 and not multiple else ''}: {option['reason']}"
        for n, option in enumerate(args.get("options") or [], 1)
    ]
    return "\n".join([f"The agent asks{' (choose any)' if multiple else ''}: {args['question']}", *options])


def line(event: dict) -> str | None:
    """The terminal text for one event, or None if the event is not shown."""
    main = event.get("agent") == MAIN
    match event.get("type"):
        case "note":
            return event["text"]
        case "message":
            return f"      user: {event['text']}"
        case "title":
            return f"      title: {event['text']}"
        case "task":
            return f"      {event['agent']} {event['state']}: {event['brief']}"
        case "model" if event.get("text", "").strip():
            return f"      {'main' if main else 'model'}: {event['text'].strip()}"
        case "action" if main and event["tool"] == "ask_user" and event["status"] == "success":
            return asked(event["args"])
        case "action":
            args = json.dumps(shown_args(event["args"]), ensure_ascii=False)
            outcome = "" if event["status"] == "success" else f"  -> {event['result']}"
            number = f"m{event['n']}" if main else str(event["n"])
            return f"[{number:>3}] {event['tool']} {args}{outcome}"
        case "confirm":
            return (
                f"The agent asks you to approve: {event['consequence']}\n"
                "Answer on the web page, or run `computer-use approve` or `computer-use reject --message \"…\"`."
            )
        case "review":
            verdict = "lets it through" if event["allow"] else "leaves it to you"
            return f"      Auto review {verdict}: {event.get('reason') or event.get('error', '')}"
        case "decision" if event.get("by") != "auto":
            said = f": {event['note']}" if event.get("note") else ""
            return f"      {DECIDED.get(event['outcome'], event['outcome'])}{said}"
    return None
