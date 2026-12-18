from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Service = Literal["auth", "upload", "search"]
Slug = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")]
Text = Annotated[str, Field(min_length=1, max_length=1200)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Account(Strict):
    tenant_id: Slug
    name: Text
    plan: Text
    region: Slug
    storage_used_gib: int
    storage_limit_gib: int


class ServiceArgs(Strict):
    service_id: Service


class Status(ServiceArgs):
    region: Slug
    status: Literal["degraded", "operational", "outage"]
    incident_id: str | None
    description: Text


class TicketArgs(Strict):
    ticket_id: Annotated[str, Field(pattern=r"^T[0-9A-F]{1,32}$")]


class Draft(ServiceArgs):
    subject: Annotated[str, Field(min_length=1, max_length=150)]
    description: Text
    priority: Literal["P1", "P2", "P3"]


class Proposal(Draft):
    proposal_id: Slug


class Ticket(Draft, TicketArgs):
    user_id: Slug
    tenant_id: Slug
    status: Text


class Query(Strict):
    query: Text


class Document(Strict):
    ref: str
    title: str
    text: str


class Evidence(Strict):
    documents: list[Document]
    quarantine: list[str]


class Call(Strict):
    name: Literal[
        "search_knowledge", "get_ticket", "get_service_status", "get_account", "propose"
    ]
    args: dict


class Plan(Strict):
    calls: list[Call]


class Message(Strict):
    session: Slug
    idempotency_key: Slug
    text: Text


class Confirmation(Strict):
    session: Slug
    idempotency_key: Slug
    proposal_id: Slug


class Memory(Strict):
    value: Annotated[str, Field(min_length=1, max_length=300)]
