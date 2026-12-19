"""Check whether the configured local model is installed without generating tokens."""
import json
import os
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

import yaml


if __name__=="__main__":
    config=yaml.safe_load((Path(__file__).resolve().parents[1]/"configs/llm.yaml").read_text())["ollama"]
    model=os.getenv("OLLAMA_MODEL",config["model"])
    try:
        req=Request(config["endpoint"]+"/api/show",data=json.dumps({"model":model}).encode(),
                    headers={"Content-Type":"application/json"})
        with urlopen(req,timeout=4) as answer:
            details=json.load(answer)["details"]
        print("Ollama:", model, details["quantization_level"])
    except (OSError,URLError,KeyError) as error:
        print("Ollama unavailable:",type(error).__name__)
        raise SystemExit(1)
