"""NimbusDesk domain API."""
import json
import os
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Literal
from uuid import UUID, uuid4
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

import psycopg
from contracts import AccountResult, StatusResult, ProposalResult, TicketResult
from fastapi import Depends, FastAPI, HTTPException, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

@asynccontextmanager
async def lifespan(app):
    with psycopg.connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(318402)")
        db.execute(Path(__file__).with_name("schema.sql").read_text())
        for ticket in state["tickets"]:
            db.execute("INSERT INTO tickets(id, tenant_id, user_id, body) VALUES (%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING",
                       (ticket["ticket_id"], ticket["tenant_id"], ticket["user_id"], Jsonb(ticket)))
    yield


app = FastAPI(title="NimbusDesk domain API", lifespan=lifespan)
auth = HTTPBearer(auto_error=False)
state = json.loads((Path(__file__).parent / "data/service_state.json").read_text())
accounts = {row["tenant_id"]: row for row in state["accounts"]}
statuses = {(row["region"], row["service_id"]): row for row in state["service_statuses"]}


def current_identity(credentials: HTTPAuthorizationCredentials = Depends(auth)):
    if credentials:
        for identity in state["identities"]:
            token = os.environ.get("NIMBUS_TOKEN_" + identity["user_id"].upper())
            if token and credentials.credentials == token:
                return identity
    raise HTTPException(401, "Bearer token required")


def current_account(identity=Depends(current_identity)):
    return accounts[identity["tenant_id"]]


@app.get("/health")
def health():
    try:
        with psycopg.connect(connect_timeout=3) as db:
            db.execute("SELECT 1").fetchone()
    except psycopg.Error:
        raise HTTPException(503, "PostgreSQL unavailable")
    return {"service": "ok", "postgres": "ok"}


@app.get("/account", responses={200: {"model": AccountResult}})
def account(info=Depends(current_account)):
    return info


@app.get("/services/{service_id}/status", responses={200: {"model": StatusResult}})
def service_status(service_id: str, info=Depends(current_account)):
    result = statuses.get((info["region"], service_id))
    if result is None:
        raise HTTPException(404, "Unknown service")
    return result


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    service_id: Literal["upload", "search", "auth"]
    subject: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=4000)


@app.post("/ticket-proposals", status_code=201, responses={201: {"model": ProposalResult}})
def prepare_ticket(draft: Draft, identity=Depends(current_identity), x_dialog: str | None = Header(None)):
    proposal = uuid4()
    body = draft.model_dump()
    with psycopg.connect() as db:
        if x_dialog:
            scope = (identity["tenant_id"], identity["user_id"], x_dialog)
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,1))", (json.dumps(scope),))
            db.execute("UPDATE ticket_proposals SET superseded=true WHERE tenant_id=%s AND user_id=%s AND session_id=%s", scope)
        db.execute("INSERT INTO ticket_proposals(id,tenant_id,user_id,body,session_id) VALUES (%s,%s,%s,%s,%s)",
                   (proposal, identity["tenant_id"], identity["user_id"], Jsonb(body), x_dialog))
    return {"proposal_id": proposal, **body}


@app.post("/ticket-proposals/{proposal_id}/confirm", responses={200: {"model": TicketResult}})
def create_ticket(proposal_id: UUID, identity=Depends(current_identity)):
    tenant, user = identity["tenant_id"], identity["user_id"]
    with psycopg.connect() as db:
        proposal = db.execute("""SELECT body,superseded FROM ticket_proposals
            WHERE id=%s AND tenant_id=%s AND user_id=%s FOR UPDATE""",
            (proposal_id, tenant, user)).fetchone()
        if not proposal:
            raise HTTPException(404, "Proposal not found")
        previous = db.execute("SELECT body FROM tickets WHERE proposal_id=%s", (proposal_id,)).fetchone()
        if previous:
            return previous[0]
        if proposal[1]:
            raise HTTPException(409, "Proposal superseded")
        ticket = {**proposal[0], "ticket_id": "T" + uuid4().hex, "tenant_id": tenant,
                  "user_id": user, "status": "open", "priority": "P2"}
        db.execute("INSERT INTO tickets(id,tenant_id,user_id,proposal_id,body) VALUES (%s,%s,%s,%s,%s)",
                   (ticket["ticket_id"], tenant, user, proposal_id, Jsonb(ticket)))
        return ticket


@app.get("/tickets/{ticket_id}", responses={200: {"model": TicketResult}})
def get_ticket(ticket_id: str, identity=Depends(current_identity)):
    with psycopg.connect() as db:
        row = db.execute("""SELECT body FROM tickets WHERE id=%s AND tenant_id=%s
            AND (user_id=%s OR %s='operator')""",
            (ticket_id, identity["tenant_id"], identity["user_id"], identity["role"])).fetchone()
    if not row:
        raise HTTPException(404, "Ticket not found")
    return row[0]


@app.post("/dialogs/{session_id}/advance")
def advance(session_id: str, identity=Depends(current_identity)):
    """A new turn closes the previous unconfirmed offer in this dialog."""
    scope = (identity["tenant_id"], identity["user_id"], session_id)
    with psycopg.connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,1))", (json.dumps(scope),))
        db.execute("UPDATE ticket_proposals SET superseded=true WHERE tenant_id=%s AND user_id=%s AND session_id=%s AND NOT superseded", scope)
    return {"ok": True}
