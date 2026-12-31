"""Interactive SSH setup. OpenSSH owns the jump route and authentication."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys


def probe(args):
    try:
        return subprocess.run(["ssh", *args], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=10).returncode == 0
    except subprocess.TimeoutExpired:
        raise SystemExit("SSH probe timed out. Check VPN and the existing SSH master before retrying ae connect.")


def connect(host):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", host):
        raise SystemExit("Provide a destination SSH alias in AE_HOST.")
    config = subprocess.check_output(["ssh", "-G", host], text=True, timeout=10)
    if not re.search(r"^controlpath (?!none$).+", config, re.M):
        raise SystemExit("Configure ControlPath in your SSH host entry and retry ae connect.")
    if probe(["-O", "check", host]):
        if probe(["-o", "BatchMode=yes", "-o", "ProxyCommand=false", host, "true"]):
            print("Shared SSH connection verified.")
            return
        raise SystemExit("Existing master failed the remote check. Check VPN and close the stale session.")
    command = ["ssh", "-MN", "-o", "ControlPersist=48h", "-o", "ServerAliveInterval=30",
               "-o", "ServerAliveCountMax=6", "-o", "StrictHostKeyChecking=yes",
               "-o", "ConnectTimeout=240", host]
    if sys.platform == "darwin":
        script = '''on run argv
tell application "Terminal"
    activate
    do script (item 1 of argv)
end tell
end run'''
        subprocess.run(["osascript", "-e", script, shlex.join(command)], check=True, timeout=30)
        print("Complete SSH authentication in Terminal. Run ae connect again to verify.")
    elif sys.stdin.isatty():
        os.execvp("ssh", command)
    else:
        raise SystemExit("Run in an interactive terminal: " + shlex.join(command))


def main(path, mode):
    if mode == "ask":
        if not sys.stdin.isatty():
            print("For VPN access, configure AE_HOST and run ae connect after connecting your VPN.")
            return
        answer = input("Does cluster access require a VPN? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            return
        mode = "host:" + input("Destination SSH alias with the jump route configured: ").strip()
    text = path.read_text()
    match = re.search(r'''(?m)^AE_HOST=["']?([a-zA-Z0-9._-]+)["']?[ \t]*(?:#.*)?$''', text)
    if not match:
        raise SystemExit("Configure a literal SSH alias in AE_HOST before running ae connect.")
    host = match[1]
    if mode.startswith("host:"):
        host = mode[5:]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", host):
            raise SystemExit("Invalid SSH alias. Set AE_HOST and retry ae connect.")
        path.write_text(text[:match.start(1)] + host + text[match.end(1):])
        if sys.stdin.isatty():
            input("Connect your VPN using the approved client, then press Return. ")
    connect(host)


if __name__ == "__main__":
    try:
        main(Path(sys.argv[1]), sys.argv[2])
    except (OSError, subprocess.SubprocessError, EOFError) as error:
        raise SystemExit(f"Login setup failed ({error}). Retry with ae connect.")
