"""The hub cluster: plan, bring up, inspect, extend and tear down.

One lease holds N bare metal hosts and one floating IP. Host 0 is the head: it runs the
k3s server, a local image registry and JupyterHub (Zero to JupyterHub). The other hosts
join as k3s agents, so every user's notebook pod is scheduled across all N nodes.
"""

from __future__ import annotations

import base64
import json
import re
import secrets
import string
import time
from pathlib import Path

from . import capacity, client as http
from . import compute, config, leases, resources
from .config import ChameleonError, Site

CLOUD_INIT = config.ROOT / "cloud-init"
HUB_VALUES = config.ROOT / "jupyterhub" / "values.yaml"
SYNC_SCRIPT = config.ROOT / "jupyterhub" / "sync-demo.sh"
DEFAULTS = {
    "image": "CC-Ubuntu22.04",
    # Each user's notebook image (images/build.sh tutorial ... --push). Every node pulls it.
    "notebook_image": "docker.io/hdevarajan92/dftracer-tutorial:latest",
    "z2jh_version": "4.5.0",  # JupyterHub 5.5: has the shared-password authenticator (5.3+)
    "k3s_version": "",  # empty: the k3s stable channel
    "admin_user": "instructor",
    # The tutorial code: each user's server clones or updates it from here at every start.
    "demo_repo": "https://github.com/llnl-asr/dftracer-demo.git",
    "demo_ref": "develop",
}


# --- state ----------------------------------------------------------------------

def state_path(name: str) -> Path:
    return config.STATE_DIR / f"{name}.json"


def load_state(name: str) -> dict:
    path = state_path(name)
    if not path.is_file():
        raise ChameleonError(f"no deployment named {name!r} (looked for {path})", "input")
    return json.loads(path.read_text())


def save_state(state: dict) -> None:
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = state_path(state["name"])
    path.write_text(json.dumps(state, indent=2))
    path.chmod(0o600)  # holds the hub passwords and k3s token


# --- cloud-init -----------------------------------------------------------------

def render(template: str, values: dict) -> str:
    text = (CLOUD_INIT / template).read_text()
    for key, value in values.items():
        text = text.replace(f"@@{key}@@", str(value))
    leftover = re.findall(r"@@([A-Z0-9_]+)@@", text)
    if leftover:
        raise ChameleonError(f"{template}: unfilled placeholders {leftover}", "internal")
    return text


def _secret(length: int) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def access_code() -> str:
    """The shared login code for participants: 8 random digits."""
    return f"{secrets.randbelow(10**8):08d}"


def check_access_code(code: str) -> str:
    if len(code) < 8 or not code.isalnum():
        raise ChameleonError("the access code must be at least 8 letters or digits", "input")
    return code


def split_image(ref: str) -> tuple[str, str]:
    """docker.io/me/img:tag -> (docker.io/me/img, tag); no tag means latest."""
    name, _, tag = ref.rpartition(":")
    if not name or "/" in tag:
        return ref, "latest"
    return name, tag


def hub_values(state: dict) -> str:
    """jupyterhub/values.yaml with the image, admin user and passwords filled in."""
    name, tag = split_image(state["notebook_image"])
    values = {"IMAGE": name, "TAG": tag, "ADMIN_USER": state["admin_user"],
              "DEMO_REPO": state.get("demo_repo") or DEFAULTS["demo_repo"],
              "DEMO_REF": state.get("demo_ref") or DEFAULTS["demo_ref"],
              "HUB_PASSWORD": state["hub_password"], "ADMIN_PASSWORD": state["admin_password"]}
    text = HUB_VALUES.read_text()
    if state.get("https_host"):
        # head.sh gets a Let's Encrypt certificate with certbot and stores it in the hub-tls secret.
        text = text.replace("proxy:\n", "proxy:\n  https:\n    enabled: true\n    type: secret\n"
                            "    hosts:\n      - \"__HTTPS_HOST__\"\n    secret:\n      name: hub-tls\n", 1)
        values["HTTPS_HOST"] = state["https_host"]
    if state.get("users_per_node"):
        # Sized by --users: head.sh replaces these with a guarantee that fits at most
        # users_per_node users on a node, from the node's own CPU count.
        text = text.replace("  cpu:\n    guarantee: 1\n    limit: 4\n",
                            "  cpu:\n    guarantee: CPU_GUARANTEE_AT_BOOT\n    limit: CPU_LIMIT_AT_BOOT\n", 1)
    for key, value in values.items():
        text = text.replace(f"__{key}__", value)
    script = "".join(f"        {line}".rstrip() + "\n" for line in SYNC_SCRIPT.read_text().splitlines())
    text = text.replace("__SYNC_SCRIPT__\n", script, 1)
    leftover = re.findall(r'"__([A-Z0-9_]+)__"|^__([A-Z0-9_]+)__$', text, re.M)
    if leftover:
        raise ChameleonError(f"values.yaml: unfilled placeholders {leftover}", "internal")
    return text


