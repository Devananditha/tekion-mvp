"""RS256 tokens verified through a JWKS endpoint (the OIDC path Tekion's identity provider would use)."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from pravex.api.auth import _jwks_client, verify_jwt_token
from pravex.domain.errors import AuthenticationError, PolicyDeniedError

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _jwk() -> dict:
    d = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    return d | {"kid": "k1", "use": "sig", "alg": "RS256"}


@pytest.fixture(scope="module")
def jwks_url() -> str:
    body = json.dumps({"keys": [_jwk()]}).encode()

    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a: object) -> None:
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/.well-known/jwks.json"
    srv.shutdown()
    _jwks_client.cache_clear()


def _tok(key: object, alg: str = "RS256", kid: str = "k1", **over: object) -> str:
    now = int(time.time())
    claims = {"sub": "u", "role": "service_manager", "tenant_id": "t", "rooftop_id": "r", "iss": "iss", "aud": "aud", "iat": now, "exp": now + 300} | over
    return jwt.encode(claims, key, algorithm=alg, headers={"kid": kid})


def test_rs256_via_jwks_is_accepted(jwks_url: str) -> None:
    p = verify_jwt_token(_tok(KEY), secret="", issuer="iss", audience="aud", algorithm="RS256", jwks_url=jwks_url)
    assert p.sub == "u" and p.tenant_id == "t"


def test_wrong_key_and_algorithm_confusion_are_rejected(jwks_url: str) -> None:
    with pytest.raises(AuthenticationError):
        verify_jwt_token(_tok(OTHER), secret="", issuer="iss", audience="aud", algorithm="RS256", jwks_url=jwks_url)
    # an HS256 token "signed" with the public key must not pass an RS256 deployment
    pub_pem = KEY.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    with pytest.raises((AuthenticationError, PolicyDeniedError)):
        forged = jwt.encode({"sub": "x"}, pub_pem.decode()[:40], algorithm="HS256", headers={"kid": "k1"})
        verify_jwt_token(forged, secret="", issuer="iss", audience="aud", algorithm="RS256", jwks_url=jwks_url)


def test_expired_and_wrong_audience_are_rejected(jwks_url: str) -> None:
    with pytest.raises(AuthenticationError):
        verify_jwt_token(_tok(KEY, exp=int(time.time()) - 5), secret="", issuer="iss", audience="aud", algorithm="RS256", jwks_url=jwks_url)
    with pytest.raises(AuthenticationError):
        verify_jwt_token(_tok(KEY, aud="someone-else"), secret="", issuer="iss", audience="aud", algorithm="RS256", jwks_url=jwks_url)
