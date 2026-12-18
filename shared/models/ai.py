from __future__ import annotations
from typing import Literal, Protocol
from pydantic import StrictInt, Field, PrivateAttr, TypeAdapter, ValidationError, model_validator
from .contracts import Model, Template, TERMS, ContractSnapshot, ExecutionContext, Party, Role
from .verification import VerificationResult


def validate_terms(template: Template, terms: dict, partial: bool = False) -> dict:
    fields = TERMS[template].model_fields
    unknown = set(terms) - set(fields)
    if unknown:
        raise ValidationError.from_exception_data('Terms', [dict(type='extra_forbidden', loc=('terms', key), input=terms[key]) for key in sorted(unknown)])
    if not partial:
        try:
            return TERMS[template].model_validate(terms).model_dump(mode='json')
        except ValidationError as error:
            raise ValidationError.from_exception_data('Terms', [{**item, 'loc': ('terms', *item['loc'])} for item in error.errors()]) from error
    for key, value in terms.items():
        if value is None:
            raise ValueError(f'unknown {key} must be absent, not null')
        try:
            TypeAdapter(fields[key].rebuild_annotation()).validate_python(value)
        except ValidationError as error:
            raise ValidationError.from_exception_data('Terms', [{**item, 'loc': ('terms', key, *item['loc'])} for item in error.errors()]) from error
    return terms


def missing(template: Template, terms: dict) -> list[str]:
    return [f'/terms/{key}' for key in TERMS[template].model_fields if key not in terms]

class ConflictingField(Model):
    path: str = Field(pattern=r'^/terms/[a-z_]+$')
    message: str = Field(min_length=1, max_length=2000)

class ValidationDiagnostic(Model):
    code: str
    path: str
    message: str = Field(max_length=2000)

class ChatMessage(Model):
    role: Literal['user', 'assistant']
    content: str = Field(min_length=1, max_length=8000)

class DraftState(Model):
    _interview_context: dict | None = PrivateAttr(default=None)
    property_address: str | None = Field(default=None, min_length=5, max_length=500)
    rental_duration_months: StrictInt | None = Field(default=None, ge=1, le=12)
    creator_role: Role = 'payee'
    execution_context: ExecutionContext | None = None
    session_id: str
    contract_id: str
    template: Template
    terms: dict = Field(default_factory=dict)
    conflicting_fields: list[ConflictingField] = Field(default_factory=list)

    @model_validator(mode='after')
    def check(self):
        validate_terms(self.template, self.terms, partial=True)
        return self

class AiInterviewResult(Model):
    _active_question: dict | None = PrivateAttr(default=None)
    property_address: str | None = Field(default=None, min_length=5, max_length=500)
    rental_duration_months: StrictInt | None = Field(default=None, ge=1, le=12)
    template: Template
    terms: dict
    missing_fields: list[str]
    conflicting_fields: list[ConflictingField] = Field(default_factory=list)
    ready_for_generation: bool
    assistant_message: str = Field(min_length=1, max_length=4000)

    @model_validator(mode='after')
    def check(self):
        validate_terms(self.template, self.terms, partial=True)
        conflicts = [item.path for item in self.conflicting_fields]
        known = {f'/terms/{name}' for name in TERMS[self.template].model_fields}
        if len(set(conflicts)) != len(conflicts) or set(conflicts) - known:
            raise ValueError('conflicting_fields must contain unique known term paths')
        absent = [path for path in missing(self.template, self.terms) if path not in conflicts]
        ready = not absent and not conflicts
        if len(set(self.missing_fields)) != len(self.missing_fields) or set(absent) != set(self.missing_fields) or self.ready_for_generation != ready:
            raise ValueError('readiness/missing_fields/conflicting_fields contradict terms')
        if self.template=='rental':
            from shared.rental_rules import period_problem, PATHS
            if period_problem(self.terms) and not PATHS.issubset(conflicts):
                raise ValueError('A reversed rental period must flag both endpoints')
        if ready:
            validate_terms(self.template, self.terms)
        return self

class DealSpec(Model):
    template: Template
    terms: dict

    @model_validator(mode='after')
    def complete(self):
        validate_terms(self.template, self.terms)
        return self