# --- plan -----------------------------------------------------------------------

def plan(name: str, nodes: int | None, hours: float, site: str | None, node_type: str | None, options: dict,
         users: int | None = None) -> dict:
    """Pick a site and node type. With users, size the cluster from bench/capacity.json instead of nodes."""
    if users is None and (nodes is None or nodes < 1):
        raise ChameleonError("nodes must be at least 1", "input")
    if not (options.get("admin_user") or DEFAULTS["admin_user"]).isalnum():
        raise ChameleonError("the admin username must be letters and digits only", "input")
    if state_path(name).is_file():
        raise ChameleonError(f"deployment {name!r} already exists: run `down --name {name}` first or pick another --name", "input")
    sites = [config.get_site(site)] if site else config.configured_sites()
    sizing = {}
    if users is not None:
        choice, nodes, sizing = _size_for_users(sites, users, hours, node_type)
    else:
        choice = resources.most_available(sites, nodes, hours, node_type)
    chosen = config.get_site(choice["site"])
    estimate = resources.estimate_su(choice["node_type"], nodes, hours)
    cap = config.max_su()
    if estimate > cap:
        raise ChameleonError(f"estimated {estimate} SU exceeds CHAMELEON_MAX_SU_PER_LEASE={cap}", "policy")
    if not re.fullmatch(r"[A-Za-z0-9._/:@-]+", options.get("notebook_image") or DEFAULTS["notebook_image"]):
        raise ChameleonError("--notebook-image must be an image reference like docker.io/NAME/IMAGE:TAG", "input")
    if not re.fullmatch(r"(https://|git@)[A-Za-z0-9._/:@~-]+", options.get("demo_repo") or DEFAULTS["demo_repo"]):
        raise ChameleonError("--repo must be a git URL like https://github.com/ORG/REPO.git", "input")
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", options.get("demo_ref") or DEFAULTS["demo_ref"]):
        raise ChameleonError("--ref must be a branch or tag name", "input")
    key = config.key_name(chosen)
    warnings = []
    if not key:
        warnings.append(f"no {chosen.env_prefix}_KEY_NAME in .env: you will not be able to SSH in to debug")
    return {
        "name": name,
        "site": chosen.uid,
        "site_name": chosen.name,
        "node_type": choice["node_type"],
        "processor": choice["processor"],
        "threads": choice["threads"],
        "memory": choice["memory"],
        "free_now": choice["free_now"],
        "nodes": nodes,
        "hours": hours,
        "estimated_su": estimate,
        "key_name": key or None,
        "warnings": warnings,
        **sizing,
        **{k: options.get(k) or v for k, v in DEFAULTS.items()},
    }


def _size_for_users(sites, users: int, hours: float, node_type: str | None) -> tuple[dict, int, dict]:
    """The most available node type with enough free hosts for this many users."""
    found, errors = resources.candidates(sites, 1, hours, node_type)
    options = []
    for c in found:
        try:
            per_node, source = capacity.users_per_node(c["node_type"], c["threads"])
        except ChameleonError:
            continue
        need = capacity.nodes_for(users, per_node)
        options.append((c, need, per_node, source))
        if c["free_now"] >= need:
            return c, need, {"users": users, "users_per_node": per_node, "capacity_source": source}
    best = ", ".join(f"{c['node_type']}@{c['site_name']}: need {n}, free {c['free_now']}" for c, n, _, _ in options[:4])
    detail = f"; site errors: {errors}" if errors else ""
    raise ChameleonError(f"no node type has enough free hosts for {users} users ({best}){detail}", "input")


# --- up -------------------------------------------------------------------------

