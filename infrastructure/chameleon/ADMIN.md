# Running the DFTracer tutorial hub: instructor guide

This guide takes you from nothing to a running tutorial hub on Chameleon, what to send
participants, how to watch them during the session, and how to shut everything down.
For how the pieces work, see [README.md](README.md). Participants get
[PARTICIPANTS.md](PARTICIPANTS.md).

**What you end up with:** one web address, for example `https://129-114-109-237.sslip.io`, and
one 8-digit **access code**.

- Each participant logs in with a name of their choosing and the access code.
- Each one gets their own JupyterLab with the tutorial notebook, a terminal and DFDashboard.
- You log in as `instructor` with a separate admin password to see and manage everyone.

## 1. One-time setup on your laptop

You need Python 3.10 or newer (not macOS's `/usr/bin/python3`) and a Chameleon project with SUs.

```bash
cd infrastructure/chameleon
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env
.venv/bin/ccauth discover-projects --auth-url https://chi.tacc.chameleoncloud.org:5000/v3 --no-vendordata
```

The last command prints a link. Approve it in your browser, and it lists your projects. Then
in `.env` set:

- `CHAMELEON_PROJECT`: the project name, for example `CHI-241338`.
- `CHAMELEON_SITES`: the sites you can use, for example `tacc,uc`.

Register an SSH key so you can log in to the nodes when something goes wrong:

```bash
.venv/bin/python -m chihub key ~/.ssh/id_ed25519.pub --sites tacc,uc
# then in .env:  CHI_TACC_KEY_NAME='dftracer-hub'   CHI_UC_KEY_NAME='dftracer-hub'
.venv/bin/python -m chihub status       # checks your login and project at each site
```

Every command below is `.venv/bin/python -m chihub ...`, shortened here to `chihub`.

## 2. Deploy (the day before, or at least an hour before)

```bash
chihub up --users 60 --hours 8           # shows the plan and estimated cost; reserves nothing
chihub up --users 60 --hours 8 --yes     # reserves the nodes and starts them
chihub wait                              # until the hub answers
```

**Which code:** every participant's server clones the tutorial from GitHub when it starts,
and pulls the latest commit each time it restarts. The default is
`https://github.com/llnl-asr/dftracer-demo.git` at branch `develop`. Pick another with
`--ref <branch>` (and `--repo <url>` for a fork). The branch needs `1-ior-tutorial.ipynb` at
its top.

**How many nodes:** give `--users` the number of participants, plus a few for instructors and
people who log in twice. `up` works out the node count from a benchmark of how many
participants one node holds without slowing each other down
([bench/README.md](bench/README.md)), and the plan shows the numbers it used. It also makes
Kubernetes spread participants so no node gets more than that. To choose the count yourself,
use `--nodes N` instead.

**How long it takes:** about 20-30 minutes. Bare-metal boot takes 10-20 minutes, then
Kubernetes, the HTTPS certificate, and every node pulling the 1.2 GB tutorial image.

**Cost:** about 2 SUs per node-hour plus 1 per hour for the public IP, charged for the whole
reservation whether used or not. `up` refuses anything over `CHAMELEON_MAX_SU_PER_LEASE`.

**HTTPS:** each hub gets a free Let's Encrypt certificate for `<a-b-c-d>.sslip.io`, where
a-b-c-d is the hub's public IP. No email is needed; to get expiry notices, set
`LETSENCRYPT_EMAIL` in `.env`. Keep HTTPS on: some home routers (AT&T's, for one) block a
plain-HTTP login page as phishing. `--http-only` turns it off. If the certificate cannot be
issued, the hub falls back to plain HTTP and `chihub wait` warns you.

When `up` and `wait` finish, they print:

```
  URL          https://129-114-109-237.sslip.io
  Access code  12345678   (share this: any username + this code gets a notebook)
  Admin        user 'instructor', password ...   (keep this one private)
```

Print these again at any time with `chihub show`, which also shows when the reservation ends,
the node status, and whether the hub is answering.

Before announcing the hub, check it from your own laptop as a participant would:

```bash
bash debug/check-hub.sh https://129-114-109-237.sslip.io test-instructor
```

Every check should say PASS. Then stop that test server from the admin page (section 4).

## 3. Send participants the link

Send the URL, the access code and [PARTICIPANTS.md](PARTICIPANTS.md), together with the
check script `debug/check-hub.sh` if you can attach files. For example:

> **DFTracer tutorial: your JupyterLab**
>
> 1. Open **https://129-114-109-237.sslip.io**
> 2. Username: any name you like (letters and digits, e.g. your first name + initial).
>    Use the same name every time to get your work back.
> 3. Password: **12345678**
>
> A notebook, a terminal and a trace dashboard open side by side. Start at the top of the
> notebook. If the page will not load or the notebook will not connect, see the attached guide,
> run `check-hub.sh`, and send us the report it writes.

The access code works for any username, so anyone who has it can start a server. Share it only
with participants, and do not post it publicly.

## 4. During the tutorial: the admin page

Log in at `<URL>/hub/login` with username **`instructor`** and the **admin password** (not the
access code). Then open **`<URL>/hub/admin`**. If you see "403: Forbidden … requires
[admin-ui]", you are logged in as a participant: go to `<URL>/hub/logout` and log in again as
`instructor`.

The admin page shows:

- every participant who has logged in, with their server's state (running, starting, stopped)
  and when they were last active;
- how many servers are running.

You can:

- **Stop server / Start server** for anyone. Restarting fixes most stuck sessions, and their
  files are kept.
- **Access server**: open that participant's JupyterLab as them and see exactly what they see.
  Use this when someone asks for help.
- **Delete user**: removes their account and server. Their home volume stays until teardown.

Co-instructors share the `instructor` login: the admin password works only for that account,
and the access code never grants admin rights.

Servers idle for 4 hours are stopped automatically. Files are kept, and logging in again
restarts the server.

### Fixing the tutorial during the session

Push the fix to the branch the hub uses. Servers that start from then on get it. Running
servers get it when restarted: ask participants to use **File > Hub Control Panel > Stop My
Server**, then **Start My Server**, or use **Stop server** / **Start server** on the admin page.
Participants' own edits are kept unless they clash with the fix, and outputs such as `traces/`
are never touched.

## 5. During the tutorial: what is going on underneath

The admin page does not show errors or resource use. For those, log in to the head node:

```bash
ssh cc@<hub IP>          # the IP in the URL, with dots
```

| Question | Command |
| --- | --- |
| How many participants are running? | `kubectl -n jhub get pods -l component=singleuser-server` |
| Is one participant's server stuck, and why? | `kubectl -n jhub describe pod jupyter-<name>` (read *Events* at the bottom) |
| Why did their notebook crash? | `kubectl -n jhub logs jupyter-<name>` |
| Who is using CPU and memory? | `kubectl top pods -n jhub --sort-by=memory` |
| Are the nodes full? | `kubectl top nodes`, `kubectl describe nodes \| grep -A5 Allocated` |
| Logins, failed logins, spawn errors | `kubectl -n jhub logs deploy/hub --tail=200` |
| Did their code update? | `kubectl -n jhub exec jupyter-<name> -- tail ~/.dftracer-demo-sync.log` |
| Errors across the cluster, newest last | `kubectl -n jhub get events --sort-by=.lastTimestamp \| tail -30` |
| Did the setup finish? | `cat /var/lib/dftracer-hub/status`, `sudo tail -f /var/log/dftracer-hub-setup.log` |

A participant's pod is named `jupyter-<username>`. Names with special characters are escaped,
so use `kubectl -n jhub get pods` to find it.

### Common problems

| Symptom (from participant) | Likely cause | What to do |
| --- | --- | --- |
| Page will not load, or a "phishing" / "blocked" page | Their network or router | Ask them to run `check-hub.sh`. Usually a phone hotspot or another network fixes it |
| "Invalid username or password" | Wrong code, or they typed `instructor` | Repeat the code. `instructor` only works with the admin password |
| Spinner at "Your server is starting" for minutes | Node full, or image still pulling | `describe pod jupyter-<name>`. *Insufficient cpu/memory* means add a node next time, or stop idle servers from the admin page |
| Notebook says "Kernel connecting" / terminal blank | WebSockets blocked (company proxy, VPN) | `check-hub.sh` step 6 fails. Ask them to try another network or turn off the VPN |
| Kernel died during DLIO | Hit the 8 GB memory limit | `kubectl -n jhub describe pod jupyter-<name>` shows OOMKilled. Restart their server |
| Everyone sees errors | Hub down | `kubectl -n jhub get pods`, `kubectl -n jhub logs deploy/hub` |

### Reading a participant's check report

`check-hub.sh` writes `dftracer-hub-check-<time>.txt`. The first FAIL is usually the cause:

1. **Name lookup** failed: their DNS blocks `sslip.io` names. Use another network.
2. **HTTPS** failed and it "works when the certificate is not checked": a company proxy or
   antivirus intercepts HTTPS. Use another network or a personal device.
3. **Login page** is a block page: their router filters the site. Use another network or add an
   exception in the router's app.
4. **Log in** refused: wrong access code.
5. **Server** did not answer in 5 minutes: look at their pod (section 5).
6. **WebSocket** refused: a proxy or VPN strips WebSockets. Notebooks cannot run.

## 6. Extend or finish

```bash
chihub show                      # when the reservation ends
chihub extend --hours 24         # up to 7 days from now, if no one else has booked the nodes or IP
chihub down                      # shows what will be deleted
chihub down --yes                # deletes the nodes, IP and reservation
```

**Extending can change the hub's address.** If another reservation has booked the public IP
for the added time, Chameleon either refuses ("Not enough floating IPs available": try fewer
hours) or moves the lease to a different IP. `extend` then attaches the new IP and prints the
new URL plus one command to run, which gets a certificate for the new name:

```bash
ssh cc@<new IP> sudo dftracer-hub-rehost <a-b-c-d>.sslip.io
```

Send participants the new URL. Their servers and files are unaffected. Extend before the
tutorial, not during it.

Everyone's files are deleted with the nodes. Remind participants to download anything they
want to keep before you run `down`.
