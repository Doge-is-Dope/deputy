"""Build a task's starting state on Windows through the RDP clipboard, without the agent.

eval.py runs this in the container with a marker and the desktop's id as arguments, and the steps as JSON on stdin.
Win+R starts their PowerShell script (setup_script) from the clipboard, and it replies there with "<marker> ok" or
"<marker> failed: <error>". The desktop's run lock is held throughout, so nothing else types meanwhile. Prints JSON
with ok and detail, plus busy when another holder has the lock."""

import asyncio
import base64
import json
import os
import subprocess
import sys
import time

from computer_use.desktop.control import DesktopBusy, RunLock

# Short enough for the Run dialog (259 characters); the script itself has no length limit.
BOOTSTRAP = 'powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "iex (Get-Clipboard -Raw)"'
REPLY_TIMEOUT = 180  # long enough for downloads
SETTLE_SECONDS = 2.0  # the screen must stay the same this long before the task starts
SETTLE_TIMEOUT = 30.0
HOLDER = "eval setup"  # the run lock's holder while the script has the desktop, as /api/status shows it

# $docs and $desktop follow folder redirection (OneDrive). $ev is C:\ev, where the tasks keep their files.
SETUP_SCRIPT = """\
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = 'Tls12'
$docs = [Environment]::GetFolderPath('MyDocuments')
$desktop = [Environment]::GetFolderPath('Desktop')
$ev = 'C:\\ev'
try {{
{steps}
    $result = 'ok'
}} catch {{
    $result = 'failed: ' + $_.Exception.Message
}}
Remove-Item 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\RunMRU' -Recurse -ErrorAction SilentlyContinue
Set-Clipboard -Value ({marker} + ' ' + $result)
"""


def ps(text: str) -> str:
    """A PowerShell string literal."""
    return "'" + text.replace("'", "''") + "'"


def step_script(step: dict) -> str:
    """One setup step as PowerShell. Paths start with ev/ (C:\\ev), docs/ or desktop/. registry and reset-app undo
    an earlier run's changes. Files go in C:\\ev: some machines block scripts (not apps) from writing to Documents."""
    if step["type"] == "start":
        args = step.get("args")
        return f"Start-Process {ps(step['target'])}" + (f" -ArgumentList {', '.join(map(ps, args))}" if args else "")
    if step["type"] == "reset-app":  # like Settings > Apps > Reset. The app needs a moment before it can restart.
        return f"Get-AppxPackage {ps(step['package'])} | Reset-AppxPackage; Start-Sleep -Seconds 3"
    if step["type"] == "close-windows":  # without saving: ask apps to close, then kill those a prompt holds open
        # Skip the desktop shell and the console this script runs in.
        return (
            "$keep = 'explorer', 'powershell', 'WindowsTerminal', 'OpenConsole', 'conhost'; "
            "(New-Object -ComObject Shell.Application).Windows() | ForEach-Object { $_.Quit() }; "
            "$open = Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and $_.Name -notin $keep }; "
            "$open | ForEach-Object { [void]$_.CloseMainWindow() }; Start-Sleep -Seconds 3; "
            "$open | Where-Object { -not $_.HasExited } | Stop-Process -Force -ErrorAction SilentlyContinue"
        )
    if step["type"] == "registry":
        key = ps(step["key"])
        # New-Item -Force on a key that exists would recreate it and drop its other values.
        return (f"if (-not (Test-Path {key})) {{ New-Item -Path {key} -Force | Out-Null }}; "
                f"Set-ItemProperty -Path {key} -Name {ps(step['name'])} -Value {int(step['value'])} -Type DWord")
    folder, *parts = step["path"].split("/")
    if folder not in ("ev", "docs", "desktop"):
        raise ValueError(f"setup paths start with ev/, docs/ or desktop/: {step['path']}")
    target = f"(Join-Path ${folder} {ps('\\'.join(parts))})"
    match step["type"]:
        case "folder":
            return f"New-Item -ItemType Directory -Force -Path {target} | Out-Null"
        case "download":
            return f"Invoke-WebRequest -UseBasicParsing -Uri {ps(step['url'])} -OutFile {target}"
        case "file" if "text" in step:  # as UTF-8 through base64, so any character survives
            data = base64.b64encode(step["text"].encode()).decode()
            return f"[IO.File]::WriteAllText({target}, [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{data}')))"
        case "file":
            return f"New-Item -ItemType File -Force -Path {target} | Out-Null"
        case "recycle":
            return (
                "Add-Type -AssemblyName Microsoft.VisualBasic; [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile("
                f"{target}, 'OnlyErrorDialogs', 'SendToRecycleBin')"
            )
        case "open":
            return f"Start-Process {target}"
    raise ValueError(f"unknown setup step: {step['type']}")


