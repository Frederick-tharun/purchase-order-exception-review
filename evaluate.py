"""Compare held-out retrieval; report workflow misses separately from ranking."""
import argparse
import json
import time
from review import Retriever, fixtures, MODEL, VERSION


def evaluate(mode, rows):
    engine = Retriever(mode)
    ranks, asked = [], 0
    abstained_ood = accepted_in = correct_in = 0
    review_rows, timings = [], []
    for row in rows:
        t = time.perf_counter()
        ranked = engine.rank(row["q"])
        recommendation = engine.recommend(row["q"])
        timings.append((time.perf_counter()-t)*1000)
        if row["id"]:
            asked += 1
            r = next(i for i, doc in enumerate(ranked, 1) if doc["id"] == row["id"])
            ranks.append(r)
            if recommendation["status"] == "pending":
                accepted_in += 1
                correct_in += recommendation["evidence"][0]["id"] == row["id"]
        else:
            r = None
            abstained_ood += recommendation["status"] == "abstained"
        review_rows.append({"query":row["q"],"expected":row["id"],"first":ranked[0]["id"],
                            "gold_rank":r,"workflow_status":recommendation["status"]})
    return {"r1": round(sum(r == 1 for r in ranks)/asked, 4), "r3": round(sum(r <= 3 for r in ranks)/asked, 4),
            "mrr": round(sum(1/r for r in ranks)/asked, 4),
            "accepted_in_scope": accepted_in, "correct_accepted_in_scope": correct_in,
            "in_scope": asked, "ood_abstentions": abstained_ood, "out_of_scope": len(rows)-asked,
            "median_rank_and_recommend_ms":round(sorted(timings)[len(timings)//2], 3),
            "cases": review_rows}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--split", choices=["dev","eval"], default="eval")
    p.add_argument("--keyword-only", action="store_true")
    args = p.parse_args()
    modes = ["keyword"] if args.keyword_only else ["keyword","hybrid"]
    rows = fixtures(args.split)
    print(json.dumps({"split":args.split,"policy_version":VERSION,"embedding":MODEL,
                      "results":{m:evaluate(m,rows) for m in modes}}, indent=2))
