"""Run Accessible AI on this PC with a loopback-only reverse SSH connector.

The Contabo Nginx site and Cloudflare Worker must be configured separately.
This launcher does not deploy, modify DNS, or change the VPS.
"""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import time

if __package__:
    from .host_cloudflare import APP_PAGE_MARKERS, access_token, require_free_port, start_with_output, wait_for_app
    from .processes import start_managed, stop
else:
    from host_cloudflare import APP_PAGE_MARKERS, access_token, require_free_port, start_with_output, wait_for_app
    from processes import start_managed, stop


ROOT = Path(__file__).resolve().parents[1]
PUBLIC_URL = "https://manu.wiphk.com"
REMOTE_URL = "http://127.0.0.1:18765/"


def ssh_command():
    return [
        "ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=3", "-N",
        "-R", "127.0.0.1:18765:127.0.0.1:8765", "contabo",
    ]


def remote_app_ready():
    result = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "contabo",
         "curl", "--fail", "--silent", "--show-error", "--max-time", "4", REMOTE_URL],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=12, check=False,
    )
    return result.returncode == 0 and any(marker in result.stdout for marker in APP_PAGE_MARKERS)


def wait_for_remote(app, connector, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if app.poll() is not None:
            raise RuntimeError("The desktop app stopped before the connector was ready.")
        if connector.poll() is not None:
            raise RuntimeError("SSH connector stopped; check the contabo alias and remote port 18765.")
        try:
            if remote_app_ready():
                return
        except (OSError, subprocess.TimeoutExpired):
            pass
        time.sleep(1)
    raise TimeoutError("Contabo could not reach the desktop app through the SSH connector.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--no-desktop", action="store_true")
    parser.add_argument("--manual-camera-submit", action="store_true")
    parser.add_argument("--model", help="Codex model")
    options = parser.parse_args()
    app = connector = None
    try:
        require_free_port()
        token = access_token()
        environment = os.environ.copy()
        for name in tuple(environment):
            if name.startswith("CLOUDFLARE_API_TOKEN") or name == "TUNNEL_TOKEN":
                environment.pop(name)
        environment["PYTHONIOENCODING"] = "utf-8"
        environment["ACCESSIBLE_AI_TOKEN"] = token
        command = [sys.executable, "-m", "accessible_ai", "--host", "127.0.0.1",
                   "--public-url", PUBLIC_URL]
        if options.demo:
            command.append("--demo")
        if options.no_desktop:
            command.append("--no-desktop")
        if options.manual_camera_submit:
            command.append("--manual-camera-submit")
        if options.model:
            command.extend(["--model", options.model])
        app = start_with_output(command, cwd=ROOT, env=environment,
                                creationflags=0x08000000 if os.name == "nt" else 0)
        wait_for_app(app)
        connector = start_managed(ssh_command(), cwd=ROOT, env=environment,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  creationflags=0x08000000 if os.name == "nt" else 0)
        wait_for_remote(app, connector)
        print("Contabo loopback connector ready. Check public DNS, TLS, and Worker separately.", flush=True)
        print(f"Configured public URL: {PUBLIC_URL}/ (requires the live route).", flush=True)
        print("Keep this terminal running. Ctrl+C stops the desktop app and SSH connector.", flush=True)
        while True:
            if app.poll() is not None or connector.poll() is not None:
                raise RuntimeError("Desktop app or SSH connector stopped.")
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    except Exception as error:
        print(f"Hosting failed: {error}", file=sys.stderr, flush=True)
        return 1
    finally:
        stop(connector)
        stop(app)
        if app is not None:
            app._output_thread.join(timeout=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
