import time
import unittest

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from accessible_ai.google_auth import GoogleLoginError, GoogleVerifier

CLIENT = "123-test.apps.googleusercontent.com"
OWNER = "owner@example.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def google_token(key=KEY, **changes):
    now = int(time.time())
    claims = {"iss": "https://accounts.google.com", "aud": CLIENT, "sub": "1234",
              "email": OWNER, "email_verified": True, "iat": now, "exp": now + 3600}
    claims.update(changes)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256")


class GoogleVerifierTests(unittest.TestCase):
    def setUp(self):
        self.verifier = GoogleVerifier(CLIENT, " Owner@Example.com ",
                                       signing_key=lambda token: KEY.public_key())

    def test_accepts_the_owners_token(self):
        self.assertEqual(self.verifier.owner(google_token()), OWNER)
        self.assertEqual(self.verifier.owner(google_token(email="OWNER@example.com")), OWNER)
        self.assertEqual(self.verifier.owner(google_token(iss="accounts.google.com")), OWNER)

    def test_rejects_everything_else(self):
        now = int(time.time())
        bad = [
            google_token(email="someone@example.com"),
            google_token(email_verified=False),
            google_token(email_verified="true"),
            google_token(email=None),
            google_token(aud="other-client"),
            google_token(iss="https://evil.example"),
            google_token(exp=now - 3600),
            google_token(sub=None),
            google_token(key=OTHER_KEY),  # not signed by Google's key
            jwt.encode({"aud": CLIENT, "email": OWNER}, "secret", algorithm="HS256"),
            "", None, "not.a.token", "x" * 9000,
        ]
        for token in bad:
            with self.assertRaises(GoogleLoginError, msg=str(token)[:40]):
                self.verifier.owner(token)

    def test_needs_configuration(self):
        for client, email in (("", OWNER), (CLIENT, ""), (None, None)):
            with self.assertRaises(ValueError):
                GoogleVerifier(client, email, signing_key=lambda token: KEY.public_key())

    def test_unreachable_keys_fail_closed(self):
        def broken(token):
            raise OSError("no network")
        verifier = GoogleVerifier(CLIENT, OWNER, signing_key=broken)
        with self.assertRaises(GoogleLoginError):
            verifier.owner(google_token())


class GoogleLoginSettingsTests(unittest.TestCase):
    def test_both_neither_or_a_clear_error(self):
        from accessible_ai.__main__ import google_login
        self.assertIsNone(google_login({}))
        verifier = google_login({"ACCESSIBLE_AI_GOOGLE_CLIENT_ID": CLIENT,
                                 "ACCESSIBLE_AI_OWNER_EMAIL": " Owner@Example.com "})
        self.assertEqual((verifier.client_id, verifier.owner_email), (CLIENT, OWNER))
        for half in ({"ACCESSIBLE_AI_GOOGLE_CLIENT_ID": CLIENT},
                     {"ACCESSIBLE_AI_OWNER_EMAIL": OWNER},
                     {"ACCESSIBLE_AI_GOOGLE_CLIENT_ID": CLIENT, "ACCESSIBLE_AI_OWNER_EMAIL": "nope"}):
            with self.assertRaises(ValueError):
                google_login(half)


if __name__ == "__main__":
    unittest.main()
