# DFTracer tutorial hub on Chameleon

Reserves N bare metal nodes on Chameleon and runs a multi-user JupyterHub on them, so every
participant opens one URL, logs in, and gets their own container with DFTracer, DFAnalyzer,
DLIO and the tutorial notebook ready to go.

```
            participants (browser)
                    │  https://<a-b-c-d>.sslip.io
                    ▼
 ┌─ head node ──────────────────────────────┐   ┌─ worker node ×(N-1) ─┐
 │ k3s server                                │   │ k3s agent             │
 │ JupyterHub (hub + proxy on :443)          │◄─►│ user notebook pods    │
 │ user notebook pods                        │   └───────────────────────┘
 └───────────────────────────────────────────┘
```

- **One lease** holds N hosts of the most available x86_64 `compute_*` type plus one floating IP.
- **Head node** (host 0): k3s server, and [Zero to JupyterHub](https://z2jh.jupyter.org)
  installed with Helm.
- **Workers**: join k3s as agents. Users' pods spread over all N nodes. Every node pulls the
  tutorial image from Docker Hub before users arrive.
- **Login**: any username plus a shared **access code** (8 random digits) gets that user their own
  pod and 10 GiB home. The code never grants admin rights. `instructor` is the admin and
  logs in with a separate 32-character admin password. The admin can see and stop
  everyone's servers at `/hub/admin`.

**Guides:** [ADMIN.md](ADMIN.md) for instructors (deploy, share the link, the admin page,
troubleshooting) and [PARTICIPANTS.md](PARTICIPANTS.md) for participants (log in, follow the
tutorial, `debug/check-hub.sh` for connection problems).

Each user's JupyterLab has the notebook, a terminal and DFDashboard side by side:

```
┌──────────────────────┬──────────────────────┐
│ terminal             │                      │
├──────────────────────┤  dftracer-tutorial   │
│ DFDashboard          │       .ipynb         │
│ (live trace viewer)  │                      │
└──────────────────────┴──────────────────────┘
```

This layout opens on start. The **DFTracer Tutorial Layout** command (View menu, command
palette or Launcher) turns it off and on. Panels can be dragged, resized and maximised as usual.
Every step in the notebook is a `%%bash` cell, so it can be run in place or pasted into the
terminal.

The Chameleon API code is the core of `chameleon-management`, cut down to what this needs:
Blazar availability, leases, images, instances and floating IPs. Logins go through
[ccauth](https://github.com/chameleoncloud/ccauth), which swaps your Chameleon login for
short-lived OpenStack tokens, so no long-lived application credentials are stored.

| Path | What it is |
| --- | --- |
| `chihub/` | The CLI (`python -m chihub`) |
| `cloud-init/head.sh`, `worker.sh` | Boot scripts for the head and worker nodes |
| `jupyterhub/values.yaml` | JupyterHub settings: login, per-user CPU and memory, storage, idle culling. `up` fills it in and sends it to the head node |
| `images/build.sh` | Builds and pushes the two images |
| `images/base/` | Base image: DFTracer (pre-release from develop), DFAnalyzer, DLIO, Open MPI, DFDashboard, jupyter-server-proxy and the layout extension (`dftracer-layout/`) |
| `images/tutorial/` | Tutorial image: the base image plus start-up settings. It holds no tutorial code |
| `jupyterhub/sync-demo.sh` | Clones or updates `~/dftracer-demo` from the repo at every server start |
| `debug/check-hub.sh` | Connection check for participants: DNS, HTTPS, login, server, WebSocket |
| `bench/` | Users-per-node benchmark and its results (`capacity.json`), used by `up --users` |
| `tests/` | Offline tests against a fake Chameleon |

## 1. Login

Use Python 3.10 or newer with a current OpenSSL. macOS's `/usr/bin/python3` (3.9, LibreSSL)
cannot connect to Chameleon's Keystone.

```bash
cd infrastructure/chameleon
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env
# prints a link to approve in the browser, then lists your projects
.venv/bin/ccauth discover-projects --auth-url https://chi.tacc.chameleoncloud.org:5000/v3 --no-vendordata
```

Set `CHAMELEON_PROJECT` in `.env` to the project name (e.g. `CHI-241338`). Each site gives a
project its own ID, so chihub looks the ID up by name at every site. `.env` holds no secrets:
ccauth keeps its refresh token in `~/.cache/ccauth`. Set `CHAMELEON_SITES` to the sites your
account can use (default `tacc,uc,ncar`).

To SSH in to the nodes, register a public key at each site and name it in `.env`:

```bash
.venv/bin/python -m chihub key ~/.ssh/id_ed25519.pub --sites tacc,uc   # key pair "dftracer-hub"
# then in .env: CHI_TACC_KEY_NAME='dftracer-hub'  CHI_UC_KEY_NAME='dftracer-hub'
.venv/bin/python -m chihub status      # logs in to each site and checks the project
```

Use `.venv/bin/python -m chihub` (or activate the venv) for every command below.

## 2. Images

Both images go to Docker Hub, and the nodes pull the tutorial image from there. The base image
takes 20-30 minutes to build, so rebuild it only when the tools change. The tutorial image adds
only start-up settings and builds in a minute on top of it.

**The tutorial code is not in either image.** The notebooks (`1-ior-tutorial.ipynb`,
`2-dlio-tutorial.ipynb`), `tools/`, `rules/`, the recorded traces and the job scripts live at
the top of this repository. Every time
a user's server starts, `jupyterhub/sync-demo.sh` clones or updates `~/dftracer-demo` from the
repo and branch the hub was deployed with, before JupyterLab opens. To change the tutorial, push
to that branch. New servers and restarted servers get the change, with no image rebuild and no
redeploy.

```bash
docker login
export DOCKERHUB_NAMESPACE=hdevarajan92
images/build.sh base --push                                          # .../dftracer-base:latest
images/build.sh tutorial docker.io/$DOCKERHUB_NAMESPACE/dftracer-tutorial:latest --push
```

Try the tutorial image locally (any x86_64 machine, or Docker Desktop with emulation):

```bash
docker run --rm -p 8888:8888 --shm-size=2g docker.io/hdevarajan92/dftracer-tutorial:latest
docker run --rm -p 8888:8888 --shm-size=2g -e DFTRACER_DEMO_REF=my-branch docker.io/hdevarajan92/dftracer-tutorial:latest
```

`--shm-size=2g` matters: DLIO's PyTorch data loader passes batches through `/dev/shm`, and
Docker's default 64 MB is too small (the hub gives each server 2 GiB).

Images are built for `linux/amd64`, because DFTracer has no arm64 wheels.

## 3. Before the tutorial

The nodes run `docker.io/hdevarajan92/dftracer-tutorial:latest` unless you pass
`--notebook-image`. Users' code comes from `--repo` (default
`https://github.com/llnl-asr/dftracer-demo.git`) at `--ref` (default `develop`). Push the
notebook there before the tutorial: the branch must have `1-ior-tutorial.ipynb` at its top.

```bash
# Plan for 60 participants (reserves nothing), then create it
python -m chihub up --users 60 --hours 8
python -m chihub up --users 60 --hours 8 --yes
# or choose the node count yourself:  up --nodes 4 ...   (`find --nodes 4` lists what is free)

# Wait for JupyterHub (bare metal boot, k3s, image pull: allow 20+ minutes)
python -m chihub wait
```

`up` picks the node type with the most hosts free now across the sites in `.env`. Pin it with
`--site` and `--node-type`. It refuses leases estimated over `CHAMELEON_MAX_SU_PER_LEASE`.
4 nodes for 8 hours is about 40 SUs (32 for the nodes, 8 for the floating IP). Reserved time is
charged whether used or not.

When `up` finishes it prints the URL, the access code and the admin password. Pass
`--access-code` to choose the code yourself (8 or more letters or digits).

**Sizing**: each user may burst to 4 CPUs and 8 GB (`singleuser` in `jupyterhub/values.yaml`).
With `--users N`, `up` takes users per node from `bench/capacity.json` (measured by
[bench/](bench/README.md)), reserves `ceil(N / users per node)` nodes, and raises each user's
CPU guarantee so that Kubernetes puts no more than that many users on a node. With `--nodes`,
each user is guaranteed 1 CPU and 2 GB.

## 4. During the tutorial

Give participants the URL and the access code, and have them log in with a name of their own.
Keep the admin password to yourself.
The notebook opens at `dftracer-demo/1-ior-tutorial.ipynb` (Level 1, IOR); Level 2 (DLIO) is `2-dlio-tutorial.ipynb`. Each user's clone of the repo
lives in their own home directory and is updated every time their server starts. Their edits
are kept on top of updates. If an edit clashes with an update, the update wins and the edit is
saved in `git -C ~/dftracer-demo stash list`. Log: `~/.dftracer-demo-sync.log`.

```bash
python -m chihub show          # lease end, servers, URL, access code, admin password, hub status
python -m chihub extend --hours 24  # up to 7 days from now; may change the IP (see ADMIN.md)
```

On the head node (`ssh cc@<floating IP>`):

```bash
cat /var/lib/dftracer-hub/status           # setup progress
sudo tail -f /var/log/dftracer-hub-setup.log
kubectl get nodes
kubectl -n jhub get pods -o wide           # one jupyter-<user> pod per participant
```

## 5. Afterwards

```bash
python -m chihub down          # shows what will be deleted
python -m chihub down --yes    # deletes servers, security group and lease
```

Users' work is deleted with the nodes. Tell participants to download anything they want to keep.

## Notes and limits

- **HTTPS.** The hub is served at `https://<a-b-c-d>.sslip.io` (sslip.io turns the floating
  IP into a hostname). Before installing JupyterHub, the head node gets a Let's Encrypt
  certificate with certbot on port 80 and stores it in the `hub-tls` secret. No email is
  needed; `LETSENCRYPT_EMAIL` in `.env` adds one for expiry notices. Certificates last 90 days,
  longer than any lease. If no certificate arrives within 30 minutes, the hub falls back to
  plain HTTP on the IP and `chihub wait` warns. `up --http-only` skips HTTPS, but then the
  access code crosses the network unencrypted, and some home routers (AT&T's, for one) block
  the login form as phishing.
- **firewalld.** Chameleon's Ubuntu images run firewalld, which blocks traffic between pods
  (the hub then cannot reach a user's server: "didn't respond in 30 seconds"). The boot scripts
  trust the pod, service and node networks before k3s starts.
- **One site.** All N nodes come from one lease at one site, since k3s needs the nodes on
  the same network.
- If `up` stops partway (an error or Ctrl-C), whatever it created is recorded in
  `.state/<name>.json`, which is gitignored and also holds the passwords. `down --yes` cleans
  it up.
- **Live view in DFDashboard.** DFDashboard watches `~/dftracer-demo/traces` and lists a new
  run as soon as it starts writing `.pfw.gz` files, which is why the notebook runs DLIO with
  `DFTRACER_TRACE_COMPRESSION=1`. With DFTracer's default write buffer, events appear when the
  job ends. A small buffer (`DFTRACER_WRITE_BUFFER_SIZE`) makes the files grow during the run,
  but the dashboard currently stops updating partway through such files (an upstream issue in
  DFDashboard's indexing of growing gzip files), so the notebook leaves the default.
- DFDashboard is served inside JupyterLab by jupyter-server-proxy at `<user URL>/dfdashboard/`,
  so it uses the hub login and needs no extra port.

## Tests

```bash
.venv/bin/python -m unittest discover -s tests -v
```

These run the full `up` and `down` flow against a fake Chameleon. They contact nothing and spend no SUs.