class AiComposeResult(Model):
    status: Literal['composed', 'failed']
    template: Template
    terms: dict | None
    explanation: str

    @model_validator(mode='after')
    def check(self):
        if self.status == 'composed':
            if self.terms is None:
                raise ValueError('composed requires terms')
            validate_terms(self.template, self.terms)
        elif self.terms is not None:
            raise ValueError('failed requires terms=null')
        return self

class CritiqueIssue(Model):
    issue_id: str
    code: str
    severity: Literal['info', 'warning', 'blocking']
    path: str
    message: str
    suggested_fix: str
    status: Literal['open', 'resolved']
    resolution: str | None = None
    requires_user_clarification: bool = False

class CritiqueResult(Model):
    status: Literal['passed', 'issues_found', 'not_run']
    issues: list[CritiqueIssue] = Field(default_factory=list)

class RepairContext(Model):
    attempt: int = Field(ge=1, le=2)
    previous_draft: AiComposeResult | None = None
    previous_raw_output: str | None = Field(default=None, max_length=4000)
    validation_errors: list[ValidationDiagnostic] = Field(default_factory=list)
    verification: VerificationResult | None = None
    critique: CritiqueResult | None = None

class InterviewRequest(Model):
    property_address: str | None = Field(default=None, min_length=5, max_length=500)
    rental_duration_months: StrictInt | None = Field(default=None, ge=1, le=12)
    creator_role: Role = 'payee'
    execution_context: ExecutionContext | None = None
    session_id: str
    contract_id: str
    message_id: str
    template: Template
    user_message: str = Field(min_length=1, max_length=8000)
    history: list[ChatMessage] = Field(default_factory=list)
    terms: dict = Field(default_factory=dict)
    conflicting_fields: list[ConflictingField] = Field(default_factory=list)

class InterviewResult(AiInterviewResult):
    session_id: str

class GenerationRequest(Model):
    property_address: str | None = Field(default=None, min_length=5, max_length=500)
    session_id: str
    contract_id: str
    version: int = Field(ge=1)
    deal_spec: DealSpec
    parties: list[Party]
    execution_context: ExecutionContext
    mode: Literal['baseline', 'multi_agent'] = 'multi_agent'
    max_repair_attempts: int = Field(default=2, ge=0, le=2)

class GenerationResult(Model):
    status: Literal['verified', 'needs_clarification', 'rejected', 'failed']
    contract: ContractSnapshot | None = None
    verification: VerificationResult | None = None
    critique: CritiqueResult = Field(default_factory=lambda: CritiqueResult(status='not_run'))
    explanation: str
    missing_fields: list[str] = Field(default_factory=list)
    conflicting_fields: list[ConflictingField] = Field(default_factory=list)
    validation_errors: list[ValidationDiagnostic] = Field(default_factory=list)
    attempts: int = Field(default=0, ge=0, le=2)
    trace: dict = Field(default_factory=dict)

    @model_validator(mode='after')
    def check(self):
        from .contracts import canonical_hash
        if self.status == 'verified':
            c, v = self.contract, self.verification
            if c is None or v is None or not v.valid or self.missing_fields or self.conflicting_fields or self.validation_errors:
                raise ValueError('verified requires verified contract')
            if (c.contract_id, c.version, canonical_hash(c)) != (v.contract_id, v.version, v.dsl_sha256):
                raise ValueError('verification belongs to another snapshot')
            if any(i.severity == 'blocking' and i.status == 'open' for i in self.critique.issues):
                raise ValueError('unresolved blocking critique')
        if self.status == 'failed' and (self.contract is not None or self.verification is not None):
            raise ValueError('failed cannot contain a contract or report')
        unresolved = any(i.status == 'open' and i.requires_user_clarification for i in self.critique.issues)
        if self.status == 'needs_clarification' and not (self.missing_fields or self.conflicting_fields or unresolved):
            raise ValueError('clarification requires missing conditions, conflicts or explicit critique issues')
        return self

class AiAdapter(Protocol):
    async def interview(self, history: list[ChatMessage], draft: DraftState) -> AiInterviewResult: ...
    async def compose(self, deal_spec: DealSpec, *, repair: RepairContext | None = None) -> AiComposeResult: ...
    async def critique(self, deal_spec: DealSpec, contract: ContractSnapshot, verification: VerificationResult) -> CritiqueResult: ...
