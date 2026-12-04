from typing import Literal
from pydantic import Field, StrictInt, model_validator
from .contracts import Model, Timestamp, Money

class WalletState(Model):
    party_id: str
    available_minor: int

class ReserveState(Model):
    reserve_id: str
    kind: Literal['payment', 'deposit', 'advance']
    payment_id: str | None
    owner_party_id: str
    beneficiary_party_id: str
    amount_minor: int

class PaymentState(Model):
    payment_id: str
    status: str
    outstanding_minor: int
    accrued_penalty_minor: int

class StateSnapshot(Model):
    state_id: str
    lifecycle: str
    virtual_time: Timestamp
    wallets: list[WalletState]
    reserves: list[ReserveState]
    payments: list[PaymentState]
    fulfilled: bool
    dispute_deadline_at: Timestamp | None
    dispute_used: bool
    dispute_opened_at: Timestamp | None = None
    resolution: tuple[str, str] | None
    cancel_requested_by: str | None
    external_total_minor: int

class EngineEvent(Model):
    type: Literal['delivery_confirmed', 'service_accepted', 'apartment_handover_confirmed', 'funds_added', 'advance_time', 'advance_reserved', 'advance_withdrawn', 'dispute_opened', 'dispute_resolution_proposed', 'dispute_resolution_approved', 'cancel_requested', 'cancel_approved']
    actor_role: Literal['payer', 'payee']
    virtual_time: Timestamp
    payload: dict = Field(default_factory=dict)

class CounterexampleStep(Model):
    event: EngineEvent
    state: StateSnapshot

class Counterexample(Model):
    initial_state: StateSnapshot
    steps: list[CounterexampleStep]

class VerificationIssue(Model):
    code: str
    path: str
    message: str
    counterexample: Counterexample | None = None

class AnalysisLimits(Model):
    states: StrictInt = Field(default=100_000, ge=1)
    transitions: StrictInt = Field(default=500_000, ge=1)
    elapsed_ms: StrictInt = Field(default=10000, ge=1)

class VerificationResult(Model):
    valid: bool
    contract_id: str
    version: int
    dsl_sha256: str | None
    errors: list[VerificationIssue] = Field(default_factory=list)
    warnings: list[VerificationIssue] = Field(default_factory=list)
    states_explored: int = 0
    transitions_explored: int = 0
    elapsed_ms: int = 0
    limits: AnalysisLimits = Field(default_factory=AnalysisLimits)
    verifier_version: str = '0.2.2'
    model_scope: str = 'bounded-template-v2-advance'

    @model_validator(mode='after')
    def verdict(self):
        if self.valid == bool(self.errors):
            raise ValueError('valid iff errors is empty')
        if self.valid and not self.dsl_sha256:
            raise ValueError('valid requires hash')
        return self
