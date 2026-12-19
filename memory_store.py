"""Owner-scoped user preferences and their atomic pgvector representation."""
import json
from functools import lru_cache

from knowledge_db import connect
from settings import settings


@lru_cache(maxsize=1)
def encoder():
    from retrieval import ENCODER, SentenceTransformer, model_args
    return SentenceTransformer(**model_args("NIMBUS_ENCODER_PATH", ENCODER), device="cpu")


def vector(text):
    return json.dumps(encoder().encode(text, normalize_embeddings=True).tolist())


def write(actor, key, value):
    embedding = vector(f"passage: {key}: {value}")
    with connect() as db:
        version, = db.execute("""INSERT INTO user_memory(tenant_id,user_id,memory_key,value,embedding)
            VALUES (%s,%s,%s,%s,%s::vector)
            ON CONFLICT(tenant_id,user_id,memory_key) DO UPDATE SET
                version=user_memory.version+(user_memory.value IS DISTINCT FROM excluded.value)::int,
                changed_at=CASE WHEN user_memory.value IS DISTINCT FROM excluded.value THEN now() ELSE user_memory.changed_at END,
                deleted=false, value=excluded.value, embedding=excluded.embedding
            RETURNING version""", (actor["tenant_id"], actor["user_id"], key, value, embedding)).fetchone()
    return {"key": key, "version": version, "value": value}


def forget(actor, key):
    with connect() as db:
        db.execute("""UPDATE user_memory SET changed_at=now(), deleted=true, version=version+1, value=NULL, embedding=NULL
            WHERE tenant_id=%s AND user_id=%s AND memory_key=%s AND NOT deleted""",
            (actor["tenant_id"], actor["user_id"], key))
    return {"key": key, "deleted": True}


def find(actor, query):
    owner = (actor["tenant_id"], actor["user_id"])
    with connect() as db:
        if not db.execute("SELECT 1 FROM user_memory WHERE tenant_id=%s AND user_id=%s AND NOT deleted LIMIT 1", owner).fetchone():
            return []
        rows = db.execute("""SELECT memory_key,version,value FROM user_memory
            WHERE tenant_id=%s AND user_id=%s AND NOT deleted
            ORDER BY embedding <=> %s::vector,memory_key LIMIT %s""",
            (*owner, vector("query: " + query), settings("agent")["memory_top_k"])).fetchall()
    return [dict(key=k, version=v, value=t) for k,v,t in rows]


def rebuild():
    with connect() as db:
        rows = db.execute("SELECT tenant_id,user_id,memory_key,version,value FROM user_memory WHERE NOT deleted").fetchall()
        for tenant,user,key,version,value in rows:
            db.execute("""UPDATE user_memory SET embedding=%s::vector WHERE tenant_id=%s AND user_id=%s
                AND memory_key=%s AND version=%s AND NOT deleted""",
                (vector(f"passage: {key}: {value}"), tenant,user,key,version))


if __name__ == "__main__":
    rebuild()
