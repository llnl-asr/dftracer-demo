# DFTracer tutorial: getting started

You need only a web browser. Everything for the tutorial (DFTracer, DFAnalyzer, DLIO,
DFDashboard and the notebook) is already installed in a JupyterLab that belongs to you alone.
Your instructors will give you two things:

- the **hub address**, for example `https://129-114-109-237.sslip.io`
- the **access code**, 8 digits

## 1. Log in

1. Open the hub address in Chrome, Firefox, Edge or Safari.
2. **Username:** pick any name, for example your first name and last initial (`alexk`). Use
   letters and digits only, and use the same name every time: it is how you get your work back.
3. **Password:** the access code.

The first start takes up to a minute. You then see JupyterLab:

```
┌──────────────────────┬──────────────────────┐
│ terminal             │                      │
├──────────────────────┤  dftracer-tutorial   │
│ DFDashboard          │       .ipynb         │
│ (live trace viewer)  │                      │
└──────────────────────┴──────────────────────┘
```

## 2. Follow the tutorial

- The tutorial has two levels. Start with **`1-ior-tutorial.ipynb`** (it opens on its own),
  then go on to **`2-dlio-tutorial.ipynb`**. Run a cell with **Shift+Enter**, from the top.
- Each level runs an application with DFTracer, summarizes the trace with DFAnalyzer, builds an
  I/O report, opens DFDashboard (timeline and flame graph) inside the notebook, and ranks the
  application's I/O problems with DFDiagnoser.
- Shell steps are `%%bash` cells. You can run them in place, or copy the commands below
  `%%bash` into the terminal on the left.
- The **DFTracer Tutorial Layout** command (View menu or the Launcher) brings back the
  terminal-and-notebook layout if you close a panel. DFDashboard is also in the Launcher, to
  open it in a full tab.
- Your files live in your home folder, under `dftracer-demo/`. Each time your server starts,
  it fetches the latest version of the tutorial. Your edits are kept. If one clashes with an
  update, the update wins and your edit is saved: `git -C ~/dftracer-demo stash list` in the
  terminal shows it, and `git -C ~/dftracer-demo stash pop` brings it back.

Good to know:

- Your server stops after 4 hours without activity. Your files are kept: log in again to
  continue.
- **Everything is deleted when the tutorial ends.** To keep a file, right-click it in the file
  browser and choose **Download**.
- Each server has up to 4 CPUs and 8 GB of memory. That is plenty for the tutorial, but not for
  large runs of your own.

## 3. If something does not work

| What you see | Try this |
| --- | --- |
| The page does not load, or times out | Another network: a phone hotspot usually works. Then run the check below |
| A "phishing", "blocked" or "security" page instead of the login | Your router or network filters the site. Use another network, or add an exception in your router's app (for AT&T: Smart Home Manager) |
| A certificate warning | Something on your network intercepts secure connections (company proxy, antivirus). Use another network or a personal device |
| "Invalid username or password" | Check the access code. Do not use the username `instructor` |
| "Your server is starting" for more than 3 minutes | Reload the page. If it is still stuck, tell an instructor your username |
| "Kernel connecting", "Connection lost", or the terminal stays blank | Your network blocks the live connection JupyterLab needs (often a company VPN or proxy). Turn off the VPN or use another network |
| A cell fails with "Killed" or the kernel restarts | The run used more than 8 GB. Restart the kernel (Kernel menu) and run the cell again |
| Something else is odd | **File > Hub Control Panel > Stop My Server**, then **Start My Server**. Your files are kept |

### Run the connection check

`check-hub.sh` tests each step between your computer and the hub and writes a report. It needs
only `bash` and `curl`:

- **macOS or Linux:** open a terminal.
- **Windows:** use Git Bash or WSL. Without either, use the browser checks below.

Save `check-hub.sh` from your instructors (or from this repository, at
`infrastructure/chameleon/debug/check-hub.sh`), then run:

```bash
bash check-hub.sh https://129-114-109-237.sslip.io              # network checks only
bash check-hub.sh https://129-114-109-237.sslip.io yourname     # also logs in and tests JupyterLab
```

Use your hub address and your username. With a username, the script asks for the access code
without showing it, and the code is not written to the report.

Example output when everything works:

```
1. Name lookup
  PASS  129-114-109-237.sslip.io -> 129.114.109.237
2. HTTPS connection
  PASS  hub healthy (connect 0.09s, TLS 0.18s, total 0.27s)
3. Login page
  PASS  JupyterHub login page
4. Log in as yourname
  PASS  logged in
5. Your JupyterLab server
  PASS  server answers (ready after about 0s)
6. Live connection (WebSocket)
  PASS  WebSocket opened (notebook kernels and terminals will connect)

All checks passed.
Report saved to .../dftracer-hub-check-20261216-134322.txt
```

Every FAIL line says what to try. If you are still stuck, send the report file to the
instructors. It contains your operating system, any proxy settings by name only, and the
results, but no passwords.

### Browser checks (no script)

1. Open `<hub address>/hub/health`. You should see a blank page, not an error or a block page.
2. Open `<hub address>/hub/api`. You should see something like `{"version": "5.5.5"}`.
3. Log in. If the notebook says "Kernel connecting" for more than a minute, your network blocks
   WebSockets.

Tell the instructors which step failed, and what you saw.
