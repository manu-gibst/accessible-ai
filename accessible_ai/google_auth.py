"""Checks a Google Sign-In ID token for the owner's admin login.

The admin page gets the token from Google Identity Services and sends it once in the admin
WebSocket handshake. Only a token signed by Google, issued for our client ID, unexpired, with a
verified email equal to the configured owner email is accepted. Never log the token.
"""

import jwt

GOOGLE_CERTS = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
LEEWAY = 60  # seconds of clock difference allowed


class GoogleLoginError(ValueError):
    pass


class GoogleVerifier:
    def __init__(self, client_id, owner_email, signing_key=None):
        """`signing_key(token)` returns the public key for a token; tests pass their own."""
        if not client_id or not owner_email:
            raise ValueError("Google login needs a client ID and an owner email.")
        self.client_id = client_id
        self.owner_email = owner_email.strip().lower()
        if signing_key is None:
            keys = jwt.PyJWKClient(GOOGLE_CERTS, cache_keys=True, lifespan=6 * 3600, timeout=10)
            signing_key = lambda token: keys.get_signing_key_from_jwt(token).key  # noqa: E731
        self.signing_key = signing_key

    def owner(self, token):
        """The owner email when `token` is the owner's valid Google ID token. Blocking (it may
        fetch Google's keys), so call it from a thread. Raises GoogleLoginError otherwise."""
        if not isinstance(token, str) or not token or len(token) > 8192:
            raise GoogleLoginError("Google sign-in failed.")
        try:
            claims = jwt.decode(
                token, self.signing_key(token), algorithms=["RS256"], audience=self.client_id,
                issuer=GOOGLE_ISSUERS, leeway=LEEWAY,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]})
        except Exception:  # bad signature, wrong audience, expired, unreachable keys, ...
            raise GoogleLoginError("Google sign-in failed.") from None
        email = str(claims.get("email", "")).strip().lower()
        if claims.get("email_verified") is not True or email != self.owner_email:
            raise GoogleLoginError("This Google account is not the owner.")
        return email
