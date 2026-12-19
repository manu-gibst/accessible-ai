"""Check the hosted path end to end: open an authenticated viewer WebSocket and send a large
message, as a phone photo would. The app answers it with an error and changes nothing.

Reads ACCESSIBLE_AI_TOKEN from the environment and never prints it. This is the check that
failed on 2026-12-10, when large messages could not get through the PC tunnel.
"""

import argparse
import asyncio
import json
import os
import sys
import time

from websockets.asyncio.client import connect


async def check(url, token, megabytes):
    started = time.monotonic()
    label = f"{megabytes:g} MB"
    try:
        async with asyncio.timeout(90):
            async with connect(f"{url}?preview=1&token={token}", max_size=None,
                               open_timeout=20) as websocket:
                connected = time.monotonic() - started
                await websocket.send(json.dumps({"type": "connectivity_check",
                                                 "pad": "x" * int(megabytes * 1_000_000)}))
                while True:
                    message = json.loads(await websocket.recv())
                    if message.get("type") == "error":
                        break
    except TimeoutError:
        return False, f"{label}: no answer within 90s"
    except Exception as error:  # never include the URL: it carries the token
        return False, f"{label}: failed after {time.monotonic() - started:.1f}s ({type(error).__name__})"
    total = time.monotonic() - started
    return True, f"{label}: connected in {connected:.1f}s, answered in {total:.1f}s"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="wss://manu.wiphk.com/ws")
    parser.add_argument("--megabytes", type=float, default=4)
    options = parser.parse_args(argv)
    token = os.environ.get("ACCESSIBLE_AI_TOKEN", "")
    if not token:
        parser.error("Set ACCESSIBLE_AI_TOKEN in the environment.")
    ok, report = asyncio.run(check(options.url, token, options.megabytes))
    print(("OK   " if ok else "FAIL ") + report)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
