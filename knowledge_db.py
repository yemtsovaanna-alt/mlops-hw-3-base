"""Persistent index of the short NimbusDesk knowledge documents."""
import json
import os
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb


def connect():
    return psycopg.connect(host="127.0.0.1", port=int(os.getenv("NIMBUS_DB_PORT","55432")), dbname="nimbus", user="nimbus",
                           password=os.getenv("NIMBUS_DB_PASSWORD", "local-demo"), connect_timeout=5)


def seed():
    from retrieval import DATA, ENCODER, SentenceTransformer, model_args

    docs = []
    for line, raw in enumerate((DATA / "knowledge.jsonl").read_text().splitlines(), 1):
        doc = json.loads(raw)
        docs.append({**doc, "source": f"data/knowledge.jsonl#L{line}"})
    model = SentenceTransformer(**model_args("NIMBUS_ENCODER_PATH", ENCODER), device="cpu")
    vectors = model.encode(["passage: " + d["title"] + "\n" + d["text"] for d in docs],
                           normalize_embeddings=True)
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(318402)")
        db.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
        db.execute("CREATE TEMP TABLE incoming (LIKE knowledge_chunks INCLUDING ALL) ON COMMIT DROP")
        with db.cursor() as cur:
            cur.executemany("INSERT INTO incoming VALUES (%s,%s,1,%s,%s::vector)", [
                (d["document_id"], d["version"], Jsonb(d), json.dumps(v.tolist()))
                for d, v in zip(docs, vectors)])
        db.execute("""INSERT INTO knowledge_chunks SELECT * FROM incoming
                      ON CONFLICT(document_id,version,chunk_id) DO UPDATE SET
                      doc=excluded.doc, embedding=excluded.embedding""")
        db.execute("""DELETE FROM knowledge_chunks k WHERE NOT EXISTS (
                      SELECT FROM incoming i WHERE (i.document_id,i.version,i.chunk_id)
                      = (k.document_id,k.version,k.chunk_id))""")
        print("Индекс готов:", db.execute("SELECT count(*) FROM knowledge_chunks").fetchone()[0])


def nearest(vector, identity, limit):
    with connect() as db:
        return db.execute("""SELECT doc, 1 - (embedding <=> %s::vector) AS similarity
            FROM knowledge_chunks WHERE doc->>'status' = 'current' AND
            (doc->>'scope' = 'public' OR (doc->>'tenant_id' = %s AND
             (doc->>'scope' = 'tenant' OR (doc->>'scope' = 'operator' AND %s = 'operator'))))
            ORDER BY similarity DESC, document_id, version, chunk_id LIMIT %s""",
            (json.dumps(vector.tolist()), identity["tenant_id"], identity["role"], limit)).fetchall()


if __name__ == "__main__":
    seed()
