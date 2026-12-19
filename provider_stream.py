"""Bounded retries before the provider starts delivering SSE data."""
import asyncio
import json
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from time import monotonic

import httpx

from context_budget import fit


def retry_delay(header, fallback):
    if header:
        try:
            return max(fallback, int(header))
        except ValueError:
            try:
                return max(fallback, (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass
    return fallback


async def lines(client, url, payload, counts, config, step):
    body, removed = fit(payload, config["max_input_bytes"])
    for attempt in range(config["max_retries"] + 1):
        started = monotonic()
        counts["calls"] += 1
        record = {"step": step, "attempt": attempt + 1, "model": payload["model"],
                  "input_bytes": len(body), "removed": removed}
        record["context"] = json.loads(body)["messages"]
        counts["attempts"].append(record)
        received = False
        header = None
        try:
            async with client.stream("POST", url, content=body, headers={"Content-Type": "application/json"}) as response:
                record["http_status"] = response.status_code
                header = response.headers.get("Retry-After")
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if line.startswith("data:"):
                        if not received:
                            record["first_delta_ms"] = round((monotonic()-started)*1000)
                        received = True
                    yield line
                record["outcome"] = "ok"
                return
        except (httpx.HTTPStatusError, httpx.TransportError) as exc:
            status = record.get("http_status", 0)
            transient = isinstance(exc, httpx.TransportError) or status == 429 or 500 <= status < 600
            if received or not transient or attempt >= config["max_retries"]:
                record["outcome"] = "error"
                raise
            delay = retry_delay(header, config["backoff_seconds"] * 2 ** attempt)
            record.update(outcome="retry", wait_seconds=delay)
        finally:
            record["duration_ms"] = round((monotonic() - started) * 1000)
        await asyncio.sleep(delay)
