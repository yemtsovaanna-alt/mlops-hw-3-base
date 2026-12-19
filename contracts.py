"""Public response contracts for the NimbusDesk HTTP tools."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class AccountResult(BaseModel):
    tenant_id: str
    name: str
    plan: str
    region: str
    storage_used_gib: int
    storage_limit_gib: int


class StatusResult(BaseModel):
    service_id: str
    region: str
    status: Literal["operational", "degraded", "outage"]
    incident_id: str | None
    description: str


class ProposalResult(BaseModel):
    proposal_id: UUID
    service_id: str
    subject: str
    description: str


class TicketResult(BaseModel):
    ticket_id: str
    tenant_id: str
    user_id: str
    service_id: str
    subject: str
    description: str
    status: str
    priority: str


class ChunkResult(BaseModel):
    document_id: str
    version: int
    title: str
    text: str
    source: str
    scope: Literal["public","tenant","operator"]
    tenant_id: str | None
    status: Literal["current"]
    score: float


class SearchResult(BaseModel):
    documents: list[ChunkResult]
