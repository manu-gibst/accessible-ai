import asyncio
import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from websockets.asyncio.server import serve

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import health_check  # noqa: E402

TOKEN = "health-check-token-1234"


class ProbeTests(unittest.IsolatedAsyncioTestCase):
    async def serve_with(self, handler):
        server = await serve(handler, "127.0.0.1", 0)
        self.addAsyncCleanup(self.close, server)
        return f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/ws?preview=1"

    async def close(self, server):
        server.close()
        await server.wait_closed()

    async def test_status_message_means_healthy(self):
        seen = {}

        async def healthy(websocket):
            seen["auth"] = websocket.request.headers.get("Authorization")
            await websocket.send(json.dumps({"type": "status", "phase": "idle"}))
            await asyncio.sleep(1)

        url = await self.serve_with(healthy)
        self.assertIsNone(await health_check.probe(url, TOKEN, timeout=5))
        self.assertEqual(seen["auth"], f"Bearer {TOKEN}")

    async def test_silent_server_times_out(self):
        async def silent(websocket):
            await asyncio.sleep(5)

        url = await self.serve_with(silent)
        reason = await health_check.probe(url, TOKEN, timeout=0.5)
        self.assertIn("no status", reason)
        self.assertNotIn(TOKEN, reason)

    async def test_refused_connection_is_reported(self):
        with socket.socket() as spare:
            spare.bind(("127.0.0.1", 0))
            port = spare.getsockname()[1]
        reason = await health_check.probe(f"ws://127.0.0.1:{port}/ws", TOKEN, timeout=10)
        self.assertIn("cannot connect", reason)


class BudgetTests(unittest.TestCase):
    def test_three_restarts_in_fifteen_minutes_is_the_limit(self):
        now = 10_000.0
        self.assertTrue(health_check.may_restart([now - 60, now - 120], now)[0])
        self.assertFalse(health_check.may_restart([now - 60, now - 120, now - 180], now)[0])
        allowed, recent = health_check.may_restart([now - 16 * 60, now - 60], now)
        self.assertTrue(allowed)
        self.assertEqual(recent, [now - 60])


class MainTests(unittest.TestCase):
    def run_main(self, reason, history, age=None):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder) / "restarts.json"
            if history is not None:
                state.write_text(json.dumps(history), encoding="utf-8")

            async def fake_probe(url, token, timeout=10.0):
                return reason

            with patch.object(health_check, "probe", fake_probe), \
                    patch.object(health_check, "seconds_since_start", return_value=age), \
                    patch.object(health_check.subprocess, "run") as run, \
                    patch.dict("os.environ", {"ACCESSIBLE_AI_TOKEN": TOKEN}):
                code = health_check.main(["--state", str(state)])
            saved = json.loads(state.read_text(encoding="utf-8")) if state.exists() else None
            return code, run, saved

    def test_healthy_does_nothing(self):
        code, run, saved = self.run_main(None, None)
        self.assertEqual(code, 0)
        run.assert_not_called()
        self.assertIsNone(saved)

    def test_unhealthy_restarts_and_records_it(self):
        code, run, saved = self.run_main("no status within 10s", [])
        self.assertEqual(code, 1)
        run.assert_called_once_with(["systemctl", "restart", "accessible-ai"], check=True)
        self.assertEqual(len(saved), 1)

    def test_a_service_still_starting_is_not_restarted(self):
        code, run, saved = self.run_main("cannot connect: ConnectionRefusedError", [], age=5)
        self.assertEqual(code, 0)
        run.assert_not_called()
        self.assertEqual(saved, [])

    def test_a_service_running_past_the_grace_period_is_restarted(self):
        code, run, _ = self.run_main("no status within 10s", [], age=600)
        self.assertEqual(code, 1)
        run.assert_called_once_with(["systemctl", "restart", "accessible-ai"], check=True)

    def test_budget_used_up_stops_restarting(self):
        import time
        now = time.time()
        code, run, _ = self.run_main("no status within 10s", [now - 30, now - 60, now - 90])
        self.assertEqual(code, 2)
        run.assert_not_called()
