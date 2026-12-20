"""chihub: a multi-user DFTracer JupyterHub on Chameleon bare metal.

Run from infrastructure/chameleon:  python3 -m chihub <command> --help
"""

from __future__ import annotations

import argparse
import json
import sys

from . import client as http
from . import cluster, config, resources
from .config import ChameleonError


def _print_table(rows: list[dict], columns: list[str]) -> None:
    widths = {c: max(len(c), *(len(str(r.get(c, "") if r.get(c) is not None else "-")) for r in rows)) for c in columns}
    print("  ".join(c.ljust(widths[c]) for c in columns))
    for r in rows:
        print("  ".join(str(r.get(c) if r.get(c) is not None else "-").ljust(widths[c]) for c in columns))


def _sites(arg: str | None) -> list[config.Site]:
    if arg:
        return [config.get_site(s) for s in arg.split(",")]
    return config.configured_sites()


def cmd_status(args) -> int:
    ok = True
    for site in _sites(args.sites):
        try:
            token = http.client(site).authenticate()
        except ChameleonError as e:
            print(f"{site.name}: NOT CONNECTED ({e.kind}): {e}")
            ok = False
            continue
        project = token.get("project", {}).get("name", "")
        roles = sorted(r.get("name", "") for r in token.get("roles", []))
        problems = []
        if config.project() and project != config.project():
            problems.append(f"scoped to {project!r}, expected {config.project()!r}")
        if not {"member", "reader"} <= set(roles):
            problems.append(f"roles {roles} lack member/reader: expect 403s")
        ok &= not problems
        print(f"{site.name}: connected to {project} as {roles}" + (f"  PROBLEMS: {'; '.join(problems)}" if problems else ""))
    return 0 if ok else 1


def cmd_find(args) -> int:
    found, errors = resources.candidates(_sites(args.sites), args.nodes, args.hours, args.node_type, include_gpu=args.include_gpu)
    for e in errors:
        print(f"{e['site']}: {e['kind']}: {e['error']}", file=sys.stderr)
    if not found:
        print("no matching node types")
        return 1
    print(f"Node types for {args.nodes} node(s) x {args.hours}h, most available first (times UTC):")
    _print_table(found, ["site_name", "node_type", "free_now", "reservable", "available_now", "earliest_start", "threads", "memory", "processor"])
    return 0


def cmd_key(args) -> int:
    from pathlib import Path
    from . import compute
    path = Path(args.public_key).expanduser()
    text = path.read_text()
    if "PRIVATE KEY" in text or not text.startswith(("ssh-", "ecdsa-")):
        raise ChameleonError(f"{path} is not an SSH public key (pass the .pub file)", "input")
    for site in _sites(args.sites):
        print(f"{site.name}: key pair {args.name!r} {compute.ensure_keypair(site, args.name, text)}; "
              f"set {site.env_prefix}_KEY_NAME='{args.name}' in .env")
    return 0


def _options(args) -> dict:
    return {"image": args.image, "notebook_image": args.notebook_image, "z2jh_version": args.z2jh_version,
            "k3s_version": args.k3s_version, "admin_user": args.admin_user,
            "demo_repo": args.repo, "demo_ref": args.ref}


def cmd_up(args) -> int:
    p = cluster.plan(args.name, args.nodes, args.hours, args.site, args.node_type, _options(args), users=args.users)
    if args.access_code:
        p["hub_password"] = cluster.check_access_code(args.access_code)
    p["http_only"] = args.http_only
    print("Plan:")
    for key in ("site_name", "node_type", "processor", "threads", "memory", "free_now", "nodes", "hours", "estimated_su",
                "image", "notebook_image", "demo_repo", "demo_ref", "key_name", "z2jh_version", "admin_user"):
        print(f"  {key:14} {p[key]}")
    if p.get("users"):
        print(f"  {'users':14} {p['users']}: {p['users_per_node']} per node ({p['capacity_source']}); "
              f"each user's CPU guarantee is set at boot so no node takes more")
    for w in p["warnings"]:
        print(f"  WARNING: {w}")
    if not args.yes:
        print("\nDry run: nothing reserved. Re-run with --yes to create it. Reserved time is charged whether used or not.")
        return 0
    state = cluster.up(p)
    print(f"\nNodes are up. JupyterHub is now installing on the head node (10-20 minutes).")
    _print_login(state)
    print(f"  Wait         python -m chihub wait --name {args.name}")
    if p["key_name"]:
        print(f"  SSH       ssh cc@{state['floating_ip']}   then: sudo tail -f /var/log/dftracer-hub-setup.log")
    return 0


def _print_login(state: dict) -> None:
    print(f"  URL          {state['url']}")
    print(f"  Access code  {state['hub_password']}   (share this: any username + this code gets a notebook)")
    print(f"  Admin        user '{state['admin_user']}', password {state.get('admin_password')}   (keep this one private)")


