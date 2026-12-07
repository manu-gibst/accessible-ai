import unittest

from scripts.provision_xiao_wifi import provisioning_commands


class ProvisioningCommandTests(unittest.TestCase):
    def test_secure_commands_include_tls_and_token(self):
        commands = provisioning_commands(
            "hotspot", "password123", "example.trycloudflare.com", 443, True, "A" * 16
        )
        self.assertEqual([command for command, _ in commands], [
            "wifi hotspot|password123\n",
            "server example.trycloudflare.com\n",
            "port 443\n",
            "tls on\n",
            "token AAAAAAAAAAAAAAAA\n",
        ])
        self.assertEqual([expected for _, expected in commands], [
            "OK Wi-Fi saved",
            "OK server saved",
            "OK port saved",
            "OK tls on",
            "OK token saved",
        ])

    def test_keep_wifi_commands_skip_credentials(self):
        commands = provisioning_commands(
            "", "", "manu.wiphk.com", 443, True, "B" * 16
        )
        self.assertEqual([command for command, _ in commands], [
            "server manu.wiphk.com\n",
            "port 443\n",
            "tls on\n",
            "token BBBBBBBBBBBBBBBB\n",
        ])

    def test_plain_setup_does_not_send_tls_or_token(self):
        commands = provisioning_commands(
            "hotspot", "password123", "192.168.1.10", 8765, False, ""
        )
        self.assertEqual([command for command, _ in commands], [
            "wifi hotspot|password123\n",
            "server 192.168.1.10\n",
            "port 8765\n",
            "tls off\n",
        ])


if __name__ == "__main__":
    unittest.main()
