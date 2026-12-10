import unittest

from accessible_ai.__main__ import validate_access_token, validate_public_url


class PublicUrlTests(unittest.TestCase):
    def test_valid_https_origins(self):
        for value in ("https://manu.wiphk.com", "https://example.com:8443/", "https://[::1]:8443"):
            with self.subTest(value=value):
                self.assertEqual(validate_public_url(value), value.rstrip("/"))

    def test_invalid_hosts_ports_and_non_origins(self):
        for value in ("https://:443", "https://example.com:abc", "https://example.com:70000", "https://example.com:0", "https://example.com:", "https://bad host.com", "https://[bad", "https://user:pass@example.com", "https://example.com/path", "https://example.com?query=1", "https://example.com#token=secret", "http://example.com"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "HTTPS origin"):
                    validate_public_url(value)


class AccessTokenTests(unittest.TestCase):
    def test_empty_token_keeps_local_mode(self):
        self.assertEqual(validate_access_token(""), "")

    def test_short_or_unsafe_tokens_are_rejected(self):
        for value in ("short", "x" * 15, "bad token", "bad/token", "bad?token", "tökén"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_access_token(value)

    def test_url_safe_token_is_returned(self):
        value = "A" * 16 + "-_09"
        self.assertEqual(validate_access_token(value), value)


import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from accessible_ai.__main__ import build_app, build_parser, check_hosted, data_paths

KEY = {"OPENROUTER_API_KEY": "sk-or-test"}


def parse(*args):
    options = build_parser().parse_args(list(args))
    options.token = ""
    return options


class DataPathTests(unittest.TestCase):
    def test_data_dir_holds_everything(self):
        paths = data_paths(parse("--data-dir", "/srv/data"))
        self.assertEqual(paths.photos, Path("/srv/data/photos"))
        self.assertEqual(paths.knowledge, Path("/srv/data/knowledge.json"))
        self.assertEqual(paths.recipients, Path("/srv/data/whatsapp-recipients.json"))
        self.assertEqual(paths.whatsapp_auth, Path("/srv/data/whatsapp-auth"))

    def test_item_flags_override_the_data_dir(self):
        paths = data_paths(parse("--data-dir", "/srv/data", "--photo-dir", "/p",
                                 "--knowledge-file", "/k.json"))
        self.assertEqual((paths.photos, paths.knowledge), (Path("/p"), Path("/k.json")))

    def test_default_stays_in_runtime_and_keeps_the_pc_whatsapp_session(self):
        paths = data_paths(parse())
        self.assertEqual(paths.photos.parent.name, ".runtime")
        self.assertIsNone(paths.whatsapp_auth)


class HostedOptionTests(unittest.TestCase):
    def test_hosted_turns_off_the_desktop(self):
        options = parse("--hosted", "--host", "127.0.0.1")
        with patch.dict(os.environ, KEY):
            check_hosted(options)
        self.assertTrue(options.no_desktop)

    def test_hosted_refuses_a_public_bind(self):
        with patch.dict(os.environ, KEY), self.assertRaisesRegex(ValueError, "loopback"):
            check_hosted(parse("--hosted", "--host", "0.0.0.0"))

    def test_hosted_needs_the_openrouter_key_unless_demo(self):
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}):
            with self.assertRaisesRegex(ValueError, "OPENROUTER_API_KEY"):
                check_hosted(parse("--hosted", "--host", "127.0.0.1"))
            check_hosted(parse("--hosted", "--host", "127.0.0.1", "--demo"))

    def test_without_hosted_nothing_changes(self):
        options = parse()
        check_hosted(options)
        self.assertFalse(options.no_desktop)


class HostedAppTests(unittest.TestCase):
    def test_hosted_app_uses_only_openrouter_and_never_looks_for_the_clis(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, KEY), \
                patch("accessible_ai.__main__.find_codex", side_effect=AssertionError("codex")), \
                patch("accessible_ai.__main__.find_claude", side_effect=AssertionError("claude")):
            options = parse("--hosted", "--host", "127.0.0.1", "--data-dir", folder)
            check_hosted(options)
            app = build_app(options)
            status = app.selector.status()
            self.assertEqual([item["id"] for item in status["providers"]], ["openrouter"])
            self.assertEqual(status["selected"], "openrouter")
            self.assertIsNone(app.chat_provider)
            self.assertEqual(app.owner.photos.directory, Path(folder) / "photos")
            self.assertEqual(app.owner.knowledge.path, Path(folder) / "knowledge.json")
            self.assertEqual(app.whatsapp.path, Path(folder) / "whatsapp-recipients.json")
            self.assertEqual(app.whatsapp.auth_dir, Path(folder) / "whatsapp-auth")