def cmd_wait(args) -> int:
    state = cluster.load_state(args.name)
    if cluster.wait_hub(state, timeout_s=int(args.timeout * 60)):
        print("JupyterHub is up.")
        _print_login(state)
        return 0
    print("JupyterHub did not answer in time. SSH to the head and check /var/log/dftracer-hub-setup.log", file=sys.stderr)
    return 1


def cmd_show(args) -> int:
    print(json.dumps(cluster.show(cluster.load_state(args.name)), indent=2))
    return 0


def cmd_extend(args) -> int:
    print(json.dumps(cluster.extend(cluster.load_state(args.name), args.hours), indent=2))
    return 0


def cmd_down(args) -> int:
    state = cluster.load_state(args.name)
    print(f"Will delete {state['name']} at {state['site']}: {1 + len(state.get('worker_ids', []))} server(s), "
          f"security group, and lease {state.get('lease_id')}. User notebooks on the nodes are lost.")
    if not args.yes:
        print("Dry run: re-run with --yes to delete.")
        return 0
    cluster.down(state)
    print("Deleted.")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="chihub", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("status", help="log in with ccauth if needed, and check each site's token")
    s.add_argument("--sites", help="comma-separated: tacc,uc,ncar (default: CHAMELEON_SITES or all)")
    s.set_defaults(fn=cmd_status)

    s = sub.add_parser("key", help="register an SSH public key as a key pair at each site")
    s.add_argument("public_key", help="path to the .pub file, e.g. ~/.ssh/id_ed25519.pub")
    s.add_argument("--name", default="dftracer-hub", help="key pair name (default dftracer-hub)")
    s.add_argument("--sites")
    s.set_defaults(fn=cmd_key)

    s = sub.add_parser("find", help="rank node types by how many hosts are free now")
    s.add_argument("--nodes", type=int, default=1)
    s.add_argument("--hours", type=float, default=8)
    s.add_argument("--sites")
    s.add_argument("--node-type")
    s.add_argument("--include-gpu", action="store_true")
    s.set_defaults(fn=cmd_find)

    s = sub.add_parser("up", help="reserve N nodes and deploy JupyterHub on them (dry run without --yes)")
    size = s.add_mutually_exclusive_group(required=True)
    size.add_argument("--users", type=int, help="participants to host: picks the node count from bench/capacity.json")
    size.add_argument("--nodes", type=int, help="bare metal nodes; the first is also the hub")
    s.add_argument("--hours", type=float, default=8, help="lease length (max 168)")
    s.add_argument("--name", default="dftracer-hub", help="lease and server name prefix")
    s.add_argument("--site", help="tacc, uc or ncar (default: the most available)")
    s.add_argument("--node-type", help="exact node type (default: the most available x86_64 compute type)")
    s.add_argument("--image", help=f"Chameleon image (default {cluster.DEFAULTS['image']})")
    s.add_argument("--notebook-image", help=f"each user's image (default {cluster.DEFAULTS['notebook_image']})")
    s.add_argument("--repo", help=f"tutorial code, cloned or updated at every server start (default {cluster.DEFAULTS['demo_repo']})")
    s.add_argument("--ref", help=f"branch or tag of --repo (default {cluster.DEFAULTS['demo_ref']})")
    s.add_argument("--z2jh-version", help=f"Zero to JupyterHub chart version (default {cluster.DEFAULTS['z2jh_version']})")
    s.add_argument("--k3s-version", help="k3s version (default: stable channel)")
    s.add_argument("--admin-user", help=f"JupyterHub admin username (default {cluster.DEFAULTS['admin_user']})")
    s.add_argument("--access-code", help="shared login code, 8+ letters or digits (default: 8 random digits)")
    s.add_argument("--http-only", action="store_true", help="skip HTTPS and serve plain HTTP on the floating IP")
    s.add_argument("--yes", action="store_true", help="actually create the lease and servers")
    s.set_defaults(fn=cmd_up)

    for name, fn, text in (("wait", cmd_wait, "wait until JupyterHub answers"),
                           ("show", cmd_show, "show lease, servers, URL, access code and admin password"),
                           ("extend", cmd_extend, "move the lease end later (up to 7 days from now)"),
                           ("down", cmd_down, "delete servers, security group and lease (dry run without --yes)")):
        s = sub.add_parser(name, help=text)
        s.add_argument("--name", default="dftracer-hub")
        if name == "wait":
            s.add_argument("--timeout", type=float, default=90, help="minutes")
        if name == "extend":
            s.add_argument("--hours", type=float, required=True)
        if name == "down":
            s.add_argument("--yes", action="store_true")
        s.set_defaults(fn=fn)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.fn(args)
    except ChameleonError as e:
        print(f"error ({e.kind}): {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\ninterrupted: run `show` to see what exists, `down --yes` to clean up", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
