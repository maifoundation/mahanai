"""Google ecosystem sign-in for MahanAI (/google-ecosystem).

OAuth 2.0 authorization-code + PKCE via a loopback redirect. Credentials are
stored only on this device, in ``google_credentials.json`` next to the MahanAI
config file (mode 0600). Multiple accounts are supported for switching.

A Google OAuth *Desktop app* client is required. Provide it with the env vars
MAHANAI_GOOGLE_CLIENT_ID / MAHANAI_GOOGLE_CLIENT_SECRET, or enter it in the menu
(saved locally).
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import secrets
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

import httpx

from . import colors as C
from .config import config_file_path

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
DEFAULT_SCOPES = ["openid", "email", "profile"]
EXPIRY_SKEW_S = 60


class GoogleAuthError(Exception):
    pass


def store_path() -> Path:
    return config_file_path().parent / "google_credentials.json"


def _load() -> dict:
    p = store_path()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save(data: dict) -> None:
    p = store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, p)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


def client_config() -> tuple[str, str]:
    cid = os.environ.get("MAHANAI_GOOGLE_CLIENT_ID", "").strip()
    sec = os.environ.get("MAHANAI_GOOGLE_CLIENT_SECRET", "").strip()
    if cid:
        return cid, sec
    c = _load().get("client", {})
    return c.get("id", ""), c.get("secret", "")


def set_client(cid: str, secret: str) -> None:
    data = _load()
    data["client"] = {"id": cid.strip(), "secret": secret.strip()}
    _save(data)


def accounts() -> dict[str, dict]:
    return _load().get("accounts", {})


def active_email() -> str | None:
    data = _load()
    active = data.get("active")
    return active if active in data.get("accounts", {}) else None


def switch(email: str) -> None:
    data = _load()
    if email not in data.get("accounts", {}):
        raise GoogleAuthError(f"No signed-in account {email!r}.")
    data["active"] = email
    _save(data)


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _wait_for_code(state: str, timeout: int = 180) -> tuple[str, int, threading.Event, dict]:
    result: dict = {}
    done = threading.Event()

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if "code" in q or "error" in q:
                if q.get("state", [""])[0] != state:
                    result["error"] = "state mismatch"
                elif "error" in q:
                    result["error"] = q["error"][0]
                else:
                    result["code"] = q["code"][0]
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                msg = "Signed in. You can close this tab." if "code" in result else "Sign-in failed."
                self.wfile.write(f"<h2>MahanAI: {msg}</h2>".encode())
                done.set()
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    result["_srv"] = srv
    return "", srv.server_address[1], done, result


def login(scopes: list[str] | None = None) -> str:
    cid, secret = client_config()
    if not cid:
        raise GoogleAuthError("No Google OAuth client configured. Choose 'Configure OAuth client' first.")
    from .google_tools import SCOPES as _ECOSYSTEM_SCOPES

    scopes = list(dict.fromkeys(DEFAULT_SCOPES + _ECOSYSTEM_SCOPES + (scopes or [])))
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(16)
    _, port, done, result = _wait_for_code(state)
    redirect = f"http://127.0.0.1:{port}"
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": cid, "redirect_uri": redirect, "response_type": "code",
        "scope": " ".join(scopes), "state": state, "code_challenge": challenge,
        "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent select_account",
    })
    print(f"{C.DIM}Opening browser. If it doesn't open, visit:{C.RST}\n{url}\n")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        if not done.wait(180):
            raise GoogleAuthError("Timed out waiting for browser sign-in (3 min).")
    finally:
        result["_srv"].shutdown()
    if "error" in result:
        raise GoogleAuthError(f"Google sign-in failed: {result['error']}")
    tok = _token_request({
        "client_id": cid, "client_secret": secret, "code": result["code"],
        "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": redirect,
    })
    if "refresh_token" not in tok:
        raise GoogleAuthError("Google did not return a refresh token; revoke app access and retry.")
    try:
        info = httpx.get(USERINFO_URL, headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=15).json()
    except httpx.HTTPError as e:
        raise GoogleAuthError(f"Could not fetch account profile: {e}") from e
    email = info.get("email")
    if not email:
        raise GoogleAuthError("Google did not return an email address.")
    data = _load()
    data.setdefault("accounts", {})[email] = {
        "name": info.get("name", ""),
        "refresh_token": tok["refresh_token"],
        "access_token": tok["access_token"],
        "expires_at": time.time() + int(tok.get("expires_in", 3600)),
        "scopes": tok.get("scope", " ".join(scopes)).split(),
    }
    data["active"] = email
    _save(data)
    return email


def _token_request(payload: dict) -> dict:
    try:
        r = httpx.post(TOKEN_URL, data=payload, timeout=20)
    except httpx.HTTPError as e:
        raise GoogleAuthError(f"Network error contacting Google: {e}") from e
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200:
        err = body.get("error", f"HTTP {r.status_code}")
        if err == "invalid_grant":
            raise GoogleAuthError("Credentials expired or revoked. Sign in again via /google-ecosystem.")
        raise GoogleAuthError(f"Token request failed: {err} {body.get('error_description', '')}".strip())
    return body


def get_access_token(email: str | None = None) -> str:
    """Return a valid access token for the (active) account, refreshing if needed."""
    data = _load()
    email = email or data.get("active")
    acct = data.get("accounts", {}).get(email or "")
    if not acct:
        raise GoogleAuthError("Not signed in to Google. Run /google-ecosystem to sign in.")
    if acct.get("expires_at", 0) - EXPIRY_SKEW_S > time.time():
        return acct["access_token"]
    cid, secret = client_config()
    if not cid:
        raise GoogleAuthError("OAuth client missing; cannot refresh. Configure it in /google-ecosystem.")
    tok = _token_request({
        "client_id": cid, "client_secret": secret,
        "refresh_token": acct["refresh_token"], "grant_type": "refresh_token",
    })
    acct["access_token"] = tok["access_token"]
    acct["expires_at"] = time.time() + int(tok.get("expires_in", 3600))
    _save(data)
    return acct["access_token"]


def signout(email: str | None = None, revoke: bool = True) -> str:
    data = _load()
    email = email or data.get("active")
    acct = data.get("accounts", {}).get(email or "")
    if not acct:
        raise GoogleAuthError("No account to sign out.")
    if revoke:
        try:
            httpx.post(REVOKE_URL, data={"token": acct["refresh_token"]}, timeout=10)
        except httpx.HTTPError:
            pass  # best effort; local credentials are removed regardless
    del data["accounts"][email]
    if data.get("active") == email:
        data["active"] = next(iter(data["accounts"]), None)
    _save(data)
    return email


def status_lines() -> list[str]:
    accts = accounts()
    cid, _ = client_config()
    out = [f"OAuth client: {'configured' if cid else 'NOT configured'}",
           f"Credential store: {store_path()}"]
    if not accts:
        out.append("Not signed in.")
        return out
    active = active_email()
    for email, a in accts.items():
        left = int(a.get("expires_at", 0) - time.time())
        tok = "access token valid" if left > 0 else "access token expired (auto-refresh on use)"
        out.append(f"{'●' if email == active else '○'} {email}  [{tok}]")
    return out


def menu() -> None:
    """Interactive /google-ecosystem menu."""
    while True:
        print(f"\n{C.OK}Google Ecosystem{C.RST}")
        for ln in status_lines():
            print(f"  {ln}")
        print("\n  1) Sign in / add account\n  2) Switch account\n  3) Check credentials (refresh test)\n"
              "  4) Sign out\n  5) Configure OAuth client\n  q) Back")
        try:
            ch = input("> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        try:
            if ch in ("q", "", "back"):
                return
            elif ch == "1":
                print(f"{C.OK}Signed in as {login()}{C.RST}")
            elif ch == "2":
                emails = list(accounts())
                if not emails:
                    raise GoogleAuthError("No accounts. Sign in first.")
                for i, e in enumerate(emails, 1):
                    print(f"  {i}) {e}")
                sel = input("Account number: ").strip()
                if not sel.isdigit() or not 1 <= int(sel) <= len(emails):
                    raise GoogleAuthError("Invalid selection.")
                switch(emails[int(sel) - 1])
                print(f"{C.OK}Switched to {emails[int(sel) - 1]}{C.RST}")
            elif ch == "3":
                get_access_token()
                print(f"{C.OK}Credentials OK for {active_email()}.{C.RST}")
            elif ch == "4":
                e = active_email()
                if not e:
                    raise GoogleAuthError("Not signed in.")
                if input(f"Sign out {e}? [y/N] ").strip().lower() == "y":
                    print(f"{C.OK}Signed out {signout()}.{C.RST}")
            elif ch == "5":
                cid = input("Client ID: ").strip()
                sec = input("Client secret: ").strip()
                if not cid:
                    raise GoogleAuthError("Client ID required.")
                set_client(cid, sec)
                print(f"{C.OK}Saved locally.{C.RST}")
            else:
                print(f"{C.ERR}Unknown option.{C.RST}")
        except GoogleAuthError as e:
            print(f"{C.ERR}{e}{C.RST}")
