"""Limit the UTF-8 bytes of the actual JSON body sent to the model."""
import json
from copy import deepcopy


class ContextBudgetExceeded(ValueError):
    pass


def encode(payload):
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def fit(payload, limit):
    body = encode(payload)
    removed = {"history_pairs": 0, "memory_facts": 0, "documents": 0}
    if len(body) <= limit:
        return body, removed
    messages = deepcopy(payload["messages"])
    payload = {**payload, "messages": messages}
    current = max(i for i, msg in enumerate(messages) if msg["role"] == "user")
    while len(body) > limit:
        if current >= 3 and messages[1]["role"] == "user" and messages[2]["role"] == "assistant":
            del messages[1:3]
            current -= 2
            removed["history_pairs"] += 1
        elif current > 1 and messages[current - 1].get("name") == "user_preferences":
            msg = messages[current - 1]
            facts = json.loads(msg["content"])
            facts.pop()
            if facts:
                msg["content"] = json.dumps(facts, ensure_ascii=False)
            else:
                del messages[current - 1]
                current -= 1
            removed["memory_facts"] += 1
        else:
            search_ids = {call["id"] for msg in messages for call in msg.get("tool_calls", [])
                          if call["function"]["name"] == "search_knowledge"}
            for msg in messages:
                if msg.get("tool_call_id") not in search_ids:
                    continue
                result = json.loads(msg["content"])
                if result.get("documents"):
                    result["documents"].pop()
                elif "document_id" in result:
                    result = {"documents": []}
                else:
                    continue
                msg["content"] = json.dumps(result, ensure_ascii=False)
                removed["documents"] += 1
                break
            else:
                raise ContextBudgetExceeded("input_byte_limit")
        body = encode(payload)
    return body, removed
