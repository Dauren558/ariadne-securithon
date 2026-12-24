"""Compare planning to exhaustive reading against the very same lab activity."""
import argparse
import asyncio
from statistics import median

from lab.node import DEMO, Activity, laboratory
from soc.agent import investigate


async def main(model):
    cases = [*DEMO,
             Activity(rule="transfer", origin="console", destination="both"),
             Activity(rule="transfer", origin="console", destination="both", transfer_id="lost"),
             Activity(rule="access", offline="logins")]
    answers = ["attack","false_positive"] * 3 + ["attack","review","review"]
    totals = {"active":[], "full":[]}
    for i, (act, expected) in enumerate(zip(cases, answers), 1):
        with laboratory(act) as (event, source):
            for mode in totals:
                result = await investigate(event, source, use_model=model, exhaustive=mode=="full")
                n, ms = len(result["observations"]), result["elapsed_ms"]
                totals[mode].append((n,ms))
                print(i, mode, event.rule.value, result["verdict"], n, ms, result["model"]["state"])
                if result["verdict"] != expected or ms >= 60000:
                    raise SystemExit("Unexpected verdict or deadline exceeded")
    for mode, data in totals.items():
        times = [ms for _,ms in data]
        print(f"{mode}: queries={sum(n for n,_ in data)} median_ms={median(times)} max_ms={max(times)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", action="store_true", help="consult local Qwen in adaptive mode")
    asyncio.run(main(parser.parse_args().model))
