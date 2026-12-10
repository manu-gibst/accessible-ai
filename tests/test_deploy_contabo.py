import os
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from websockets.asyncio.server import serve

from accessible_ai.__main__ import build_parser, check_hosted
from accessible_ai.server import Application
from accessible_ai.state import ResponseState

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy" / "contabo"
sys.path.insert(0, str(ROOT / "scripts"))
import check_public_ws  # noqa: E402


def unit_value(text, key):
    return [line.split("=", 1)[1] for line in text.splitlines() if line.startswith(key + "=")]


class ServiceFileTests(unittest.TestCase):
    def test_service_command_is_a_valid_hosted_command(self):
        unit = (DEPLOY / "accessible-ai.service").read_text(encoding="utf-8")
        command = shlex.split(unit_value(unit, "ExecStart")[0])
        self.assertEqual(command[:3], ["/opt/accessible-ai/.venv/bin/python", "-m", "accessible_ai"])
        options = build_parser().parse_args(command[3:])
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}):
            check_hosted(options)
        self.assertTrue(options.hosted and options.manual_camera_submit)
        self.assertEqual((options.host, options.port), ("127.0.0.1", 18765))
        self.assertEqual(options.public_url, "https://manu.wiphk.com")
        self.assertEqual(unit_value(unit, "ReadWritePaths"), [str(options.data_dir).replace("\\", "/")])
        self.assertEqual(unit_value(unit, "User"), ["accessible-ai"])
        self.assertIn("always", unit_value(unit, "Restart"))

    def test_health_unit_runs_the_health_script_every_minute(self):
        service = (DEPLOY / "accessible-ai-health.service").read_text(encoding="utf-8")
        timer = (DEPLOY / "accessible-ai-health.timer").read_text(encoding="utf-8")
        self.assertIn("/opt/accessible-ai/scripts/health_check.py", unit_value(service, "ExecStart")[0])
        self.assertEqual(unit_value(timer, "OnUnitActiveSec"), ["1min"])

    def test_env_example_holds_no_secrets(self):
        for line in (DEPLOY / "env.example").read_text(encoding="utf-8").splitlines():
            if line and not line.startswith("#"):
                self.assertRegex(line, r"^[A-Z_]+=$", line)

    def test_linux_files_use_unix_line_endings(self):
        for name in ("install.sh", "accessible-ai.service", "accessible-ai-health.service",
                     "accessible-ai-health.timer", "env.example"):
            self.assertNotIn(b"\r", (DEPLOY / name).read_bytes(), name)

    @unittest.skipUnless(shutil.which("bash"), "bash not available")
    def test_install_script_parses(self):
        subprocess.run(["bash", "-n", "install.sh"], cwd=DEPLOY, check=True)  # relative: WSL bash cannot read C:\ paths


class PublicCheckTests(unittest.IsolatedAsyncioTestCase):
    TOKEN = "public-check-token-1234"

    async def test_large_message_reaches_the_app_and_is_answered(self):
        app = Application(ResponseState(), None, token=self.TOKEN)
        server = await serve(app.connection, "127.0.0.1", 0, process_request=app.http_request,
                             max_size=14 * 1024 * 1024)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/ws"
        ok, report = await check_public_ws.check(url, self.TOKEN, 4)
        self.assertTrue(ok, report)
        self.assertNotIn(self.TOKEN, report)
        self.assertRegex(report, r"4 MB")

    async def test_wrong_token_fails_without_printing_it(self):
        app = Application(ResponseState(), None, token=self.TOKEN)
        server = await serve(app.connection, "127.0.0.1", 0, process_request=app.http_request)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/ws"
        ok, report = await check_public_ws.check(url, "wrong-token-123456", 0.01)
        self.assertFalse(ok)
        self.assertNotIn("wrong-token-123456", report)
