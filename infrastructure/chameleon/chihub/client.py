"""HTTP access to Chameleon: one authenticated session per site, plus the public reference API.

Authentication goes through ccauth (https://github.com/chameleoncloud/ccauth), Chameleon's
recommended tool: it exchanges your federated login for short-lived Keystone tokens and
caches a refresh token under ~/.cache/ccauth, so no long-lived secret is stored. The first
call prints a link to approve in a browser. Requests themselves use the standard library.
"""

from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from . import config
from .config import ChameleonError, Site

TIMEOUT = 60.0
TOKEN_MARGIN = timedelta(minutes=5)
SERVICE_VERSIONS = {"compute": "v2.1", "network": "v2.0", "image": "v2", "reservation": "v1"}

# A transport takes (method, url, headers, body bytes) and returns (status, headers, body bytes).
Transport = Callable[[str, str, dict, Optional[bytes]], "tuple[int, dict, bytes]"]
# A token provider takes a Site and returns (token, token body: expires_at, catalog, project, roles).
TokenProvider = Callable[[Site], "tuple[str, dict]"]
_transport: Transport | None = None
_token_provider: TokenProvider | None = None
_clients: dict[str, "SiteClient"] = {}
_ccauth_sessions: dict[str, Any] = {}
_project_ids: dict[str, str] = {}


def set_transport(transport: Transport | None, token_provider: TokenProvider | None = None) -> None:
    """Replace the HTTP transport and token provider (tests) and drop cached sessions."""
    global _transport, _token_provider
    _transport = transport
    _token_provider = token_provider
    _clients.clear()
    _ccauth_sessions.clear()
    _project_ids.clear()


def _site_project_id(site: Site) -> str:
    """The project's ID at this site. Each Chameleon site has its own Keystone, so the same
    project (CHAMELEON_PROJECT, e.g. CHI-241338) has a different ID at each one."""
    from ccauth import AuthConfig, build_session
    from ccauth.discover import list_projects_at

    if site.uid in _project_ids:
        return _project_ids[site.uid]
    name = config.project()
    if not name:
        if config.project_id():
            return config.project_id()
        raise ChameleonError("set CHAMELEON_PROJECT in .env (e.g. CHI-241338): `ccauth discover-projects` lists them", "config")
    try:
        unscoped = build_session(AuthConfig(auth_url=site.auth_url, region_name=site.name))
        projects = list_projects_at(unscoped)
    except Exception as e:  # keystoneauth raises many types; name the site and the cause
        raise ChameleonError(f"{site.name}: ccauth login failed: {type(e).__name__}: {e}", "auth")
    match = next((p for p in projects if p.get("name") == name), None)
    if match is None:
        raise ChameleonError(f"{site.name}: no project {name!r} (you have {sorted(p.get('name') for p in projects)})", "auth")
    _project_ids[site.uid] = match["id"]
    return match["id"]


def ccauth_token(site: Site) -> tuple[str, dict]:
    """A project-scoped Keystone token for the site from ccauth, refreshed when it nears expiry."""
    try:
        from ccauth import AuthConfig, build_session
    except ImportError:
        raise ChameleonError("ccauth is not installed: pip install -r requirements.txt (see README)", "config")
    session = _ccauth_sessions.get(site.uid)
    if session is None:
        project_id = _site_project_id(site)
        session = build_session(AuthConfig(auth_url=site.auth_url, project_id=project_id, region_name=site.name))
        _ccauth_sessions[site.uid] = session
    try:
        access = session.auth.get_access(session)  # the device flow on first use, then silent refreshes
    except Exception as e:  # keystoneauth raises many types; name the site and the cause
        raise ChameleonError(f"{site.name}: ccauth login failed: {type(e).__name__}: {e}", "auth")
    body = {
        "expires_at": access.expires.isoformat(),
        "catalog": access.service_catalog.catalog,
        "project": {"id": access.project_id, "name": access.project_name},
        "roles": [{"name": r} for r in access.role_names],
    }
    return access.auth_token, body


def _urllib_transport(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, dict, bytes]:
    # The system trust store, which honours SSL_CERT_FILE for networks with an inspecting proxy.
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT, context=ssl.create_default_context()) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ChameleonError(f"{method} {url}: {type(e).__name__}: {e}", "network")


def _send(method: str, url: str, headers: dict | None = None, payload: Any = None, params: dict | None = None) -> tuple[int, dict, bytes]:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params, doseq=True)}"
    headers = {"Accept": "application/json", **(headers or {})}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    return (_transport or _urllib_transport)(method, url, headers, body)


def _json(body: bytes) -> Any:
    return json.loads(body) if body else None


def _detail(body: bytes) -> str:
    return body[:500].decode(errors="replace")


def public_get(url: str) -> Any:
    status, _, body = _send("GET", url)
    if status != 200:
        raise ChameleonError(f"{url}: {status}: {_detail(body)}", "http", status)
    return _json(body)


def reference_get(path: str) -> Any:
    return public_get(f"{config.REFERENCE_API}{path}")


class SiteClient:
    def __init__(self, site: Site):
        self.site = site
        self._token: str | None = None
        self._expires: datetime | None = None
        self.token_info: dict = {}

    def authenticate(self) -> dict:
        now = datetime.now(timezone.utc)
        if self._token and self._expires and now < self._expires - TOKEN_MARGIN:
            return self.token_info
        self._token, self.token_info = (_token_provider or ccauth_token)(self.site)
        expires = datetime.fromisoformat(self.token_info["expires_at"].replace("Z", "+00:00"))
        self._expires = expires if expires.tzinfo else expires.replace(tzinfo=timezone.utc)
        return self.token_info

    @property
    def project_id(self) -> str:
        return self.authenticate().get("project", {}).get("id", "")

    def endpoint(self, service_type: str) -> str:
        catalog = self.authenticate().get("catalog", [])
        for service in catalog:
            if service.get("type") != service_type:
                continue
            for ep in service.get("endpoints", []):
                if ep.get("interface") == "public" and ep.get("region") in (None, "", self.site.name):
                    return self._versioned(ep["url"].rstrip("/"), service_type)
        found = sorted(s.get("type", "?") for s in catalog)
        raise ChameleonError(f"{self.site.name}: no public {service_type!r} endpoint; catalog has {found}", "http")

    @staticmethod
    def _versioned(url: str, service_type: str) -> str:
        version = SERVICE_VERSIONS.get(service_type)
        if version is None or re.search(r"/v\d+(\.\d+)?(/|$)", url):
            return url
        return f"{url}/{version}"

    def request(self, method: str, service: str, path: str, json: Any = None, params: dict | None = None) -> Any:
        url = f"{self.endpoint(service)}{path}"
        status, _, body = _send(method, url, {"X-Auth-Token": self._token}, json, params)
        if status == 401:  # token revoked before its expiry
            self._token = None
            self.authenticate()
            status, _, body = _send(method, url, {"X-Auth-Token": self._token}, json, params)
        if status >= 400:
            kind = "auth" if status in (401, 403) else "http"
            raise ChameleonError(f"{self.site.name}: {method} {service}{path}: {status}: {_detail(body)}", kind, status)
        return _json(body)

    def get(self, service: str, path: str, params: dict | None = None) -> Any:
        return self.request("GET", service, path, params=params)


def client(site: str | Site) -> SiteClient:
    resolved = site if isinstance(site, Site) else config.get_site(site)
    if resolved.uid not in _clients:
        _clients[resolved.uid] = SiteClient(resolved)
    return _clients[resolved.uid]