def setup_script(steps: list[dict], marker: str) -> str:
    return SETUP_SCRIPT.format(steps="\n".join(f"    {step_script(step)}" for step in steps), marker=ps(marker))


def clipboard(display: str) -> str:
    proc = subprocess.run(
        ["xclip", "-selection", "clipboard", "-o", "-t", "UTF8_STRING"],
        capture_output=True, text=True, timeout=5, env={**os.environ, "DISPLAY": display},
    )
    return proc.stdout if proc.returncode == 0 else ""


def set_clipboard(display: str, text: str) -> None:
    # xclip keeps a child alive to serve the selection, so it must not hold our pipes.
    subprocess.run(["xclip", "-selection", "clipboard"], input=text.encode(), env={**os.environ, "DISPLAY": display},
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=True)


async def settle(computer) -> None:
    """Wait until the screen stops changing, so the apps the script opened have finished drawing."""
    deadline = time.monotonic() + SETTLE_TIMEOUT
    last, still_since = (await computer.screenshot()).png, time.monotonic()
    while time.monotonic() < deadline and time.monotonic() - still_since < SETTLE_SECONDS:
        await asyncio.sleep(0.5)
        now = (await computer.screenshot()).png
        if now != last:
            last, still_since = now, time.monotonic()


async def main(marker: str, id: str, steps: list[dict]) -> dict:
    # Imported here because eval.py imports this file on the Mac only to build and check scripts.
    from computer_use.adapters import build_desktops, build_stores  # noqa: PLC0415
    from computer_use.config import get_settings  # noqa: PLC0415

    settings = get_settings()
    desktops = build_desktops(settings, build_stores(settings).desktops)
    # As the runtime connected it. The eval drives one person's computers, so the id alone finds it; if several people
    # have one of that id, typing into a guess could reach someone else's.
    found = [each for each in await desktops.connected() if each.spec.id == id]
    if len(found) != 1:
        return {"ok": False, "detail": f"{id} is connected for several users: the eval needs one" if found
                else f"{id} is not connected: connect the Windows computer first"}
    desktop, = found
    display = (desktop.folder / "display").read_text().strip()
    return await setup(desktop.computer, display, desktops.lock(desktop.user, id), marker, steps)


async def setup(computer, display: str, lock: RunLock, marker: str, steps: list[dict]) -> dict:
    """Start the steps' script under `lock` and wait for its reply. If the lock is held, return busy before typing."""
    try:
        lock.acquire(HOLDER)
    except DesktopBusy as error:
        return {"ok": False, "busy": True, "detail": str(error)}
    try:
        set_clipboard(display, setup_script(steps, marker))
        before = (await computer.screenshot()).png
        await computer.press([["win", "r"]])
        await asyncio.sleep(1.5)
        if (await computer.screenshot()).png == before:
            return {"ok": False, "detail": "the Run dialog did not open"}
        await computer.type_text(BOOTSTRAP)  # Unicode input leaves the setup script on the clipboard.
        await computer.press([["enter"]])
        deadline = time.monotonic() + REPLY_TIMEOUT
        while time.monotonic() < deadline:
            await asyncio.sleep(1)
            reply = clipboard(display)
            if reply.startswith(marker):
                await settle(computer)
                status = reply[len(marker):].strip()
                return {"ok": status == "ok", "detail": status}
        return {"ok": False, "detail": f"no reply within {REPLY_TIMEOUT}s"}
    finally:
        lock.release()


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main(sys.argv[1], sys.argv[2], json.loads(sys.stdin.read()))), ensure_ascii=False))
