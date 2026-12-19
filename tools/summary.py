"""Summarize a saved retrieval run without loading models."""
import argparse
import json
from pathlib import Path


def summarize(report):
    rows = report["attempts"]
    labeled = [row for row in rows if row["expected"]]
    lines = [f"Сообщений: {len(rows)}, с разметкой: {len(labeled)}, k={report['k']}"]
    for mode in ("baseline", "candidate"):
        hits = sum(row[mode + "_hit"] for row in labeled)
        complete = sum(row[mode + "_all"] for row in labeled)
        lines.append(f"{mode}: хотя бы один источник {hits}/{len(labeled)}, все источники {complete}/{len(labeled)}")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, nargs="?",
                        default=Path(__file__).resolve().parents[1] / "reports/dev_scores.json")
    print(summarize(json.loads(parser.parse_args().report.read_text(encoding="utf-8"))))
