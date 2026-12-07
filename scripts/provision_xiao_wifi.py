"""Save Wi-Fi, server, TLS, and access-token settings on the XIAO over USB.

Secrets are read with getpass or taken from the environment, sent to the board,
and never printed or written to disk by this script. Close the USB camera
dashboard first.
"""

from __future__ import annotations

import argparse
from getpass import getpass
import os
import re
import time

import serial


TOKEN_MIN_LENGTH = 16
TOKEN_MAX_LENGTH = 128
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]+")


def provisioning_commands(ssid, password, host, port, secure, token):
    commands = []
    if ssid:
        commands.append((f"wifi {ssid}|{password}\n", "OK Wi-Fi saved"))
    if host:
        commands.extend((
            (f"server {host}\n", "OK server saved"),
            (f"port {port}\n", "OK port saved"),
            (f"tls {'on' if secure else 'off'}\n", f"OK tls {'on' if secure else 'off'}"),
        ))
        if token:
            commands.append((f"token {token}\n", "OK token saved"))
    return commands


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device-port", default="COM3")
    parser.add_argument("--ssid", help="Saved Wi-Fi SSID; required unless --keep-wifi")
    parser.add_argument("--host", help="Tunnel or PC host; omit for Wi-Fi-only setup")
    parser.add_argument("--server-port", type=int, help="Defaults to 443 with --secure, otherwise 8765")
    parser.add_argument("--secure", action="store_true", help="Use wss:// (TLS)")
    parser.add_argument("--token", action="store_true", help="Send the access token (ACCESSIBLE_AI_TOKEN or hidden prompt)")
    parser.add_argument("--keep-wifi", action="store_true", help="Leave the saved Wi-Fi credentials unchanged")
    args = parser.parse_args()

    if args.keep_wifi:
        if not args.host:
            parser.error("--host is required with --keep-wifi")
        ssid = ""
        password = ""
    else:
        if not args.ssid:
            parser.error("--ssid is required unless --keep-wifi is used")
        if not 1 <= len(args.ssid.encode("utf-8")) <= 32:
            parser.error("SSID must be 1-32 bytes")
        ssid = args.ssid
        password = getpass("Hotspot password (hidden): ")
        if not 8 <= len(password.encode("utf-8")) <= 63 or "\n" in password or "\r" in password:
            parser.error("password must be 8-63 bytes and contain no newline")
    port = args.server_port if args.server_port is not None else (443 if args.secure else 8765)
    if not 1 <= port <= 65535:
        parser.error("server port must be 1-65535")
    if args.host and any(character in args.host for character in "\r\n| "):
        parser.error("host cannot contain a space, pipe, or newline")
    token = ""
    if args.token:
        if not args.host:
            parser.error("--token requires --host")
        token = os.environ.get("ACCESSIBLE_AI_TOKEN", "")
        if not token:
            token = getpass("Access token (hidden): ")
        if not TOKEN_MIN_LENGTH <= len(token) <= TOKEN_MAX_LENGTH or not TOKEN_PATTERN.fullmatch(token):
            parser.error("token must be 16-128 URL-safe characters")
    if args.secure and not token:
        parser.error("--secure requires --token")
    if not ssid and not args.host:
        parser.error("nothing to provision")

    with serial.Serial(args.device_port, 115200, timeout=0.2, write_timeout=2) as board:
        time.sleep(2)  # Opening USB serial may reset the XIAO.
        board.reset_input_buffer()
        commands = provisioning_commands(ssid, password, args.host, port, args.secure, token)
        for command, expected in commands:
            board.write(command.encode("utf-8"))
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                line = board.readline().decode("utf-8", errors="replace").strip()
                if line == expected:
                    print(expected)
                    break
                if line.startswith("ERR "):
                    raise RuntimeError(line)
            else:
                raise TimeoutError(f"Board did not confirm: {expected}")
        board.write(b"status\n")
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            line = board.readline().decode("utf-8", errors="replace").strip()
            if line.startswith("camera="):
                print(line)
                break


if __name__ == "__main__":
    main()