def up(p: dict, log=print) -> dict:
    """Create everything in the plan. State is saved after each step, so `down` can clean up a partial run."""
    site = config.get_site(p["site"])
    state = {**p, "lease_id": None, "security_group_id": None, "head_id": None, "worker_ids": [],
             "floating_ip": None, "floating_ip_id": None,
             "hub_password": check_access_code(p.get("hub_password") or access_code()),
             "admin_password": _secret(32), "k3s_token": _secret(40),
             "letsencrypt_email": config.letsencrypt_email() or None, "https_host": None}
    email = state["letsencrypt_email"]
    if email and not re.fullmatch(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", email):
        raise ChameleonError("LETSENCRYPT_EMAIL does not look like an email address", "input")
    hub_values({**state, "https_host": None if p.get("http_only") else "check.sslip.io"})  # fail before reserving anything
    save_state(state)

    log(f"Creating lease {p['name']} at {site.name}: {p['nodes']} x {p['node_type']} + 1 floating IP for {p['hours']}h")
    lease = leases.create(site, leases.lease_body(site, p["name"], p["node_type"], p["nodes"], p["hours"]))
    state["lease_id"] = lease["id"]
    save_state(state)
    lease = leases.wait_active(site, lease["id"], log=log)
    ids = leases.reservation_ids(lease)
    host_reservation = ids["physical:host"]

    fip = None
    for _ in range(12):  # Blazar can take a moment to tag the floating IP
        try:
            fip = compute.reserved_floating_ip(site, ids["virtual:floatingip"])
            break
        except ChameleonError:
            time.sleep(10)
    if fip is None:
        fip = compute.reserved_floating_ip(site, ids["virtual:floatingip"])
    state.update(floating_ip=fip["floating_ip_address"], floating_ip_id=fip["id"])
    if not p.get("http_only"):
        # sslip.io resolves a-b-c-d.sslip.io to a.b.c.d, which gives Let's Encrypt a name to certify.
        state["https_host"] = f"{fip['floating_ip_address'].replace('.', '-')}.sslip.io"
    save_state(state)

    log("Creating security group")
    state["security_group_id"] = compute.ensure_security_group(site, f"{p['name']}-sg")
    save_state(state)

    image = compute.image_id(site, p["image"])
    flavor = compute.flavor_id(site)
    network = compute.network_id(site)
    common = {"K3S_TOKEN": state["k3s_token"], "K3S_VERSION": p["k3s_version"]}

    log("Launching head node")
    hub_data = base64.b64encode(hub_values(state).encode()).decode()
    head_data = render("head.sh", {**common, "Z2JH_VERSION": p["z2jh_version"], "HUB_VALUES_B64": hub_data,
                                         "HTTPS_HOST": state["https_host"] or "", "LETSENCRYPT_EMAIL": email or "",
                                         "USERS_PER_NODE": state.get("users_per_node") or 0,
                                         "SYSTEM_CPUS": capacity.SYSTEM_CPUS, "CPU_LIMIT": capacity.CPU_LIMIT})
    state["head_id"] = compute.launch(site, compute.server_body(f"{p['name']}-head", image, flavor, network, host_reservation,
                                                                head_data, p["key_name"], f"{p['name']}-sg"))
    save_state(state)
    head = compute.wait_for(site, state["head_id"], "address", timeout_s=1800, log=log)
    state["head_ip"] = compute.fixed_ip(head)
    save_state(state)

    if p["nodes"] > 1:
        log(f"Launching {p['nodes'] - 1} worker node(s) to join {state['head_ip']}")
        worker_data = render("worker.sh", {**common, "HEAD_IP": state["head_ip"]})
        for i in range(1, p["nodes"]):
            state["worker_ids"].append(compute.launch(site, compute.server_body(f"{p['name']}-worker-{i}", image, flavor, network,
                                                                                host_reservation, worker_data, p["key_name"], f"{p['name']}-sg")))
            save_state(state)

    log("Waiting for the head node to boot (bare metal takes 10-20 minutes)")
    compute.wait_for(site, state["head_id"], "active", timeout_s=3600, log=log)
    compute.attach_floating_ip(site, state["floating_ip_id"], state["head_id"])
    state["url"] = f"https://{state['https_host']}" if state["https_host"] else f"http://{state['floating_ip']}"
    save_state(state)

    for worker_id in state["worker_ids"]:
        compute.wait_for(site, worker_id, "active", timeout_s=3600, log=log)
    return state


# --- inspect --------------------------------------------------------------------

def hub_ready(url: str) -> bool:
    try:
        status, _, _ = http._send("GET", f"{url}/hub/health")
    except ChameleonError:
        return False
    return status == 200


def wait_hub(state: dict, timeout_s: int = 5400, log=print) -> bool:
    """Poll the hub until it answers. The nodes pull the notebook image first, which takes a while."""
    if not state.get("url"):
        raise ChameleonError("the head node has no floating IP yet: was `up` interrupted?", "input")
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if hub_ready(state["url"]):
            return True
        plain = f"http://{state.get('floating_ip')}"
        if state["url"].startswith("https://") and hub_ready(plain):
            # head.sh falls back to plain HTTP when it cannot get a certificate.
            log(f"  WARNING: no HTTPS certificate; the hub is plain HTTP at {plain} (see the setup log on the head)")
            state["url"] = plain
            save_state(state)
            return True
        log(f"  {state['url']} not answering yet; on the head, `cat /var/lib/dftracer-hub/status` shows progress")
        time.sleep(60)
    return False


def show(state: dict) -> dict:
    site = config.get_site(state["site"])
    out = {"name": state["name"], "site": site.name, "node_type": state["node_type"], "url": state.get("url"),
           "access_code": state["hub_password"], "admin_user": state["admin_user"],
           "admin_password": state.get("admin_password")}
    if state.get("lease_id"):
        try:
            lease = leases.get_lease(site, state["lease_id"])
            out["lease"] = {"status": lease.get("status"), "end_utc": lease.get("end_date")}
        except ChameleonError as e:
            out["lease"] = {"error": str(e)}
    servers = []
    for server_id in [state.get("head_id"), *state.get("worker_ids", [])]:
        if not server_id:
            continue
        try:
            s = compute.get_server(site, server_id)
            servers.append({"name": s.get("name"), "status": s.get("status"), "ip": compute.fixed_ip(s)})
        except ChameleonError as e:
            servers.append({"id": server_id, "error": str(e)})
    out["servers"] = servers
    out["hub_ready"] = hub_ready(state["url"]) if state.get("url") else False
    return out


def extend(state: dict, hours: float, log=print) -> dict:
    """Move the lease end later. Blazar may swap the floating IP while doing so: attach the new
    one to the head and record the new URL."""
    site = config.get_site(state["site"])
    lease = leases.extend(site, state["lease_id"], hours)
    out = {"lease": lease.get("name"), "end_utc": lease.get("end_date")}
    ids = leases.reservation_ids(leases.get_lease(site, state["lease_id"]))
    fip = compute.reserved_floating_ip(site, ids["virtual:floatingip"])
    if fip["id"] != state.get("floating_ip_id"):
        log(f"Chameleon gave the lease a new floating IP: {state.get('floating_ip')} -> {fip['floating_ip_address']}")
        compute.attach_floating_ip(site, fip["id"], state["head_id"])
        state.update(floating_ip=fip["floating_ip_address"], floating_ip_id=fip["id"])
        if state.get("https_host"):
            state["https_host"] = f"{fip['floating_ip_address'].replace('.', '-')}.sslip.io"
            state["url"] = f"https://{state['https_host']}"
            out["action"] = f"ssh cc@{state['floating_ip']} sudo dftracer-hub-rehost {state['https_host']}"
        else:
            state["url"] = f"http://{state['floating_ip']}"
        save_state(state)
        out["new_url"] = state["url"]
    return out


# --- down -----------------------------------------------------------------------

def down(state: dict, log=print) -> None:
    """Delete servers, the security group and the lease (which also frees the floating IP)."""
    site = config.get_site(state["site"])
    server_ids = [s for s in [state.get("head_id"), *state.get("worker_ids", [])] if s]
    for server_id in server_ids:
        try:
            compute.delete_server(site, server_id)
            log(f"  deleting server {server_id}")
        except ChameleonError as e:
            if e.status_code != 404:
                raise
    deadline = time.monotonic() + 900
    while server_ids and time.monotonic() < deadline:
        remaining = []
        for server_id in server_ids:
            try:
                compute.get_server(site, server_id)
                remaining.append(server_id)
            except ChameleonError as e:
                if e.status_code != 404:
                    raise
        if not remaining:
            break
        server_ids = remaining
        time.sleep(15)
    if state.get("security_group_id"):
        try:
            compute.delete_security_group(site, state["security_group_id"])
            log("  deleted security group")
        except ChameleonError as e:
            log(f"  could not delete security group yet ({e}); delete {state['name']}-sg later")
    if state.get("lease_id"):
        try:
            leases.delete(site, state["lease_id"])
            log(f"  deleted lease {state['name']}")
        except ChameleonError as e:
            if e.status_code != 404:
                raise
    state_path(state["name"]).unlink(missing_ok=True)
