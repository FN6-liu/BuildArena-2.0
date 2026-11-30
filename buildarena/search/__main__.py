"""Run one search batch from a Python template and an optional JSON policy."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path

from . import run_batch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template", help="Importable Python module exporting TEMPLATE")
    parser.add_argument("--out", required=True, type=Path, help="Persistent experiment directory")
    parser.add_argument("--policy", type=Path, help="Agent policy JSON file")
    parser.add_argument("--track-spec", type=Path, help="Extract named quantities for every recorded candidate")
    parser.add_argument("--chat", action="store_true", help="Hand the next strategy decision back to this chat")
    parser.add_argument("--reply", type=Path, help="JSON reply to the outstanding --chat request")
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--simulation-batch-size", type=int, default=1,
                        help="Maximum prepared candidates to evaluate together in Besiege")
    parser.add_argument("--budget", type=int, required=True, help="Total number of trials across batches")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    if args.track_spec:
        os.environ["BUILDARENA_TRACK_SPEC"] = str(args.track_spec.resolve(strict=True))
    template = import_module(args.template).TEMPLATE
    rule = json.loads(args.policy.read_text(encoding="utf-8-sig")) if args.policy else None
    reply = None
    if args.reply:
        reply = json.loads(args.reply.read_text(encoding="utf-8-sig"))
        if not isinstance(reply, dict):
            parser.error("--reply requires a JSON object")
    result = run_batch(template, args.out, budget=args.budget, batch_size=args.batch_size,
                       simulation_batch_size=args.simulation_batch_size, seed=args.seed, policy=rule,
                       chat=args.chat, reply=reply)
    summary = {k: result[k] for k in ("added", "remaining", "stop", "best")}
    added = result["added"]
    summary["trial_results"] = [
        {k: trial[k] for k in ("id", "status", "score", "metrics", "error") if k in trial}
        for trial in (result["trials"][-added:] if added else [])
    ]
    if result["stop"] == "awaiting_advice":
        summary["request_file"] = str((args.out / result["advice_request"]["file"]).resolve())
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
