#!/usr/bin/env python3
"""Step 4: run the LightGBM Alpha158 benchmark with and without the extra factors in factors/,
on the same S&P 500 test years (2017-01 to 2020-08) with 0.1% cost per side.

  .venv/bin/python research/compare.py                 # uses factors/*.py
  .venv/bin/python research/compare.py --factors DIR   # another folder of factor files
"""
import argparse
import os
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

warnings.filterwarnings("ignore")
os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
ROOT = Path(__file__).resolve().parent.parent
CFG = yaml.safe_load((ROOT / "configs" / "baseline_us_alpha158.yaml").read_text())


def factor_table(folder: Path) -> pd.DataFrame:
    from qlib.data import D
    files = sorted(folder.glob("*.py"))
    if not files:
        sys.exit(f"No factor files in {folder}. Run the RD-Agent loop and research/collect_kept_factors.py first.")
    pv = D.features(D.instruments("sp500"), ["$open", "$close", "$high", "$low", "$volume", "$factor"],
                    freq="day").swaplevel().sort_index().loc["2008-12-29":].sort_index()
    cols = []
    with tempfile.TemporaryDirectory() as tmp:
        pv.to_hdf(Path(tmp) / "daily_pv.h5", key="data")
        for f in files:
            (Path(tmp) / "result.h5").unlink(missing_ok=True)
            r = subprocess.run([sys.executable, str(f)], cwd=tmp, capture_output=True, text=True)
            if r.returncode or not (Path(tmp) / "result.h5").exists():
                print(f"factor {f.name} failed and is left out: {r.stderr.strip().splitlines()[-1:]}")
                continue
            res = pd.read_hdf(Path(tmp) / "result.h5")
            res = res.iloc[:, 0] if isinstance(res, pd.DataFrame) else res
            cols.append(res.rename(f.stem).replace([np.inf, -np.inf], np.nan))
    df = pd.concat(cols, axis=1).sort_index()
    df.index.names = ["datetime", "instrument"]
    df.columns = pd.MultiIndex.from_product([["feature"], df.columns])
    return df


def run(name: str, extra: pd.DataFrame | None) -> dict:
    from qlib.contrib.data.loader import Alpha158DL
    from qlib.data.dataset import DatasetH
    from qlib.data.dataset.handler import DataHandlerLP
    from qlib.data.dataset.loader import NestedDataLoader, StaticDataLoader
    from qlib.utils import init_instance_by_config
    from qlib.workflow import R
    from qlib.workflow.record_temp import PortAnaRecord, SigAnaRecord, SignalRecord

    task = CFG["task"]
    model = init_instance_by_config(task["model"])
    if extra is None:
        dataset = init_instance_by_config(task["dataset"])
    else:
        h = CFG["data_handler_config"]
        fields, names = Alpha158DL.get_feature_config()
        label = ["Ref($close, -2)/Ref($close, -1) - 1"]
        handler = DataHandlerLP(
            instruments=h["instruments"], start_time=str(h["start_time"]), end_time=str(h["end_time"]),
            data_loader=NestedDataLoader(dataloader_l=[
                {"class": "qlib.contrib.data.loader.Alpha158DL",
                 "kwargs": {"config": {"feature": (fields, names), "label": (label, ["LABEL0"])}}},
                StaticDataLoader(config=extra)]),
            infer_processors=[],
            learn_processors=[{"class": "DropnaLabel"},
                              {"class": "CSZScoreNorm", "kwargs": {"fields_group": "label"}}])
        dataset = DatasetH(handler, segments={k: tuple(str(x) for x in v)
                                              for k, v in task["dataset"]["kwargs"]["segments"].items()})
    with R.start(experiment_name=name):
        model.fit(dataset)
        rec = R.get_recorder()
        SignalRecord(model, dataset, rec).generate()
        SigAnaRecord(rec, ana_long_short=False, ann_scaler=252).generate()
        PortAnaRecord(rec, CFG["port_analysis_config"], "day").generate()
        return rec.list_metrics()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--factors", type=Path, default=ROOT / "factors")
    a = ap.parse_args()
    import qlib
    qlib.init(**CFG["qlib_init"])
    extra = factor_table(a.factors)
    names = [c[1] for c in extra.columns]
    base, plus = run("baseline_alpha158", None), run("alpha158_plus_factors", extra)
    rows = [("IC", "IC", 4, 1), ("Rank IC", "Rank IC", 4, 1),
            ("Yearly return vs S&P 500 after 0.1% cost", "1day.excess_return_with_cost.annualized_return", 2, 100),
            ("Yearly return vs S&P 500 before cost", "1day.excess_return_without_cost.annualized_return", 2, 100),
            ("Max drawdown vs S&P 500 after cost", "1day.excess_return_with_cost.max_drawdown", 2, 100)]
    seg = CFG["task"]["dataset"]["kwargs"]["segments"]["test"]
    out = [f"# Alpha158 benchmark with and without extra factors", "",
           f"S&P 500, test years {seg[0]} to {seg[1]}, top-50 strategy, 0.1% cost per side.",
           f"Extra factors ({len(names)}): {', '.join(names)}", "",
           "| | Alpha158 only | Alpha158 + factors |", "|---|---|---|"]
    for label, key, nd, mult in rows:
        unit = "%" if mult == 100 else ""
        out.append(f"| {label} | {base[key] * mult:.{nd}f}{unit} | {plus[key] * mult:.{nd}f}{unit} |")
    text = "\n".join(out)
    (ROOT / "research" / "comparison.md").write_text(text + "\n")
    print("\n" + text)


if __name__ == "__main__":
    main()
