"""Controlled local exercise. Each combination starts its own fresh loopback worker."""
import asyncio
from collections import Counter
import csv
from itertools import product
from pathlib import Path
from statistics import median

from lab.node import Activity, Rule, laboratory
from soc.agent import investigate

OPTIONS = {
    "rule": list(Rule),
    "origin": ["scheduler", "console"],
    "destination": ["vault", "stage", "both"],
    "mfa": ["verified", "bypassed"],
    "build": ["release", "local"],
    "permit": ["approved", "denied", "missing"],
}


async def main():
    rows = []
    for values in product(*OPTIONS.values()):
        params = dict(zip(OPTIONS, values))
        job = Activity(**params)
        with laboratory(job) as (a, source):
            active = await investigate(a,source,use_model=False)
            full = await investigate(a,source,use_model=False,exhaustive=True)
        # Invariants, not ground truth labels for the entire matrix.
        safe_to_close = (job.permit=="approved" and job.destination=="vault"
                         and job.mfa=="verified" and job.build=="release")
        verdict = active["verdict"]
        rows.append(dict(**params, verdict=verdict, checks=len(active["observations"]),
                         elapsed_ms=active["elapsed_ms"], full_verdict=full["verdict"],
                         full_ms=full["elapsed_ms"], unsafe_closure=int(
                             verdict=="false_positive" and not safe_to_close),
                         missing_misread=int(job.permit=="missing" and verdict!="review")))
    output = Path(__file__).resolve().parents[1]/"docs"/"matrix.csv"
    with output.open("w", newline="",encoding="utf8") as stream:
        writer = csv.DictWriter(stream,fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(Counter(r["verdict"] for r in rows))
    print("steps",sum(r["checks"] for r in rows),"vs",len(rows)*8)
    print("disagreements",sum(r["full_verdict"]!=r["verdict"] for r in rows))
    print("median_ms",median(r["elapsed_ms"] for r in rows),"max_ms",max(r["elapsed_ms"] for r in rows))
    print("unsafe_closure",sum(r["unsafe_closure"] for r in rows),
          "missing_misread",sum(r["missing_misread"] for r in rows))
    if any(r["unsafe_closure"] or r["missing_misread"] or r["elapsed_ms"]>=60000 for r in rows):
        raise SystemExit("Matrix invariant failed")


if __name__=="__main__":
    asyncio.run(main())
