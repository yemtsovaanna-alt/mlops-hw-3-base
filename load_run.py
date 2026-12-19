"""Measure one warm-up and 30 requests over HTTP SSE, including failures."""
import argparse
import concurrent.futures
import json
import statistics
import time
from pathlib import Path
from uuid import uuid4

import httpx
from upload_demo import account_api
from knowledge_db import connect

MIX = ["Какой тариф у моей организации? Ответь кратко.",
       "Какой предел размера одного файла на Team? Ответь одной фразой.",
       "Есть ли проблемы с загрузкой в нашем регионе? Кратко."]


def measure(i, mode):
    start=time.monotonic()
    key=str(uuid4())
    row=dict(i=i, question=MIX[i%3], first_ms=None, state="error", request_id=None)
    headers=dict(account_api("alice").header_items())
    try:
        with httpx.stream("POST", f"http://127.0.0.1:58002/dialogs/load-{key}/messages",
                          headers=headers, json=dict(text=row["question"],idempotency_key=key,retrieval=mode),
                          timeout=300) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if line.startswith("event: "): kind=line[7:]
                elif line.startswith("data: "):
                    data=json.loads(line[6:])
                    if kind=="start": row["request_id"]=data["request_id"]
                    if kind=="text" and row["first_ms"] is None and data["text"].strip():
                        row["first_ms"]=round((time.monotonic()-start)*1000)
                    if kind=="finish": row.update(data)
    except httpx.HTTPError as error:
        row["error"]=type(error).__name__
    row["total_ms"]=round((time.monotonic()-start)*1000)
    return row


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=["baseline","candidate"]);p.add_argument("concurrency",type=int)
    args=p.parse_args()
    warm=measure(0,args.mode)
    start=time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(args.concurrency) as pool:
        rows=list(pool.map(lambda i:measure(i,args.mode),range(30)))
    duration=time.monotonic()-start
    with connect() as db:
        for row in [warm,*rows]:
            if row["request_id"]:
                stored=db.execute("SELECT model_calls,provider_attempts FROM agent_requests WHERE id=%s",(row["request_id"],)).fetchone()
                if stored:
                    row["model_calls"]=stored[0]
                    row["tokens"]=sum(a.get("usage",{}).get("total_tokens",0) for a in stored[1])
                    row["retries"]=sum(a["attempt"]>1 for a in stored[1])
    out=dict(mode=args.mode,concurrency=args.concurrency,warmup=warm,requests=rows,
             success=sum(r["state"]=="completed" for r in rows),rps=30/duration)
    for field in ("total_ms","first_ms"):
        values=[r[field] for r in rows if r[field] is not None]
        if len(values)>1:
            out[field]=dict(p50=statistics.median(values),p95=statistics.quantiles(values,n=100,method="inclusive")[94])
    Path(f"reports/load-{args.mode}-{args.concurrency}.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print({k:v for k,v in out.items() if k not in ("warmup","requests")})
