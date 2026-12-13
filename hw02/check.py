"""Проверка входа в административную консоль по Authorization Code с PKCE
Необязательный для задания скриптик, но полезный для отладки.
"""

import base64
import hashlib
import html
import json
import re
import secrets
import socket
import ssl
from http.client import HTTPSConnection
from pathlib import Path
from urllib import request as http
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit

ROOT = Path(__file__).resolve().parent
HOST = "keycloak.localhost"
BASE = f"https://{HOST}:8443"
REALM = BASE + "/realms/master"
CONSOLE = BASE + "/admin/master/console/"
CLIENT = "security-admin-console"
TLS = ssl.create_default_context(cafile=str(ROOT / ".local/ca.crt"))


class LocalConnection(HTTPSConnection):

    def connect(self):
        sock = socket.create_connection(("127.0.0.1", 8443), timeout=10)
        self.sock = TLS.wrap_socket(sock, server_hostname=HOST)


class LocalHTTPS(http.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(LocalConnection, req)


class LocalRedirects(http.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check(newurl.startswith(BASE + "/"), "Перенаправление за пределы стенда")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def check(ok, message):
    if not ok:
        raise SystemExit(message)


browser = http.build_opener(
    http.ProxyHandler({}), LocalHTTPS(), LocalRedirects(), http.HTTPCookieProcessor()
)


def request(url, data=None, token=None):
    check(url.startswith(BASE + "/"), "Неожиданный адрес запроса")
    req = http.Request(url)
    if data is not None:
        req.data = urlencode(data).encode()
        req.add_header("Origin", BASE)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    return browser.open(req, timeout=10)


with request(BASE + "/") as page:
    check(page.url == CONSOLE, "Неверный адрес консоли")
    check(b"Keycloak Administration UI" in page.read(), "Консоль недоступна")

metadata = json.load(request(REALM + "/.well-known/openid-configuration"))
check(metadata["issuer"] == REALM, "Неверный issuer")
oidc = REALM + "/protocol/openid-connect/"
for key, path in [("authorization_endpoint", "auth"), ("token_endpoint", "token"),
                  ("end_session_endpoint", "logout")]:
    check(metadata[key] == oidc + path, "Неверный адрес " + key)
print("HTTPS, консоль и адреса OpenID Connect проверены")

admin_url = BASE + "/admin/realms/master"
try:
    request(admin_url)
except HTTPError as e:
    check(e.code == 401, f"Без токена получен HTTP {e.code}")
else:
    raise SystemExit("Admin REST API доступен без токена")

verifier = secrets.token_urlsafe(32)
digest = hashlib.sha256(verifier.encode()).digest()
state = secrets.token_urlsafe(24)
params = urlencode({
    "client_id": CLIENT, "redirect_uri": CONSOLE, "response_type": "code",
    "scope": "openid", "state": state, "code_challenge_method": "S256",
    "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
})
form = request(oidc + "auth?" + params).read().decode()
action = re.search(r'<form [^>]*id="kc-form-login"[^>]*action="([^"]+)"', form)
check(action, "Нет формы входа Keycloak")
url = html.unescape(action.group(1))
check(url.startswith(REALM + "/login-actions/authenticate?"), "Неверный адрес формы")
env = dict(line.split("=", 1) for line in (ROOT / ".env").read_text().splitlines() if "=" in line)
with request(url, {"username": "admin", "password": env["HW02_ADMIN_PASSWORD"]}) as page:
    check(page.url.startswith(CONSOLE + "?"), "Нет возврата в консоль после входа")
    query = parse_qs(urlsplit(page.url).query)
    check(query.get("state") == [state] and "code" in query, "Неверный ответ авторизации")

tokens = json.load(request(oidc + "token", {
    "grant_type": "authorization_code", "client_id": CLIENT, "redirect_uri": CONSOLE,
    "code": query["code"][0], "code_verifier": verifier,
}))
try:
    with request(admin_url, token=tokens["access_token"]) as response:
        check(response.status == 200 and json.load(response)["realm"] == "master",
              "Неожиданный ответ Admin REST API")
    print("Вход и возврат в консоль по HTTPS успешны. Admin REST API без токена — 401, с токеном — 200")
finally:
    request(oidc + "logout", {"client_id": CLIENT, "refresh_token": tokens["refresh_token"]}).close()
