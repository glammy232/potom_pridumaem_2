"""Versioned transport contract for the private chat-to-deal extraction call."""

from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, Field, StrictInt, StrictStr, model_validator

from .ai import validate_terms
from .contracts import Model, Money, Role, Template, TERMS

Identifier = Annotated[str, Field(min_length=1, max_length=200)]
Hash = Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]
Revision = Annotated[StrictInt, Field(ge=0)]
Quote = Annotated[str, Field(min_length=1, max_length=500)]
FieldValue = StrictInt | StrictStr | list[StrictStr]
Status = Literal['agreed', 'proposed', 'listing_only', 'conflict', 'missing']


class ExtractionContext(Model):
    owner_id: Identifier
    counterparty_id: Identifier
    creator_role: Role
    template: Template
    timezone: str
    captured_at: AwareDatetime
    allowed_fields: list[str] = Field(min_length=1)

    @model_validator(mode='after')
    def check(self):
        if self.owner_id == self.counterparty_id:
            raise ValueError('participants must be distinct')
        try:
            ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError) as error:
            raise ValueError('unknown IANA timezone') from error
        if len(set(self.allowed_fields)) != len(self.allowed_fields) or set(self.allowed_fields) - set(TERMS[self.template].model_fields):
            raise ValueError('allowed_fields must be unique DSL fields of the selected template')
        return self


class ListingSnapshot(Model):
    id: Identifier
    revision: Revision
    template: Template
    title: str = Field(min_length=1, max_length=2000)
    description: str = Field(default='', max_length=12000)
    amount_minor: Money | None = None
    currency: Literal['RUB'] = 'RUB'
    pricing_mode: Literal['fixed', 'from'] = 'fixed'
    city: str | None = Field(default=None, max_length=200)


class MessageSnapshot(Model):
    id: Identifier
    seq: Annotated[StrictInt, Field(gt=0)]
    sender_id: Identifier
    sent_at: AwareDatetime
    text: str = Field(min_length=1, max_length=8000)


class Sources(Model):
    conversation_id: Identifier
    source_max_seq: Revision
    source_hash: Hash
    complete: bool
    listing: ListingSnapshot | None
    messages: list[MessageSnapshot]

    @model_validator(mode='after')
    def check(self):
        seqs = [message.seq for message in self.messages]
        if seqs != sorted(set(seqs)) or any(seq > self.source_max_seq for seq in seqs):
            raise ValueError('messages must have unique ordered seq up to source_max_seq')
        if len({message.id for message in self.messages}) != len(self.messages):
            raise ValueError('duplicate message IDs')
        return self


class DraftSnapshot(Model):
    terms: dict[str, FieldValue] = Field(default_factory=dict)
    manual_fields: list[str] = Field(default_factory=list)
    field_revisions: dict[str, Revision] = Field(default_factory=dict)

    @model_validator(mode='after')
    def check(self):
        if len(set(self.manual_fields)) != len(self.manual_fields):
            raise ValueError('manual_fields must be unique')
        if (set(self.manual_fields) | self.field_revisions.keys()) - self.terms.keys():
            raise ValueError('provenance can only reference present terms')
        return self


class ExtractionRequest(Model):
    schema_version: Literal['chat-contract-input.v1']
    request_id: Identifier
    mode: Literal['initial', 'refresh_preview']
    session_id: Identifier
    draft_id: Identifier
    draft_revision: Revision
    trusted_context: ExtractionContext
    sources: Sources
    current_draft: DraftSnapshot

    @model_validator(mode='after')
    def check(self):
        ctx = self.trusted_context
        if self.sources.listing and self.sources.listing.template != ctx.template:
            raise ValueError('listing template conflicts with trusted context')
        for message in self.sources.messages:
            if message.sender_id not in (ctx.owner_id, ctx.counterparty_id):
                raise ValueError('only messages by the participants are allowed')
            if message.sent_at > ctx.captured_at:
                raise ValueError('message cannot be after the snapshot capture')
        validate_terms(ctx.template, self.current_draft.terms, partial=True)
        if any(rev > self.draft_revision for rev in self.current_draft.field_revisions.values()):
            raise ValueError('field revision cannot be later than draft revision')
        return self


class MessageEvidence(Model):
    source: Literal['message']
    id: Identifier
    seq: Annotated[StrictInt, Field(gt=0)]
    quote: Quote


class ListingEvidence(Model):
    source: Literal['listing']
    id: Identifier
    revision: Revision
    quote: Quote


Evidence = Annotated[MessageEvidence | ListingEvidence, Field(discriminator='source')]


class Alternative(Model):
    value: FieldValue
    evidence: list[Evidence] = Field(min_length=1)


class ExtractedField(Model):
    value: FieldValue | None
    status: Status
    evidence: list[Evidence]
    alternatives: list[Alternative]

    @model_validator(mode='after')
    def check(self):
        if self.status == 'missing':
            if self.value is not None or self.evidence or self.alternatives:
                raise ValueError('missing requires a null value and empty evidence/alternatives')
        elif self.status == 'conflict':
            if self.value is not None or len(self.alternatives) < 2:
                raise ValueError('conflict requires at least two alternatives and no selected value')
            if any(a.value == b.value for i, a in enumerate(self.alternatives) for b in self.alternatives[i + 1:]):
                raise ValueError('conflict alternatives must be distinct')
        elif self.value is None or not self.evidence or self.alternatives:
            raise ValueError('a candidate requires a value and evidence; alternatives only apply to conflict')
        return self


class UnsupportedCondition(Model):
    description: Annotated[str, Field(min_length=1, max_length=500)]
    evidence: list[Evidence] = Field(min_length=1)


class NextQuestion(Model):
    field: str
    text: Annotated[str, Field(min_length=2, max_length=350, pattern=r'^[^?\r\n]+\?$')]


class ExtractionResult(Model):
    schema_version: Literal['chat-contract-extraction.v1']
    source_hash: Hash
    template: Template
    scenario_id: Identifier | None
    scenario_version: Annotated[StrictInt, Field(ge=1)] | None
    fields: dict[str, ExtractedField]
    unsupported_conditions: list[UnsupportedCondition]
    next_question: NextQuestion | None

    @model_validator(mode='after')
    def check(self):
        if (self.scenario_id is None) != (self.scenario_version is None):
            raise ValueError('scenario_id and scenario_version must be present together')
        if set(self.fields) - set(TERMS[self.template].model_fields):
            raise ValueError('unknown field for extraction template')
        return self
