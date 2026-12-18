"""Check the evaluation inventory or aggregate paired, externally graded runs."""
import argparse
import json
from pathlib import Path

SKILL = Path(__file__).resolve().parent / "skills" / "apk-reverse"
ARMS = ("with_skill", "without_skill")


def inventory() -> dict[int, int]:
    cases = json.loads((SKILL / "evals/evals.json").read_text(encoding="utf-8"))["evals"]
    counts: dict[int, int] = {}
    for case in cases:
        key = case["id"]
        if type(key) is not int or key < 1 or key in counts:
            raise ValueError("invalid or duplicate case id")
        assertions = case["_assertions"]
        if not isinstance(assertions, list) or not assertions or len(set(assertions)) != len(assertions):
            raise ValueError(f"case {key} needs distinct assertions")
        for field in [case["prompt"], case["expected_output"], *assertions]:
            if not isinstance(field, str) or not field.strip():
                raise ValueError(f"empty field in case {key}")
        for ref in case["_targets_reference"].split(","):
            target = (SKILL / ref.strip()).resolve()
            if not target.is_relative_to(SKILL) or not target.is_file():
                raise ValueError(f"invalid case {key} reference {ref}")
        counts[key] = len(assertions)
    if not counts:
        raise ValueError("no evaluation cases")
    return counts


def aggregate(counts, root):
    rows = []
    for key, size in counts.items():
        scores = {}
        complete = True
        for arm in ARMS:
            path = root / str(key) / arm / "grading.json"
            verdicts = json.loads(path.read_text(encoding="utf-8"))["verdicts"]
            if (not isinstance(verdicts, list) or len(verdicts) != size or
                    any(v not in ("pass", "fail", "ungradable") for v in verdicts)):
                raise ValueError(f"invalid verdicts in {path}")
            scores[arm] = {v: verdicts.count(v) for v in ("pass", "fail", "ungradable")}
            complete &= "ungradable" not in verdicts
        delta = scores["with_skill"]["pass"] - scores["without_skill"]["pass"] if complete else None
        rows.append({"id": key, **scores, "delta": delta,
                     "result": "incomplete" if delta is None else "improved" if delta > 0 else "review"})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, help="iteration directory with paired grading files")
    args = parser.parse_args()
    try:
        counts = inventory()
        if args.results is None:
            print(f"Validated {len(counts)} cases and {sum(counts.values())} assertions. No model was run.")
            return
        rows = aggregate(counts, args.results)
        path = args.results / "benchmark.json"
        path.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {path}")
        if any(row["result"] != "improved" for row in rows):
            raise SystemExit(1)
    except (ValueError, KeyError, OSError, TypeError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
