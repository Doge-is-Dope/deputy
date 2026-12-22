"""Build a task's starting state on a Linux desktop without the agent. A bash script runs as the desktop user in its
container (docker exec), so unlike on Windows (winsetup.py) nothing is typed on the screen.

Paths under ev/, docs/ and desktop/ map to ~/ev, ~/Documents and ~/Desktop, in a start step's arguments too, so
`chromium ev/{name}/report.html` opens that file."""

import base64
import shlex

FOLDERS = {"ev": "$HOME/ev", "docs": "$HOME/Documents", "desktop": "$HOME/Desktop"}
# Apps start detached. Then this waits for a window to show and gives the screen a moment to draw.
WINDOW_WAIT = "for _ in $(seq 100); do wmctrl -l | awk '$2 != -1' | grep -q . && break; sleep 0.1; done; sleep 2"


def path(text: str) -> str:
    """A setup path as bash: its folder's variable, then the rest quoted."""
    folder, _, rest = text.partition("/")
    if folder not in FOLDERS:
        raise ValueError(f"setup paths start with ev/, docs/ or desktop/: {text}")
    return f'"{FOLDERS[folder]}"/{shlex.quote(rest)}' if rest else f'"{FOLDERS[folder]}"'


def argument(text: str) -> str:
    return path(text) if text.partition("/")[0] in FOLDERS else shlex.quote(text)


def step_script(step: dict) -> str:
    """One setup step as bash. folder, file, download and open act on a path; open uses the desktop's default app."""
    match step["type"]:
        case "start":
            command = " ".join([shlex.quote(step["target"]), *map(argument, step.get("args", []))])
            return f"setsid -f {command} >/dev/null 2>&1; {WINDOW_WAIT}"
        case "close-windows":  # politely, then kill what is still open; the dock (-1, every workspace) is skipped
            return ("{ wmctrl -l | awk '$2 != -1 {print $1}' | xargs -r -n1 wmctrl -i -c; sleep 2; "
                    "pkill -x chromium; pkill -x lxterminal; pkill -x pcmanfm; sleep 1; } || true")
        case "folder":
            return f"mkdir -p {path(step['path'])}"
        case "file" if "text" in step:  # through base64, so any character survives
            data = base64.b64encode(step["text"].encode()).decode()
            return f"mkdir -p \"$(dirname {path(step['path'])})\"; printf %s {data} | base64 -d > {path(step['path'])}"
        case "file":
            return f"touch {path(step['path'])}"
        case "download":
            return (f"python3 -c 'import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])' "
                    f"{shlex.quote(step['url'])} {path(step['path'])}")
        case "open":
            return f"setsid -f xdg-open {path(step['path'])} >/dev/null 2>&1; {WINDOW_WAIT}"
    raise ValueError(f"unknown setup step on Linux: {step['type']}")


def setup_script(steps: list[dict]) -> str:
    """The steps as one bash script that stops at the first failure."""
    return "\n".join(["set -euo pipefail", "cd \"$HOME\"", *map(step_script, steps)]) + "\n"
