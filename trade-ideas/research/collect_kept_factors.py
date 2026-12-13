#!/usr/bin/env python3
"""After `rdagent fin_factor` has run: copy the code of every factor RD-Agent decided to keep into factors/.

  .venv-rdagent/bin/python research/collect_kept_factors.py            # newest run under log/
  .venv-rdagent/bin/python research/collect_kept_factors.py log/<run>  # a specific run
"""
import re
import sys
from pathlib import Path

from rdagent.core.serialization import load

ROOT = Path(__file__).resolve().parent.parent
run = Path(sys.argv[1]) if len(sys.argv) > 1 else max((ROOT / "log").glob("*/__session__"), key=lambda p: p.stat().st_mtime).parent
steps = sorted((run / "__session__").glob("*/*_*"), key=lambda p: (int(p.parent.name), int(p.name.split("_")[0])))
if not steps:
    sys.exit(f"No saved loop steps under {run}")
with steps[-1].open("rb") as f:
    loop = load(f)
out = ROOT / "factors"
out.mkdir(exist_ok=True)
kept = rounds = 0
for exp, feedback in loop.trace.hist:
    rounds += 1
    if not getattr(feedback, "decision", False):
        continue
    for task, ws in zip(exp.sub_tasks, exp.sub_workspace_list):
        code = (ws.file_dict or {}).get("factor.py") if ws is not None else None
        if code:
            name = re.sub(r"\W+", "_", getattr(task, "factor_name", f"factor_{kept}"))
            (out / f"{name}.py").write_text(code)
            kept += 1
            print("kept:", name)
print(f"{rounds} rounds read from {run.name}, {kept} factor files written to factors/")
