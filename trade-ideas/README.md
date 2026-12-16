# Trade Ideas replacement: qlib + RD-Agent on your own machine

A daily S&P 500 scanner (top 10 long and short ideas with the 3 factors driving each) built on
Microsoft's [qlib](https://github.com/microsoft/qlib), with [RD-Agent](https://github.com/microsoft/RD-Agent)
set up to search for new factors.

**Research and paper only.** Nothing here places orders or connects to a broker.

## Where things stand

| Step | Status |
|---|---|
| 1. qlib from source, US daily data | Done |
| 2. LightGBM Alpha158 benchmark | Done, results below |
| 3. RD-Agent factor loop, 5 rounds | **Not run: needs your model key.** Set up and tested up to the point where the model is called |
| 4. Benchmark again with kept factors | Waiting on step 3. The comparison tool is tested and runs as part of the same command |
| 5. Daily scanner | Done, on the benchmark model |

## Setup

```bash
bash setup/install.sh
```

Installs qlib and RD-Agent from source into two Python 3.10 environments, downloads qlib's US data
to `~/.qlib/qlib_data/us_data`, and points RD-Agent at it (RD-Agent ships set up for Chinese
stocks and a GPU image; `setup/patch_rdagent_us.sh` switches it to the S&P 500 and a CPU image).
Needs git, Python 3.10 and Docker. On Windows use WSL2.

