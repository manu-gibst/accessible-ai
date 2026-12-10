"""Restart the hosted app when it stops answering. Run every minute by accessible-ai-health.timer.

Opens one authenticated WebSocket on loopback and waits for the app's first status message.
On failure it restarts the service, at most MAX_RESTARTS times in WINDOW seconds, so a broken
deploy is reported instead of restarted forever. The token is read from the environment and
is never printed.
"""

import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from websockets.asyncio.client import connect

URL = "ws://127.0.0.1:18765/ws?preview=1"
STATE = "/var/lib/accessible-ai-health/restarts.json"
MAX_RESTARTS = 3
WINDOW = 15 * 60


async def probe(url, token, timeout=10.0):
    """None when the app sends its status in time; otherwise a short reason."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        async with asyncio.timeout(timeout):
            async with connect(url, additional_headers=headers, open_timeout=None) as websocket:
                message = json.loads(await websocket.recv())
    except TimeoutError:
        return f"no status within {timeout:g}s"
    except OSError as error:
        return f"cannot connect: {type(error).__name__}"
    except Exception as error:  # handshake refused, bad message, closed early
        return f"connection failed: {type(error).__name__}"
    if not isinstance(message, dict) or message.get("type") != "status":
        return "the first message was not a status"
    return None


def seconds_since_start(unit):
    """How long the unit has been active, or None when systemd cannot say (not active, not Linux)."""
    try:
        shown = subprocess.run(["systemctl", "show", unit, "-p", "ActiveEnterTimestampMonotonic",
                                "--value"], capture_output=True, text=True, timeout=5)
        started = int(shown.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if started <= 0:
        return None
    # systemd's monotonic timestamps and time.monotonic() share CLOCK_MONOTONIC on Linux.
    return time.monotonic() - started / 1_000_000


def may_restart(history, now):
    recent = [moment for moment in history if now - moment < WINDOW]
    return len(recent) < MAX_RESTARTS, recent


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=URL)
    parser.add_argument("--state", type=Path, default=Path(STATE))
    parser.add_argument("--unit", default="accessible-ai")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--grace", type=float, default=60.0,
                        help="Seconds after the service starts during which it is not restarted")
    options = parser.parse_args(argv)
    reason = asyncio.run(probe(options.url, os.environ.get("ACCESSIBLE_AI_TOKEN", ""),
                               options.timeout))
    if reason is None:
        print("healthy")
        return 0
    age = seconds_since_start(options.unit)
    if age is not None and age < options.grace:
        print(f"starting ({reason}); {options.unit} started {age:.0f}s ago, not restarting")
        return 0
    try:
        history = json.loads(options.state.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        history = []
    allowed, recent = may_restart(history, time.time())
    if not allowed:
        print(f"unhealthy ({reason}); already restarted {MAX_RESTARTS} times in 15 minutes, "
              "not restarting again", file=sys.stderr)
        return 2
    print(f"unhealthy ({reason}); restarting {options.unit}", file=sys.stderr)
    subprocess.run(["systemctl", "restart", options.unit], check=True)
    recent.append(time.time())
    options.state.parent.mkdir(parents=True, exist_ok=True)
    options.state.write_text(json.dumps(recent), encoding="utf-8")
    return 1


if __name__ == "__main__":
    sys.exit(main())
