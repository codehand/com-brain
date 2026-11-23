#!/usr/bin/env python3
"""Check that password rotation still revokes bearer and cookie JWTs."""

from http.cookies import SimpleCookie
import json
import runpy
import secrets
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


smoke = runpy.run_path("/tmp/llm-acl-smoke.py")
BASES = smoke["BASE"]
call = smoke["call"]


def credentials(base, email, password):
    form = urlencode({"username": email, "password": password}).encode()
    with urlopen(Request(base + "/api/v1/auth/login", data=form), timeout=30) as response:
        token = json.load(response)["access_token"]
        cookie = SimpleCookie(response.headers["Set-Cookie"])
        assert len(cookie) == 1
        name, morsel = next(iter(cookie.items()))
        return token, f"{name}={morsel.value}"


def verify(base, token, cookie, email, expected):
    for headers in ({"Authorization": f"Bearer {token}"}, {"Cookie": cookie}):
        request = Request(base + "/api/v1/auth/me", headers=headers)
        try:
            with urlopen(request, timeout=30) as response:
                assert response.status == expected and json.load(response)["email"] == email
        except HTTPError as error:
            assert error.code == expected, (base, error.code, expected)


def main():
    email = f"pggraph-jwt-{secrets.token_hex(6)}@example.com"
    old_password, new_password = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    status, user = call(BASES[0], "POST", "/api/v1/auth/register",
                        payload={"email": email, "password": old_password})
    assert status == 201, status
    old_token, old_cookie = credentials(BASES[0], email, old_password)
    for base in BASES:
        verify(base, old_token, old_cookie, email, 200)

    status, updated = call(BASES[0], "PATCH", "/api/v1/users/me", old_token,
                           payload={"password": new_password})
    assert status == 200 and updated["id"] == user["id"], status

    for base in BASES:
        verify(base, old_token, old_cookie, email, 401)
        status, _ = call(base, "POST", "/api/v1/auth/login",
                         form={"username": email, "password": old_password})
        assert status == 400, (base, status)
    new_token, new_cookie = credentials(BASES[1], email, new_password)
    for base in BASES:
        verify(base, new_token, new_cookie, email, 200)
    print("PASS bearer and cookie JWTs work on both APIs and are revoked by a password change", flush=True)


if __name__ == "__main__":
    main()
