"""Verify matching against the synthetic answer key, excluded from inputs."""
import csv
import json
from matching import FIELDS, SAMPLE, match


def evaluate():
    rows = match({name:(SAMPLE / f"{name}.csv").read_bytes() for name in FIELDS})
    with (SAMPLE / "expected_results.csv").open(newline="", encoding="utf-8-sig") as f:
        key = {(r["invoice_id"],r["invoice_line"]):r for r in csv.DictReader(f)}
    seen, lines = set(), []
    for r in rows:
        identity = r["invoice_id"],r["invoice_line"]
        k = key.get(identity)
        flags = [f["code"] for f in r["flags"]]
        correct = bool(k) and r["po_id"]==k["po_id"] and r["po_line"]==k["po_line"] and r["match_status"]==k["expected_status"] and flags==[x for x in k["expected_flags"].split("|") if x]
        lines.append({"invoice_id":identity[0],"invoice_line":identity[1],"status":r["match_status"],"flags":flags,"correct":correct})
        seen.add(identity)
    n = len(rows)
    return {"invoice_lines":n, "matches":sum(r["status"]=="MATCH" for r in lines),
            "for_review":sum(r["status"]=="REVIEW" for r in lines),
            "exact_answer_key_agreement":sum(r["correct"] for r in lines),
            "missing_answer_key_rows":len(key.keys()-seen),"rows":lines}


if __name__ == "__main__":
    result=evaluate()
    print(json.dumps(result,indent=2))
    raise SystemExit(result["exact_answer_key_agreement"]!=result["invoice_lines"] or bool(result["missing_answer_key_rows"]))
