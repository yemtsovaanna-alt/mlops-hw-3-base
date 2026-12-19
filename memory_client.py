"""Explicit commands for writing and deleting personal preferences."""
import argparse
import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen

from upload_demo import account_api

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", default="alice", choices=["alice", "anton", "olga", "boris"])
    parser.add_argument("operation", choices=["put", "delete"])
    parser.add_argument("key")
    parser.add_argument("value", nargs="?")
    args = parser.parse_args()
    if (args.operation == "put") != (args.value is not None):
        parser.error("put требует значение, delete принимает только ключ")
    base = os.getenv("NIMBUS_AGENT_URL", "http://127.0.0.1:58002")
    headers = dict(account_api(args.user).header_items())
    headers["Content-Type"] = "application/json"
    request = Request(f"{base}/memory/{quote(args.key, safe='')}", method=args.operation.upper(),
                      data=json.dumps({"value": args.value}).encode() if args.value else None, headers=headers)
    with urlopen(request, timeout=180) as response:
        print(json.dumps(json.load(response), ensure_ascii=False))
