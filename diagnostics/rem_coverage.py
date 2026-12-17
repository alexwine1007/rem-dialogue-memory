"""Score labeled conversational retrieval from opaque IDs, offline. Python 3.10+."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys


def ids(row, key):
    values = row[key]
    if (not isinstance(values, list) or
            any(not isinstance(v, str) or not v.strip() for v in values) or
            len(set(values)) != len(values)):
        raise ValueError(f"{key} must be an array of distinct nonempty strings")
    return set(values)


def score(row):
    mapping = row["sessions"]
    if not isinstance(mapping, dict) or any(
            not isinstance(s, str) or not s.strip() or not k.strip()
            for k, s in mapping.items()):
        raise ValueError("sessions must map turn IDs to nonempty session IDs")
    selected = ids(row, "retrieved")
    required = ids(row, "required")
    avoid = ids(row, "distractors")
    if (required & avoid) or (selected | required | avoid) - mapping.keys():
        raise ValueError("check annotation overlap or unknown turn IDs")
    if not required:
        return {"kind": "unrelated", "empty": not selected}
    ref = {mapping[k] for k in required}
    sessions = {mapping[k] for k in selected}
    return {
        "kind": "related",
        "session_hit": bool(sessions & ref),
        "turn_hit": bool(selected & required),
        "complete": required <= selected,
        "interference": bool(selected & avoid),
        "clean_complete": required <= selected and not selected & avoid,
        "missing": sorted(required - selected),
        "distractors_retrieved": sorted(selected & avoid),
    }


def audit(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a nonempty JSON array")
    results = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {
            "id", "sessions", "retrieved", "required", "distractors"
        }:
            raise ValueError("use the five fields in example.json")
        key = row["id"]
        if not isinstance(key, str) or not key.strip() or key in results:
            raise ValueError("each row needs a distinct nonempty string id")
        results[key] = score(row)
    c = Counter()
    for result in results.values():
        c[result["kind"]] += 1
        for k, value in result.items():
            if isinstance(value, bool):
                c[k] += int(value)
    return {"counts": {k: c[k] for k in (
        "related", "session_hit", "turn_hit", "complete", "interference",
        "clean_complete", "unrelated", "empty")}, "cases": results}


def unique_keys(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate JSON object key")
    return dict(pairs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", nargs="?", type=Path,
                        default=Path(__file__).with_name("example.json"))
    args = parser.parse_args()
    try:
        text = args.file.read_text(encoding="utf-8")
        print(json.dumps(audit(json.loads(text, object_pairs_hook=unique_keys)), indent=2))
    except (ValueError, OSError) as err:
        print(f"Invalid input: {err}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
