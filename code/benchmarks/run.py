"""Re-run paper Table 5 on separately downloaded, checksum-pinned public data."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from rem_candidate import ReviewMemory
from rem_chat import RemMemory as Fast
from rem_r1p import RemMemory as RC1


def stable_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def clock(value):
    return datetime.strptime(value, "%Y/%m/%d (%a) %H:%M").replace(tzinfo=timezone.utc).isoformat()


def project(entry, case):
    dates, sessions = entry["haystack_dates"], entry["haystack_sessions"]
    if len(dates) != len(sessions):
        raise ValueError("Date and session count mismatch")
    events = []
    original_sessions = {}
    for number, index in enumerate(sorted(range(len(dates)), key=lambda i: clock(dates[i])), 1):
        session = f"session-{number:03d}"
        original_sessions[session] = index
        for turn in sessions[index]:
            events.append(dict(owner_id=case, session_id=session, role=turn["role"],
                               text=turn["content"], id=f"{case}.{len(events):04d}",
                               occurred_at=clock(dates[index])))
    projection = dict(question=entry["question"], clock=clock(entry["question_date"]), events=events)
    return projection, original_sessions


def evaluate(create_memory, case, projection, repeats):
    with create_memory(case) as memory:
        for event in projection["events"]:
            memory.append(event)
        times = []
        original = None
        for _ in range(repeats):
            start = perf_counter_ns()
            result = memory.recall(projection["question"], query_clock=projection["clock"])
            memory.validate(result)
            times.append((perf_counter_ns() - start) / 1e6)
            text = result["augmentation_text"].encode()
            if original is not None and text != original:
                raise ValueError(f"Non-reproducible evidence for {case}")
            original = text
    return result, original, median(times)


def score(result, entry, original_sessions):
    refs = set(entry["answer_session_ids"])
    old_ids = entry["haystack_session_ids"]
    marked = set()
    position = 0
    for _, index in original_sessions.items():
        for turn in entry["haystack_sessions"][index]:
            if turn.get("has_answer") is True:
                marked.add(position)
            position += 1
    events = result["packet"]["evidence"]
    hits = {int(event["id"].rsplit(".", 1)[1]) for event in events} & marked
    session_hits = {old_ids[original_sessions[event["session_id"]]] for event in events} & refs
    return len(hits), len(marked), len(session_hits), len(refs), bool(marked) and hits == marked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="Pinned upstream longmemeval_s_cleaned.json")
    parser.add_argument("--repeats", type=int, default=4)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    selection = json.loads(Path(__file__).with_name("selection.json").read_bytes())
    with args.data.open("rb") as f:
        digest = sha256()
        for chunk in iter(lambda: f.read(2**20), b""):
            digest.update(chunk)
    if digest.hexdigest() != selection["source"]:
        parser.error("dataset SHA-256 does not match the pinned upstream file")
    wanted = {row["id"] for row in selection["rows"]}
    lookup = {r["question_id"]: r for r in json.loads(args.data.read_bytes()) if r["question_id"] in wanted}
    engines = {
        "rc1": lambda owner: RC1(":memory:", owner),
        "fast": lambda owner: Fast(":memory:", owner),
        "adjacent": lambda owner: ReviewMemory(":memory:", owner, policy="pair"),
        "rank": lambda owner: ReviewMemory(":memory:", owner, policy="rank"),
    }
    totals = {name: dict(full=0, turns_hit=0, turns_total=0, sessions_hit=0, sessions_total=0,
                         tokens=[], milliseconds=[]) for name in engines}
    equal = 0
    for number, row in enumerate(selection["rows"]):
        case, entry = row["code"], lookup[row["id"]]
        projection, original_sessions = project(entry, case)
        if sha256(stable_json(projection)).hexdigest() != row["input_sha256"]:
            raise ValueError(f"Unexpected input projection for {case}")
        order = list(engines)
        order = order[number % len(order):] + order[:number % len(order)]
        evidence = {}
        for name in order:
            result, evidence[name], duration = evaluate(engines[name], case, projection, args.repeats)
            turns_hit, turns_total, sessions_hit, sessions_total, full = score(result, entry, original_sessions)
            t = totals[name]
            for key, value in [
                ("full", full), ("turns_hit", turns_hit), ("turns_total", turns_total),
                ("sessions_hit", sessions_hit), ("sessions_total", sessions_total),
            ]:
                t[key] += value
            t["tokens"].append(result["packet"]["used_tokens"])
            t["milliseconds"].append(duration)
        equal += evidence["fast"] == evidence["rc1"]
    for t in totals.values():
        t["mean_tokens"] = round(sum(t["tokens"]) / len(t.pop("tokens")), 1)
        t["median_recall_validate_ms"] = round(median(t.pop("milliseconds")), 1)
    print(json.dumps(dict(cases=len(selection["rows"]), fast_rc1_byte_equal=equal,
                          policies=totals), indent=2))


if __name__ == "__main__":
    main()
