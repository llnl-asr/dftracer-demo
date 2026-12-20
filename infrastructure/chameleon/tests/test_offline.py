"""Offline tests against a fake Chameleon. They contact nothing and spend no SUs.

Run from infrastructure/chameleon:  python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import base64
import json
import os
import re
import tempfile
import unittest
import urllib.parse
from datetime import timedelta
from pathlib import Path
from unittest import mock

from chihub import client as http
from chihub import capacity, cluster, config, resources
from chihub.config import ChameleonError

BASE = "https://fake.tacc"
IMAGE = "docker.io/example/dftracer-tutorial:v1"
SERVICES = {"reservation": f"{BASE}/blazar/v1", "compute": f"{BASE}/nova/v2.1", "network": f"{BASE}/neutron",
            "image": f"{BASE}/glance"}


def blazar_time(dt) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000000")


class FakeChameleon:
    """Just enough Keystone, Blazar, Nova, Neutron and Glance for chihub."""

    def __init__(self):
        now = resources.now()
        busy_until = blazar_time(now + timedelta(hours=48))
        self.hosts = (
            [{"id": f"z{i}", "node_type": "compute_zen3", "reservable": "True", "disabled": "False"} for i in range(6)]
            + [{"id": f"c{i}", "node_type": "compute_cascadelake_r", "reservable": "True", "disabled": "False"} for i in range(10)]
            + [{"id": f"g{i}", "node_type": "gpu_rtx_6000", "reservable": "True", "disabled": "False"} for i in range(8)]
        )
        # 8 of 10 cascadelake hosts busy for 2 days: zen3 (6 free) is the most available.
        self.allocations = [{"resource_id": f"c{i}", "reservations": [{"start_date": blazar_time(now), "end_date": busy_until}]} for i in range(8)]
        self.leases, self.servers, self.groups, self.rules, self.calls = {}, {}, {}, [], []
        self.fip = {"id": "fip-1", "floating_ip_address": "129.114.0.10", "port_id": None}

    def token(self, site):
        """Stands in for ccauth: a project-scoped token and its catalog."""
        catalog = [{"type": t, "endpoints": [{"interface": "public", "region": "CHI@TACC", "url": u}]} for t, u in SERVICES.items()]
        return "tok", {"expires_at": blazar_time(resources.now() + timedelta(hours=8)) + "Z", "catalog": catalog,
                       "project": {"id": "proj", "name": "CHI-241338"}, "roles": [{"name": "member"}, {"name": "reader"}]}

    def reference_nodes(self):
        def node(t, arch, gpu):
            return {"node_type": t, "architecture": {"platform_type": arch, "smt_size": 64},
                    "processor": {"model": "CPU"}, "main_memory": {"humanized_ram_size": "256 GiB"}, "gpu": {"gpu": gpu}}
        return {"items": [node("compute_zen3", "x86_64", False), node("compute_cascadelake_r", "x86_64", False),
                          node("gpu_rtx_6000", "x86_64", True)]}

    def __call__(self, method, url, headers, body):
        parsed = urllib.parse.urlparse(url)
        query = urllib.parse.parse_qs(parsed.query)
        path = parsed.path
        payload = json.loads(body) if body else None
        self.calls.append((method, path))
        ok = lambda data, status=200: (status, {}, json.dumps(data).encode())

        if path.startswith("/sites/tacc/clusters/chameleon/nodes"):
            return ok(self.reference_nodes())
        if path == "/blazar/v1/os-hosts":
            return ok({"hosts": self.hosts})
        if path == "/blazar/v1/os-hosts/allocations":
            return ok({"allocations": self.allocations})
        if path == "/blazar/v1/leases" and method == "GET":
            return ok({"leases": list(self.leases.values())})
        if path == "/blazar/v1/leases" and method == "POST":
            lease = {**payload, "id": "lease-1", "status": "ACTIVE", "project_id": "proj",
                     "start_date": blazar_time(resources.now()),
                     "reservations": [{**r, "id": f"res-{r['resource_type']}"} for r in payload["reservations"]]}
            self.leases[lease["id"]] = lease
            return ok({"lease": lease}, 201)
        if path.startswith("/blazar/v1/leases/"):
            lease_id = path.rsplit("/", 1)[1]
            if method == "DELETE":
                self.leases.pop(lease_id)
                return 204, {}, b""
            return ok({"lease": self.leases[lease_id]})
        if path == "/neutron/v2.0/networks":
            return ok({"networks": [{"id": f"net-{query['name'][0]}"}]})
        if path == "/neutron/v2.0/floatingips" and method == "GET":
            tagged = query.get("tags") == ["reservation:res-virtual:floatingip"]
            return ok({"floatingips": [self.fip] if tagged else []})
        if path == "/neutron/v2.0/floatingips/fip-1":
            self.fip["port_id"] = payload["floatingip"]["port_id"]
            return ok({"floatingip": self.fip})
        if path == "/neutron/v2.0/security-groups" and method == "GET":
            return ok({"security_groups": [g for g in self.groups.values() if g["name"] == query["name"][0]]})
        if path == "/neutron/v2.0/security-groups" and method == "POST":
            group = {**payload["security_group"], "id": f"sg-{len(self.groups)}"}
            self.groups[group["id"]] = group
            return ok({"security_group": group}, 201)
        if path.startswith("/neutron/v2.0/security-groups/"):
            self.groups.pop(path.rsplit("/", 1)[1])
            return 204, {}, b""
        if path == "/neutron/v2.0/security-group-rules":
            self.rules.append(payload["security_group_rule"])
            return ok({"security_group_rule": payload["security_group_rule"]}, 201)
        if path == "/neutron/v2.0/ports":
            return ok({"ports": [{"id": f"port-{query['device_id'][0]}"}]})
        if path == "/glance/v2/images":
            return ok({"images": [{"id": "img-1", "name": query["name"][0]}]})
        if path == "/nova/v2.1/flavors":
            return ok({"flavors": [{"id": "fl-1", "name": "baremetal"}]})
        if path == "/nova/v2.1/servers" and method == "POST":
            server_id = f"srv-{len(self.servers)}"
            n = len(self.servers)
            self.servers[server_id] = {"id": server_id, "name": payload["server"]["name"], "status": "ACTIVE", "request": payload,
                                       "addresses": {"sharednet1": [{"addr": f"10.52.0.{10 + n}", "version": 4, "OS-EXT-IPS:type": "fixed"}]}}
            return ok({"server": {"id": server_id}}, 202)
        if path.startswith("/nova/v2.1/servers/"):
            server_id = path.rsplit("/", 1)[1]
            if server_id not in self.servers:
                return 404, {}, b'{"itemNotFound": {}}'
            if method == "DELETE":
                self.servers.pop(server_id)
                return 204, {}, b""
            return ok({"server": self.servers[server_id]})
        if url.endswith("/hub/health"):
            return 200, {}, b""
        return 599, {}, f"fake has no route for {method} {url}".encode()


class OfflineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = Path(self.tmp.name) / ".env"
        env.write_text("CHAMELEON_PROJECT_ID='proj'\nCHAMELEON_SITES='tacc'\nCHI_TACC_KEY_NAME='mykey'\nCHAMELEON_PROJECT='CHI-241338'\n")
        self.patches = [mock.patch.dict(os.environ, {"CHAMELEON_ENV_FILE": str(env)}),
                        mock.patch.object(config, "STATE_DIR", Path(self.tmp.name) / "state"),
                        mock.patch("time.sleep", lambda s: None)]
        for p in self.patches:
            p.start()
        self.fake = FakeChameleon()
        http.set_transport(self.fake, token_provider=self.fake.token)

    def tearDown(self):
        http.set_transport(None)
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_missing_project_id_names_ccauth(self):
        http.set_transport(self.fake)  # the real ccauth provider
        with mock.patch.dict(os.environ, {"CHAMELEON_ENV_FILE": os.devnull}):
            with self.assertRaises(ChameleonError) as caught:
                http.client("tacc").authenticate()
        self.assertEqual(caught.exception.kind, "config")
        self.assertTrue("ccauth" in str(caught.exception))

    def test_only_configured_sites_are_searched(self):
        self.assertEqual([s.uid for s in config.configured_sites()], ["tacc"])

    def test_most_available_skips_gpu_and_busy_types(self):
        choice = resources.most_available(config.configured_sites(), count=4, hours=8)
        self.assertEqual((choice["node_type"], choice["free_now"]), ("compute_zen3", 6))

    def test_too_many_nodes_names_the_soonest_option(self):
        with self.assertRaises(ChameleonError) as caught:
            resources.most_available(config.configured_sites(), count=9, hours=8)
        self.assertIn("compute_cascadelake_r", str(caught.exception))

    def test_plan_reserves_nothing(self):
        p = cluster.plan("hub", 3, 8, None, None, {"notebook_image": IMAGE})
        self.assertEqual((p["node_type"], p["estimated_su"], p["key_name"]), ("compute_zen3", 32.0, "mykey"))
        self.assertFalse([c for c in self.fake.calls if c[0] != "GET" and not c[1].endswith("/auth/tokens")])

    def test_su_cap_is_enforced(self):
        with mock.patch.dict(os.environ, {"CHAMELEON_MAX_SU_PER_LEASE": "10"}):
            with self.assertRaises(ChameleonError) as caught:
                cluster.plan("hub", 3, 8, None, None, {"notebook_image": IMAGE})
        self.assertEqual(caught.exception.kind, "policy")

    def test_up_then_down(self):
        p = cluster.plan("hub", 3, 8, None, None, {"notebook_image": IMAGE})
        state = cluster.up(p, log=lambda *a: None)

        lease = self.fake.leases["lease-1"]
        self.assertEqual(json.loads(lease["reservations"][0]["resource_properties"]), ["=", "$node_type", "compute_zen3"])
        self.assertEqual((lease["reservations"][0]["min"], lease["reservations"][1]["amount"]), (3, 1))

        servers = sorted(self.fake.servers.values(), key=lambda s: s["id"])
        self.assertEqual([s["name"] for s in servers], ["hub-head", "hub-worker-1", "hub-worker-2"])
        for s in servers:
            self.assertEqual(s["request"]["os:scheduler_hints"], {"reservation": "res-physical:host"})
            self.assertEqual(s["request"]["server"]["security_groups"], [{"name": "hub-sg"}])
        head_data = base64.b64decode(servers[0]["request"]["server"]["user_data"]).decode()
        worker_data = base64.b64decode(servers[1]["request"]["server"]["user_data"]).decode()
        self.assertFalse(re.findall(r"@@[A-Z0-9_]+@@", head_data + worker_data))
        self.assertRegex(state["hub_password"], r"^[0-9]{8}$")
        self.assertEqual(len(state["admin_password"]), 32)
        values = base64.b64decode(re.search(r"HUB_VALUES_B64='([^']+)'", head_data).group(1)).decode()
        self.assertIn(f'user_password: "{state["hub_password"]}"', values)
        self.assertIn(f'admin_password: "{state["admin_password"]}"', values)
        self.assertIn('name: "docker.io/example/dftracer-tutorial"', values)
        self.assertIn('tag: "v1"', values)
        self.assertIn('- "instructor"', values)
        self.assertNotIn("__", values.split("singleuser:")[0].replace("__NAME__", ""))
        self.assertIn("HEAD_IP='10.52.0.10'", worker_data)
        self.assertIn(f"K3S_TOKEN='{state['k3s_token']}'", worker_data)

        self.assertEqual(self.fake.fip["port_id"], "port-srv-0")
        self.assertEqual(state["url"], "https://129-114-0-10.sslip.io")
        self.assertIn({"security_group_id": "sg-0", "direction": "ingress", "ethertype": "IPv4", "remote_group_id": "sg-0"}, self.fake.rules)
        self.assertTrue(cluster.state_path("hub").is_file())
        self.assertTrue(cluster.wait_hub(cluster.load_state("hub"), log=lambda *a: None))

        cluster.down(cluster.load_state("hub"), log=lambda *a: None)
        self.assertEqual((self.fake.servers, self.fake.groups, self.fake.leases), ({}, {}, {}))
        self.assertFalse(cluster.state_path("hub").exists())

    def test_one_node_has_no_workers(self):
        state = cluster.up(cluster.plan("hub", 1, 8, None, None, {}), log=lambda *a: None)
        self.assertEqual([s["name"] for s in self.fake.servers.values()], ["hub-head"])
        self.assertEqual(state["notebook_image"], cluster.DEFAULTS["notebook_image"])

    def test_access_code_rules(self):
        self.assertRegex(cluster.access_code(), r"^[0-9]{8}$")
        self.assertEqual(cluster.check_access_code("12345678"), "12345678")
        for bad in ("1234567", "1234 5678", 'ab"cdefgh'):
            with self.assertRaises(ChameleonError):
                cluster.check_access_code(bad)
        p = cluster.plan("hub", 1, 8, None, None, {})
        p["hub_password"] = "short"
        with self.assertRaises(ChameleonError):
            cluster.up(p, log=lambda *a: None)
        self.assertEqual(self.fake.leases, {})  # nothing reserved

    def _head_files(self):
        head = next(iter(self.fake.servers.values()))
        data = base64.b64decode(head["request"]["server"]["user_data"]).decode()
        values = base64.b64decode(re.search(r"HUB_VALUES_B64='([^']+)'", data).group(1)).decode()
        return data, values

    def test_https_by_default_without_email(self):
        state = cluster.up(cluster.plan("hub", 1, 8, None, None, {}), log=lambda *a: None)
        self.assertEqual(state["url"], "https://129-114-0-10.sslip.io")
        data, values = self._head_files()
        self.assertIn("HTTPS_HOST='129-114-0-10.sslip.io'", data)
        self.assertIn("LETSENCRYPT_EMAIL=''", data)
        self.assertIn("type: secret", values)
        self.assertIn('hosts:\n      - "129-114-0-10.sslip.io"', values)
        self.assertIn("name: hub-tls", values)
        self.assertNotIn("__", values.split("singleuser:")[0].replace("__NAME__", ""))

    def test_https_with_letsencrypt_email(self):
        with mock.patch.dict(os.environ, {"LETSENCRYPT_EMAIL": "ops@example.org"}):
            cluster.up(cluster.plan("hub", 1, 8, None, None, {}), log=lambda *a: None)
        data, _ = self._head_files()
        self.assertIn("LETSENCRYPT_EMAIL='ops@example.org'", data)

    def test_http_only(self):
        p = cluster.plan("hub", 1, 8, None, None, {})
        p["http_only"] = True
        state = cluster.up(p, log=lambda *a: None)
        self.assertEqual(state["url"], "http://129.114.0.10")
        data, values = self._head_files()
        self.assertIn("HTTPS_HOST=''", data)
        self.assertNotIn("\n  https:\n", values)

    def test_bad_letsencrypt_email_reserves_nothing(self):
        with mock.patch.dict(os.environ, {"LETSENCRYPT_EMAIL": "o'brien@example.org"}):
            with self.assertRaises(ChameleonError):
                cluster.up(cluster.plan("hub", 1, 8, None, None, {}), log=lambda *a: None)
        self.assertEqual(self.fake.leases, {})

    def test_split_image(self):
        self.assertEqual(cluster.split_image("docker.io/a/b:1.0"), ("docker.io/a/b", "1.0"))
        self.assertEqual(cluster.split_image("localhost:5000/b"), ("localhost:5000/b", "latest"))
        self.assertEqual(cluster.split_image("a/b"), ("a/b", "latest"))

    def test_existing_deployment_blocks_a_second_up(self):
        cluster.up(cluster.plan("hub", 1, 8, None, None, {"notebook_image": IMAGE}), log=lambda *a: None)
        with self.assertRaises(ChameleonError):
            cluster.plan("hub", 1, 8, None, None, {"notebook_image": IMAGE})

    def test_values_use_the_shared_password_authenticator(self):
        values = (config.ROOT / "jupyterhub/values.yaml").read_text()
        self.assertIn("authenticator_class: shared-password", values)
        for name in ("IMAGE", "TAG", "HUB_PASSWORD", "ADMIN_PASSWORD", "ADMIN_USER"):
            self.assertIn(f'"__{name}__"', values)


    def _capacity(self, table):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "capacity.json"
        path.write_text(json.dumps({"node_types": table}))
        patcher = mock.patch.object(capacity, "CAPACITY_FILE", path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_users_per_node_measured_scaled_and_default(self):
        self._capacity({"compute_cascadelake": {"users_per_node": 16, "catalog_threads": 64}})
        self.assertEqual(capacity.users_per_node("compute_cascadelake", 64)[0], 16)
        self.assertEqual(capacity.users_per_node("compute_zen3", 128), (32, "scaled by threads from compute_cascadelake"))
        self._capacity({})
        self.assertEqual(capacity.users_per_node("compute_zen3", 64)[0], 15)  # (64 - 2) // 4

    def test_plan_sizes_nodes_from_users(self):
        self._capacity({"compute_zen3": {"users_per_node": 12, "catalog_threads": 64}})
        p = cluster.plan("hub", None, 8, None, None, {}, users=50)
        self.assertEqual((p["node_type"], p["nodes"], p["users_per_node"]), ("compute_zen3", 5, 12))
        p = cluster.plan("hub", None, 8, None, None, {}, users=10)
        self.assertEqual(p["nodes"], 1)

    def test_plan_refuses_more_users_than_free_hosts_hold(self):
        self._capacity({"compute_zen3": {"users_per_node": 12, "catalog_threads": 64}})
        with self.assertRaises(ChameleonError) as caught:
            cluster.plan("hub", None, 8, None, None, {}, users=500)
        self.assertIn("enough free hosts for 500 users", str(caught.exception))
        self.assertEqual(self.fake.leases, {})

    def test_users_sizing_sets_the_cpu_guarantee_at_boot(self):
        self._capacity({"compute_zen3": {"users_per_node": 8, "catalog_threads": 64}})
        cluster.up(cluster.plan("hub", None, 8, None, None, {}, users=30), log=lambda *a: None)
        data, values = self._head_files()
        self.assertIn("USERS_PER_NODE='8'", data)
        self.assertIn("cpu:\n    guarantee: CPU_GUARANTEE_AT_BOOT\n    limit: CPU_LIMIT_AT_BOOT\n", values)

    def test_nodes_sizing_keeps_the_default_guarantee(self):
        cluster.up(cluster.plan("hub", 1, 8, None, None, {}), log=lambda *a: None)
        data, values = self._head_files()
        self.assertIn("USERS_PER_NODE='0'", data)
        self.assertIn("cpu:\n    guarantee: 1\n    limit: 4\n", values)

    def test_code_is_cloned_from_repo_and_ref(self):
        p = cluster.plan("hub", 1, 8, None, None, {"demo_ref": "conference/ipdps-27"})
        cluster.up(p, log=lambda *a: None)
        _, values = self._head_files()
        self.assertIn('DFTRACER_DEMO_REPO: "https://github.com/llnl-asr/dftracer-demo.git"', values)
        self.assertIn('DFTRACER_DEMO_REF: "conference/ipdps-27"', values)
        self.assertIn("mountPath: /usr/local/bin/before-notebook.d/10-sync-demo.sh", values)
        self.assertIn("\n        _dftracer_demo_sync() {\n", values)  # script embedded, indented under stringData
        self.assertNotIn("__SYNC_SCRIPT__", values)

    def test_bad_repo_or_ref_reserves_nothing(self):
        for opts in ({"demo_repo": "file:///etc"}, {"demo_ref": "main; rm -rf /"}):
            with self.assertRaises(ChameleonError):
                cluster.plan("hub", 1, 8, None, None, opts)
        self.assertEqual(self.fake.leases, {})


if __name__ == "__main__":
    unittest.main()
