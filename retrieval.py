"""Dense retrieval and optional cross-encoder reranking over the NimbusDesk corpus."""
import json
import os
from pathlib import Path

from knowledge_db import nearest
from settings import settings
from sentence_transformers import CrossEncoder, SentenceTransformer

DATA = Path(__file__).resolve().parent / "data"
CONFIG = settings("retrieval")
ENCODER = (CONFIG["encoder"]["name"], CONFIG["encoder"]["revision"])
RANKER = (CONFIG["ranker"]["name"], CONFIG["ranker"]["revision"])


def model_args(env, model):
    if path := os.environ.get(env):
        return {"model_name_or_path": path}
    return {"model_name_or_path": model[0], "revision": model[1]}


class Retriever:
    def __init__(self, rerank=True):
        self.encoder = SentenceTransformer(**model_args("NIMBUS_ENCODER_PATH", ENCODER), device="cpu")
        self.ranker = CrossEncoder(**model_args("NIMBUS_RANKER_PATH", RANKER), device="cpu") if rerank else None
        state = json.loads((DATA / "service_state.json").read_text())
        self.identities = {row["user_id"]: row for row in state["identities"]}

    def retrieve(self, query, user):
        identity = self.identities[user]
        vector = self.encoder.encode("query: " + query, normalize_embeddings=True)
        dense = nearest(vector, identity, CONFIG["candidate_pool"])
        if self.ranker is None or not dense:
            return dense, []
        docs = [doc for doc, score in dense]
        scores = self.ranker.predict([(query, doc["title"] + "\n" + doc["text"]) for doc in docs],
                                     show_progress_bar=False)
        return dense, sorted(zip(docs, map(float, scores)), key=lambda row: -row[1])
