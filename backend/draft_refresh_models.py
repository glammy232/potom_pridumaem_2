"""Versioned extraction boundary; the adapter cannot mutate a deal or grant permissions."""
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')

class Evidence(StrictModel):
    source: Literal['message', 'listing']
    id: str = Field(min_length=1, max_length=128)
    revision: int | None = Field(default=None, ge=1)
    seq: int | None = Field(default=None, ge=1)
    quote: str = Field(min_length=1, max_length=8000)

class ExtractedField(StrictModel):
    value: Any = None
    status: Literal['agreed', 'proposed', 'listing_only', 'conflict', 'missing']
    evidence: list[Evidence] = Field(default_factory=list, max_length=100)
    alternatives: list[Any] = Field(default_factory=list, max_length=20)

    @model_validator(mode='after')
    def shape(self):
        if self.status == 'missing' and self.value is not None:
            raise ValueError('Missing field must have null value')
        if self.status in ('agreed', 'proposed', 'listing_only') and self.value is None:
            raise ValueError('Known field must have a value')
        return self

class NextQuestion(StrictModel):
    field: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=1000)

class ExtractionResult(StrictModel):
    extraction_method: Literal['model','explicit_facts','model_with_explicit_facts'] = 'model'
    schema_version: Literal['chat-contract-extraction.v1']
    source_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    template: Literal['sale', 'rental', 'service']
    scenario_id: str | None = Field(default=None, max_length=128)
    scenario_version: int | None = Field(default=None, ge=1)
    fields: dict[str, ExtractedField] = Field(max_length=30)
    unsupported_conditions: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    next_question: NextQuestion | None = None

    @model_validator(mode='after')
    def scenario_pair(self):
        if (self.scenario_id is None) != (self.scenario_version is None):
            raise ValueError('Scenario ID and version must be supplied together')
        return self

class PreviewRequest(StrictModel):
    expected_revision: int = Field(ge=1)

class ApplyRequest(PreviewRequest):
    preview_id: str = Field(min_length=1, max_length=128)
    selected_fields: list[str] = Field(max_length=30)

class DismissRequest(StrictModel):
    notification_key: str = Field(pattern=r'^[a-f0-9]{64}$')

class ContextSources(StrictModel):
    conversation_id: str
    source_max_seq: int = Field(ge=0)
    source_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    complete: bool
    listing: dict[str, Any] | None
    messages: list[dict[str, Any]]

class ExtractionInput(StrictModel):
    schema_version: Literal['chat-contract-input.v1'] = 'chat-contract-input.v1'
    request_id: str
    mode: Literal['initial', 'refresh_preview']
    session_id: str
    draft_id: str
    draft_revision: int
    trusted_context: dict[str, Any]
    sources: ContextSources
    current_draft: dict[str, Any]
