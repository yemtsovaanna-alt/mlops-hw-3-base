"""Run from the repository root with the retrieval dependencies installed."""
import csv
import json
from pathlib import Path

from retrieval import CONFIG, DATA, ENCODER, RANKER, Retriever


def main():
    k = CONFIG["top_k"]
    engine = Retriever()
    rows, attempts = [], []
    for line in (DATA / "cases_dev.jsonl").read_text().splitlines():
        case = json.loads(line)
        for step_no, step in enumerate(case["steps"], 1):
            if step["operation"] != "message":
                continue
            dense, ranked = engine.retrieve(step["text"], step["user_id"])
            gold = step.get("expected_sources", [])
            row = {"case": case["case_id"], "step": step_no, "user": step["user_id"],
                   "question": step["text"], "expected": ", ".join(gold)}
            trace = {}
            for name, result in [("baseline", dense), ("candidate", ranked)]:
                ids = [doc["document_id"] for doc, score in result[:k]]
                row[f"{name}_top{k}"] = ", ".join(ids)
                row[name + "_hit"] = int(bool(set(gold) & set(ids))) if gold else ""
                row[name + "_all"] = int(set(gold) <= set(ids)) if gold else ""
                trace[name] = [{"id": d["document_id"], "version": d["version"], "score": s} for d,s in result]
            rows.append(row)
            attempts.append({**row, "results": trace})
    out = Path(__file__).resolve().parent / "reports"
    with (out / f"dev_top{k}.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    (out / "dev_scores.json").write_text(json.dumps({"encoder": ENCODER, "ranker": RANKER,
        "candidate_pool": CONFIG["candidate_pool"], "k": k, "attempts": attempts}, ensure_ascii=False, indent=2))
    labeled = [r for r in rows if r["expected"]]
    for mode in ("baseline", "candidate"):
        print(mode, "hit", sum(r[mode+"_hit"] for r in labeled), "all", sum(r[mode+"_all"] for r in labeled), "of", len(labeled))


if __name__ == "__main__":
    main()
