"""Sites and the settings read from infrastructure/chameleon/.env (which holds no secrets)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # infrastructure/chameleon
STATE_DIR = ROOT / ".state"
REFERENCE_API = "https://api.chameleoncloud.org"
DEFAULT_MAX_SU = 500.0


class ChameleonError(Exception):
    """A failure with a kind: input, config, auth, network, http or policy."""

    def __init__(self, message: str, kind: str = "http", status_code: int | None = None):
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code


@dataclass(frozen=True)
class Site:
    uid: str
    name: str
    auth_url: str

    @property
    def env_prefix(self) -> str:
        return f"CHI_{self.uid.upper()}"


# Bare metal sites only: CHI@Edge has no Nova or Heat, so it cannot host the cluster.
SITES = {
    "tacc": Site("tacc", "CHI@TACC", "https://chi.tacc.chameleoncloud.org:5000/v3"),
    "uc": Site("uc", "CHI@UC", "https://chi.uc.chameleoncloud.org:5000/v3"),
    "ncar": Site("ncar", "CHI@NCAR", "https://chi.hpc.ucar.edu:5000/v3"),
}


def get_site(uid: str) -> Site:
    site = SITES.get(uid.lower().replace("chi@", ""))
    if site is None:
        raise ChameleonError(f"unknown site {uid!r}; expected one of {sorted(SITES)}", "input")
    return site


def _env_path() -> Path:
    return Path(os.environ.get("CHAMELEON_ENV_FILE", ROOT / ".env"))


def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    path = _env_path()
    if path.is_file():
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("'\"")
    return values


def setting(key: str, default: str = "") -> str:
    return os.environ.get(key) or load_env().get(key) or default


def project_id() -> str:
    """Optional fallback ID when CHAMELEON_PROJECT is unset. IDs differ per site, so the name is preferred."""
    return setting("CHAMELEON_PROJECT_ID")


def configured_sites() -> list[Site]:
    """Sites to search, in preference order: CHAMELEON_SITES (comma-separated) or all of them."""
    wanted = [s.strip() for s in setting("CHAMELEON_SITES").split(",") if s.strip()]
    return [get_site(s) for s in wanted] if wanted else list(SITES.values())


def key_name(site: Site) -> str:
    return setting(f"{site.env_prefix}_KEY_NAME")


def project() -> str:
    return setting("CHAMELEON_PROJECT")


def letsencrypt_email() -> str:
    """Optional contact address for Let's Encrypt (expiry notices). HTTPS works without it."""
    return setting("LETSENCRYPT_EMAIL")


def max_su() -> float:
    raw = setting("CHAMELEON_MAX_SU_PER_LEASE", str(DEFAULT_MAX_SU))
    try:
        return float(raw)
    except ValueError:
        raise ChameleonError(f"CHAMELEON_MAX_SU_PER_LEASE is not a number: {raw!r}", "config")
