# dftracer-demo

Trace two I/O benchmarks with [DFTracer](https://dftracer.readthedocs.io/) on a Slurm cluster, then read, summarize and view the traces.

You run [IOR](https://ior.readthedocs.io/en/latest/), a classic HPC I/O benchmark, and [DLIO](https://dlio-benchmark.readthedocs.io/en/latest/), a deep learning I/O benchmark.
There are two ways through the demo.
The fast path is a few commands for each benchmark.
The slow path is a notebook that explains each step.

## Before you start

You need two things.

- An account on MOGON NHR in the project `ki-mawahpc`, with [SSH access](https://docs.hpc.uni-mainz.de/docs/onboarding/setting-up-ssh/) that works from your own computer.
- A clone of this repository on a login node.

All commands run on a login node, inside the clone, in the directory that holds `setup.sh`.
For a cluster that is not MOGON NHR, see [Other sites](#other-sites) first.
With no cluster, see [Run it on your own computer](#run-it-on-your-own-computer).

## Set up

Build the software one time.
It takes about 15 minutes.
Everything the demo writes goes to `/lustre/project/ki-mawahpc/$USER/dftracer-demo` on Lustre, because your home directory is small.
The rest of this page calls that directory `$DEMO_WORK`.

```bash
./setup.sh
```

```text
==> Installed tools
ior              /lustre/project/ki-mawahpc/alice/dftracer-demo/install/bin/ior
dlio_benchmark   /lustre/project/ki-mawahpc/alice/dftracer-demo/install/bin/dlio_benchmark
dftracer_split   /lustre/project/ki-mawahpc/alice/dftracer-demo/install/bin/dftracer_split
dfanalyzer       /lustre/project/ki-mawahpc/alice/dftracer-demo/install/bin/dfanalyzer
dftracer_server  /lustre/project/ki-mawahpc/alice/dftracer-demo/install/bin/dftracer_server
jupyter          /lustre/project/ki-mawahpc/alice/dftracer-demo/install/bin/jupyter
```

These are the last lines of the output, with `alice` in place of your user name.
Each tool is in `$DEMO_WORK/install/bin`.
If a line says `MISSING`, look for the error in `setup.log`.

Then load the environment.
Do this again in each new shell.

```bash
source ./env.sh
```

`env.sh` loads the modules and the Python venv and sets `DEMO_WORK`.
It also sets `SBATCH_PARTITION` and `SBATCH_ACCOUNT`, so [`sbatch`](https://slurm.schedmd.com/sbatch.html) knows your partition and your account.

## Connect your browser

The trace viewer and Jupyter are web pages that run on the login node.
Your browser gets to them through one SSH command.
Print it.

```bash
echo "$DEMO_TUNNEL"
```

```text
ssh -N -J alice@hpcgate.zdv.uni-mainz.de -L 8501:localhost:8501 -L 9501:localhost:9501 alice@mogon-nhr-01
```

Your user name, the two ports and the login node are different.
Copy the line and run it in a terminal on your own computer.
It asks you to log in, then it prints nothing and stays open, and that's correct.
Leave it open for as long as you work.

The line names the login node that you are on.
If you log in to another login node later, print the line again.

## Fast path

Each step is one small job script in [jobs/](jobs/).
`sbatch --wait` prints the job number and comes back when the job is done.
Each job writes its output to `logs/<job name>.out` and its files to `$DEMO_WORK`.

Trace IOR, merge the trace files and summarize them.

```bash
sbatch --wait jobs/ior.sh
sbatch --wait jobs/compact.sh ior
sbatch --wait jobs/analyze.sh ior
cat logs/analyze.out
```

Each `sbatch` prints one line, such as `Submitted batch job 48211`, and then waits.

The one number most people want is the share of the run that was I/O.
`io_share.py` reads the compact trace, prints where the time went and saves a chart.

```bash
python io_share.py ior
```

```text
time span 0.098 s, 2 processes, I/O 26.3% of the run
category              time (s)    share
POSIX                    0.051    26.3%
rest                     0.144    73.7%
I/O call               count  time (s)    share
write                    320     0.040    20.7%
unlink                    10     0.011     5.4%
open                      10     0.000   0.085%
lseek                    320     0.000   0.061%
stat                      12     0.000   0.031%
access                    20     0.000    0.02%
close                     10     0.000   0.012%
statvfs                    1     0.000   0.002%
chart: logs/io-share-ior.png
```

The chart has two parts.
The top bars split the run by category, where `POSIX` is the I/O and `rest` is time with no event.
The axis is logarithmic, so a bar of 0.01% is still visible next to one of 70%.
The bottom bars split the I/O call by call.
The summary tables are at the end of `logs/analyze.out`.

```text
                              Time Period Summary
┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┓
┃ Metric                                        ┃ Unit         ┃         Value ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━┩
│ Job Time                                      │ seconds      │         0.081 │
│ Trace Count                                   │ count        │           707 │
│ Profile Count                                 │ count        │             0 │
│ Total Count                                   │ count        │           707 │
│ Total Files                                   │ count        │            14 │
│ Total Nodes                                   │ count        │             1 │
│ Total Processes                               │ count        │             2 │
│ POSIX - All Count                             │ count        │           703 │
│ POSIX - All Size                              │ MB           │       320.000 │
│ POSIX - All Bandwidth                         │ MB/s         │     13527.224 │
│ POSIX - All Avg Transfer Size                 │ MB           │         0.455 │
└───────────────────────────────────────────────┴──────────────┴───────────────┘
```

The times and the bandwidth on your screen are different.
The 2 processes are the 2 IOR ranks, and the 320 MB are their 320 writes of 1 MB.

Start the trace viewer.
It is small, so it runs on the login node and not as a job.

```bash
./view.sh ior
```

```text
Open: http://localhost:9501/?token=fb0e07898d95044cd19af61e651d7eb3
```

Open the URL in your browser.
The token is different each time, and it keeps other users out.
The page can take a minute to load.
Press Ctrl-C to stop the viewer when you are done.

DLIO has one more summary.
The second `dlio` on that line selects the DLIO preset, which splits the I/O by what the training did.

```bash
sbatch --wait jobs/dlio.sh
sbatch --wait jobs/compact.sh dlio
sbatch --wait jobs/analyze.sh dlio
python io_share.py dlio
sbatch --wait jobs/analyze.sh dlio dlio
cat logs/analyze.out
./view.sh dlio
```

To stop a job that waits or runs, press Ctrl-C and use [`scancel`](https://slurm.schedmd.com/scancel.html) with the name of the job, such as `scancel --name=ior`.
If a job fails, the error is at the end of its file in `logs/`.

## Slow path

The notebooks run the same job scripts and explain what each one does.
Start with [ior.ipynb](ior.ipynb), then do [dlio.ipynb](dlio.ipynb).

Start [JupyterLab](https://jupyterlab.readthedocs.io/en/stable/) on the login node, in a shell where you ran `source ./env.sh`.

```bash
jupyter lab --no-browser --port "$DEMO_JUPYTER_PORT"
```

```text
[I 2026-10-06 01:55:10.702 ServerApp] Jupyter Server 2.21.1 is running at:
[I 2026-10-06 01:55:10.702 ServerApp] http://localhost:8501/lab?token=83b5bd93b96c445de77d441c8929ee5a658334b0b4bcc6e3
```

Open the URL with `localhost` in your browser.
The notebooks only submit jobs and read files, so Jupyter is safe on a login node.

## Run it on your own computer

You need [Docker](https://docs.docker.com/get-started/get-docker/).
The image has the software and a Slurm with one node, so the fast path and the notebooks work in it.

```bash
docker/run.sh slurm
```

The first start builds the image.
That takes about 10 minutes and about 5 GB of disk.
Then you get a shell in the repository with the environment loaded.

Skip "Set up" and "Connect your browser", because the image has the software and Docker forwards the two ports.
When Jupyter prints its URLs, open the one that starts with `http://127.0.0.1`.
`$DEMO_WORK` is inside the container and goes away with it, so copy out what you want to keep with `docker cp`.

A second image has no Slurm.

```bash
docker/run.sh
```

There you run a job script with `bash`, such as `bash jobs/ior.sh`, and the output comes to your screen.

## Other sites

The values for one cluster are in one file in [sites/](sites/).
[sites/mogon-nhr.sh](sites/mogon-nhr.sh) is the default and [sites/matrix.sh](sites/matrix.sh) is for Matrix at LLNL.
For a new cluster, copy one of them and change the modules, the work directory, the MPI launch command, the SSH names and the partition.
Select the file before you run `setup.sh` or `env.sh`.

```bash
export DEMO_SITE=matrix
```

## Where things are

| Path | Contents |
|---|---|
| `env.sh` | loads the environment and sets `DEMO_WORK` |
| `setup.sh` | builds the software |
| `jobs/` | the job scripts |
| `view.sh` | the trace viewer |
| `io_share.py` | the share of the run that was I/O, as a table and a chart |
| `sites/` | the values for each cluster |
| `docker/` | two images to run the demo on your own computer |
| `logs/<job name>.out` | the output of the last job with that name |
| `logs/io-share-<benchmark>.png` | the chart from `io_share.py` |
| `$DEMO_WORK` | `/lustre/project/ki-mawahpc/$USER/dftracer-demo` on MOGON NHR |
| `$DEMO_WORK/install` | the Python venv and IOR |
| `$DEMO_WORK/<benchmark>/data` | the files that the benchmark reads and writes |
| `$DEMO_WORK/<benchmark>/traces` | the trace files that DFTracer wrote |
| `$DEMO_WORK/<benchmark>/compact` | the merged trace files |
| `$DEMO_WORK/<benchmark>/analysis-<preset>` | the DFAnalyzer output |

`<benchmark>` is `ior` or `dlio`.
Each run of `jobs/ior.sh` or `jobs/dlio.sh` removes the directory of that benchmark first.

## More

- [DFTracer documentation](https://dftracer.readthedocs.io/)
- [DFAnalyzer](https://github.com/llnl-asr/dfanalyzer), the tool behind `jobs/analyze.sh`
- [dftracer-utils](https://github.com/llnl-asr/dftracer-utils), the source of `dftracer_split`, `dftracer_server` and the Python API behind `io_share.py`

## License

MIT, see [LICENSE](LICENSE).
