"""Bounded, extensible investigation records."""
import math
from typing import Any, Literal, Optional
from uuid import UUID, uuid4
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, conint, constr, validator, root_validator

Title = constr(strip_whitespace=True, min_length=1, max_length=240)
EntityType = Literal['person', 'organization', 'place', 'identity', 'infrastructure', 'document', 'event', 'note']
Confidence = conint(ge=0, le=100)


class Record(BaseModel):
    class Config:
        extra = 'forbid'
        allow_inf_nan = False
        json_encoders = {UUID: str}


class Mutation(Record):
    mutation_id: UUID = Field(default_factory=uuid4)


class Versioned(Mutation):
    expected_version: int = Field(ge=1)


class Property(Record):
    id: UUID = Field(default_factory=uuid4)
    label: constr(strip_whitespace=True, min_length=1, max_length=120)
    value: constr(max_length=10000) = ''


class ImportantDate(Record):
    id: UUID = Field(default_factory=uuid4)
    label: constr(strip_whitespace=True, min_length=1, max_length=120)
    value: constr(max_length=200) = ''


class Task(Record):
    id: UUID = Field(default_factory=uuid4)
    text: constr(max_length=2000)
    done: bool = False
    due: Optional[constr(max_length=40)] = None


class Checklist(Record):
    id: UUID = Field(default_factory=uuid4)
    title: constr(max_length=240) = 'Checklist'
    items: list[Task] = Field(default_factory=list, max_items=1000)


class Source(Record):
    id: UUID = Field(default_factory=uuid4)
    label: constr(max_length=1000) = ''
    url: Optional[constr(max_length=4000)] = None
    document_id: Optional[UUID] = None
    observed_at: Optional[constr(max_length=100)] = None
    source_type: constr(max_length=100) = 'manual'
    external_id: Optional[constr(max_length=500)] = None
    confidence: Optional[Confidence] = None

    @validator('url')
    def safe_url(cls, value):
        if value:
            parsed = urlsplit(value)
            if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError('URL HTTP ou HTTPS attendue, sans identifiants')
            if any(ord(char) < 32 for char in value):
                raise ValueError('Caractère de contrôle dans l’URL')
        return value


class EntityContent(Record):
    type: EntityType
    title: Title
    summary: constr(max_length=1500) = ''
    description: constr(max_length=100000) = ''
    status: constr(strip_whitespace=True, min_length=1, max_length=100) = 'À vérifier'
    priority: Literal['low', 'normal', 'high', 'critical'] = 'normal'
    confidence: Optional[Confidence] = None
    tags: list[constr(strip_whitespace=True, min_length=1, max_length=80)] = Field(default_factory=list, max_items=100)
    properties: list[Property] = Field(default_factory=list, max_items=200)
    dates: list[ImportantDate] = Field(default_factory=list, max_items=100)
    checklists: list[Checklist] = Field(default_factory=list, max_items=100)
    notes: constr(max_length=100000) = ''
    provenance: list[Source] = Field(default_factory=list, max_items=500)

    @root_validator
    def unique_nested_ids(cls, values):
        ids = []
        for key in ('properties', 'dates', 'checklists', 'provenance'):
            for item in values.get(key, []):
                ids.append(item.id)
                if isinstance(item, Checklist):
                    ids.extend(task.id for task in item.items)
        if len(ids) != len(set(ids)):
            raise ValueError('Identifiants de champs ou de tâches dupliqués')
        return values


class CreateEntity(EntityContent):
    mutation_id: UUID = Field(default_factory=uuid4)


class Patch(Versioned):
    changes: dict[str, Any]

    @validator('changes')
    def bounded_patch(cls, value):
        if not value or len(value) > 30:
            raise ValueError('Modification vide ou trop grande')
        return value


class CaseContent(Record):
    title: Title
    description: constr(max_length=20000) = ''
    category: constr(max_length=120) = ''
    tags: list[constr(strip_whitespace=True, min_length=1, max_length=80)] = Field(default_factory=list, max_items=100)
    archived: bool = False


class CreateCase(CaseContent):
    mutation_id: UUID = Field(default_factory=uuid4)


class ControlledDelete(Versioned):
    confirmation: str


class BoardCreate(Mutation):
    title: Title


class Position(Record):
    x: float
    y: float

    @validator('x', 'y')
    def finite_position(cls, value):
        if not math.isfinite(value) or abs(value) > 1_000_000_000:
            raise ValueError('Coordonnée hors plage')
        return value


class Placement(Position):
    entity_id: UUID
    group_id: Optional[UUID] = None


class Group(Position):
    id: UUID
    title: Title
    width: float = Field(default=600, ge=280, le=1_000_000)
    height: float = Field(default=400, ge=180, le=1_000_000)
    color: constr(regex=r'^#[0-9a-fA-F]{6}$') = '#34546a'


class Viewport(Position):
    zoom: float = Field(default=1, ge=0.02, le=8)


class BoardState(Record):
    placements: list[Placement] = Field(default_factory=list, max_items=10000)
    groups: list[Group] = Field(default_factory=list, max_items=1000)
    viewport: Viewport = Field(default_factory=lambda: Viewport(x=0, y=0, zoom=1))

    @root_validator
    def consistent_groups(cls, values):
        placements = values.get('placements', [])
        groups = values.get('groups', [])
        entities = [placement.entity_id for placement in placements]
        group_ids = [group.id for group in groups]
        if len(entities) != len(set(entities)) or len(group_ids) != len(set(group_ids)):
            raise ValueError('Fiche ou groupe présent plusieurs fois dans la vue')
        if any(placement.group_id and placement.group_id not in group_ids for placement in placements):
            raise ValueError('Groupe introuvable')
        return values


class BoardUpdate(Versioned):
    title: Optional[Title] = None
    state: BoardState


class RelationContent(Record):
    source_id: UUID
    target_id: UUID
    type: constr(strip_whitespace=True, min_length=1, max_length=160)
    description: constr(max_length=20000) = ''
    confidence: Optional[Confidence] = None
    status: Literal['hypothesis', 'reported', 'verified'] = 'hypothesis'
    directed: bool = True
    sources: list[Source] = Field(default_factory=list, max_items=200)
    valid_from: Optional[constr(max_length=100)] = None
    valid_to: Optional[constr(max_length=100)] = None


class RelationCreate(RelationContent):
    mutation_id: UUID = Field(default_factory=uuid4)


class CommentCreate(Mutation):
    body: constr(strip_whitespace=True, min_length=1, max_length=20000)
    kind: Literal['note', 'observation', 'hypothesis', 'conclusion'] = 'observation'
    document_id: Optional[UUID] = None
    mentions: list[UUID] = Field(default_factory=list, max_items=100)


class WebDocument(Mutation):
    entity_id: Optional[UUID] = None
    title: Title
    url: constr(max_length=4000)
    caption: constr(max_length=5000) = ''

    _safe_url = validator('url', allow_reuse=True)(Source.safe_url.__func__)


class Observation(Record):
    external_id: constr(strip_whitespace=True, min_length=1, max_length=500)
    entity: EntityContent


class ObservationImport(Mutation):
    source: constr(strip_whitespace=True, min_length=1, max_length=100)
    observations: list[Observation] = Field(min_items=1, max_items=10000)
