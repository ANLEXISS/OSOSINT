"""Validate complete portable records before their insertion."""
from typing import Any, Optional
from uuid import UUID
from pydantic import Field, constr
from .schemas import Record, BoardState, CaseContent, EntityContent, RelationContent

DateText = constr(min_length=1, max_length=100)


class ArchivedCase(CaseContent):
    id: UUID
    version: int = Field(ge=1, le=9223372036854775807)
    deleted_at: Optional[DateText] = None
    created_at: DateText
    updated_at: DateText


class Identity(Record):
    id: UUID
    investigation_id: UUID
    deleted_at: Optional[DateText] = None
    created_at: DateText


class VersionedIdentity(Identity):
    version: int = Field(ge=1, le=9223372036854775807)


class ArchivedEntity(EntityContent, VersionedIdentity):
    updated_at: DateText


class ArchivedBoard(VersionedIdentity):
    title: constr(strip_whitespace=True, min_length=1, max_length=240)
    state: BoardState
    updated_at: DateText


class ArchivedRelation(RelationContent, VersionedIdentity):
    updated_at: DateText


class ArchivedDocument(VersionedIdentity):
    entity_id: Optional[UUID] = None
    kind: constr(regex='^(file|link)$')
    filename: constr(min_length=1, max_length=240)
    media_type: constr(max_length=200)
    size: int = Field(ge=0, le=9223372036854775807)
    sha256: Optional[constr(regex='^[a-f0-9]{64}$')] = None
    url: Optional[constr(max_length=4000)] = None
    caption: constr(max_length=5000) = ''
    metadata: dict[str, Any] = Field(default_factory=dict)
    upload_key: Optional[UUID] = None


class ArchivedComment(Identity):
    entity_id: Optional[UUID] = None
    document_id: Optional[UUID] = None
    author: constr(max_length=240)
    kind: constr(regex='^(note|observation|hypothesis|conclusion)$')
    body: constr(min_length=1, max_length=20000)
    mentions: list[UUID] = Field(default_factory=list, max_items=100)


class ArchivedActivity(Record):
    id: int = Field(ge=1)
    investigation_id: UUID
    entity_id: Optional[UUID] = None
    target_id: Optional[UUID] = None
    action: constr(max_length=200)
    author: constr(max_length=240)
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: DateText


class ExternalReference(Record):
    investigation_id: UUID
    source: constr(min_length=1, max_length=100)
    external_id: constr(min_length=1, max_length=500)
    entity_id: UUID


class CaseArchive(Record):
    format: str
    version: int
    exported_at: DateText
    investigation: ArchivedCase
    boards: list[ArchivedBoard]
    entities: list[ArchivedEntity]
    relations: list[ArchivedRelation]
    documents: list[ArchivedDocument]
    comments: list[ArchivedComment]
    activity: list[ArchivedActivity]
    external_refs: list[ExternalReference]
    core: Optional[dict[str, list[dict[str, Any]]]] = None
