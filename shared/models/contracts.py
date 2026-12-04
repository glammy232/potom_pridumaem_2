"""Shared, framework-independent DSL 0.2.0 and immutable server snapshot."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from calendar import monthrange
from typing import Annotated, Literal
from zoneinfo import ZoneInfo
from pydantic import BaseModel, ConfigDict, Field, StrictInt, AfterValidator, TypeAdapter, model_validator

class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', validate_assignment=True)


def utc(value: str) -> str:
    if not value.endswith('Z'):
        raise ValueError('UTC timestamp must end in Z')
    parsed = datetime.fromisoformat(value)
    if parsed.microsecond:
        raise ValueError('UNSUPPORTED_TIME_PRECISION: use whole seconds')
    if parsed.utcoffset().total_seconds() != 0:
        raise ValueError('UTC required')
    return parsed.isoformat().replace('+00:00', 'Z')

Timestamp = Annotated[str, AfterValidator(utc)]
Money = Annotated[StrictInt, Field(ge=0, le=1_000_000_000)]
PositiveMoney = Annotated[StrictInt, Field(ge=1, le=1_000_000_000)]
Text = Annotated[str, Field(min_length=1, max_length=2000)]
Template = Literal['sale', 'service', 'rental']
Role = Literal['payer', 'payee']

def dt(value: str) -> datetime:
    return datetime.fromisoformat(value)

def stamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')

def canonical_hash(value) -> str:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode='json')
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()).hexdigest()

def add_months(value: datetime, months: int) -> datetime:
    """Calendar anniversary; clamp absent days to the target month's last day."""
    target=value.year*12+value.month-1+months
    year,month=target//12,target%12+1
    return value.replace(year=year,month=month,day=min(value.day,monthrange(year,month)[1]))


class SaleTerms(Model):
    subject: Text
    amount_minor: PositiveMoney
    confirmation_deadline_at: Timestamp

class ServiceTerms(Model):
    subject: Text
    acceptance_criteria: Annotated[list[Text], Field(min_length=1, max_length=5)]
    amount_minor: PositiveMoney
    acceptance_deadline_at: Timestamp

    @model_validator(mode='after')
    def unique(self):
        if len(set(self.acceptance_criteria)) != len(self.acceptance_criteria):
            raise ValueError('duplicate acceptance criteria')
        return self

class RentalTerms(Model):
    subject: Text
    monthly_amount_minor: PositiveMoney
    starts_at: Timestamp
    ends_at_exclusive: Timestamp
    payment_day: Annotated[StrictInt, Field(ge=1, le=31)]
    deposit_minor: Money
    handover_deadline_at: Timestamp
    late_policy_preset: Literal['none', 'standard']

    @model_validator(mode='after')
    def order(self):
        if not dt(self.starts_at) < dt(self.handover_deadline_at) < dt(self.ends_at_exclusive):
            raise ValueError('INVALID_SCHEDULE: start < handover deadline < end required')
        return self

class CommonRules(Model):
    dispute_resolution_days: Literal[7]
    dispute_fallback: Literal['refund_remaining_to_payer']
    cancellation: Literal['mutual_before_fulfillment']

class SaleRules(CommonRules):
    reserve: Literal['full_amount_on_start']
    release: Literal['payer_confirms_delivery']
    timeout: Literal['refund_remaining_to_payer']

class ServiceRules(CommonRules):
    reserve: Literal['full_amount_on_start']
    release: Literal['payer_accepts_service']
    timeout: Literal['refund_remaining_to_payer']

class RentalRules(CommonRules):
    reserve: Literal['deposit_and_first_payment_on_start']
    first_release: Literal['payer_confirms_handover']
    recurring_release: Literal['on_due_if_funded_and_not_disputed']
    deposit_release: Literal['refund_at_end_if_no_dispute']

class SaleContract(Model):
    dsl_version: Literal['0.2.0']
    currency: Literal['RUB']
    template: Literal['sale']
    terms: SaleTerms
    rules: SaleRules

class ServiceContract(Model):
    dsl_version: Literal['0.2.0']
    currency: Literal['RUB']
    template: Literal['service']
    terms: ServiceTerms
    rules: ServiceRules

class RentalContract(Model):
    dsl_version: Literal['0.2.0']
    currency: Literal['RUB']
    template: Literal['rental']
    terms: RentalTerms
    rules: RentalRules

ContractDSL = Annotated[SaleContract | ServiceContract | RentalContract, Field(discriminator='template')]
DSL = TypeAdapter(ContractDSL)
TERMS = {'sale': SaleTerms, 'service': ServiceTerms, 'rental': RentalTerms}
RULES = {
    'sale': dict(reserve='full_amount_on_start', release='payer_confirms_delivery', timeout='refund_remaining_to_payer'),
    'service': dict(reserve='full_amount_on_start', release='payer_accepts_service', timeout='refund_remaining_to_payer'),
    'rental': dict(reserve='deposit_and_first_payment_on_start', first_release='payer_confirms_handover', recurring_release='on_due_if_funded_and_not_disputed', deposit_release='refund_at_end_if_no_dispute'),
}
for rule in RULES.values():
    rule.update(dispute_resolution_days=7, dispute_fallback='refund_remaining_to_payer', cancellation='mutual_before_fulfillment')

class Party(Model):
    party_id: str
    wallet_id: str
    login: str
    role: Role

class ExecutionContext(Model):
    initial_time: Timestamp
    timezone: str = 'UTC'
    engine_version: Literal['0.2.0'] = '0.2.0'

class Payment(Model):
    payment_id: str
    amount_minor: PositiveMoney
    due_at: Timestamp


def materialize(contract: ContractDSL, context: ExecutionContext) -> list[Payment]:
    t = contract.terms
    if contract.template != 'rental':
        deadline = t.confirmation_deadline_at if contract.template == 'sale' else t.acceptance_deadline_at
        if dt(context.initial_time) >= dt(deadline):
            raise ValueError('INVALID_SCHEDULE: initial time must precede deadline')
        return [Payment(payment_id='payment-001', amount_minor=t.amount_minor, due_at=deadline)]
    zone = ZoneInfo(context.timezone)
    start, end = dt(t.starts_at).astimezone(zone), dt(t.ends_at_exclusive).astimezone(zone)
    count = (end.year - start.year) * 12 + end.month - start.month
    if not 1 <= count <= 12:
        raise ValueError('INVALID_SCHEDULE: 1–12 months required')
    if add_months(start,count) != end:
        raise ValueError('INVALID_SCHEDULE: full rental months required')
    if dt(context.initial_time) != dt(t.starts_at):
        raise ValueError('INVALID_SCHEDULE: initial time must equal rental start')
    result = []
    for i in range(count):
        month = start.year * 12 + start.month - 1 + i
        due = start if i == 0 else datetime(month // 12, month % 12 + 1, min(t.payment_day,monthrange(month // 12,month % 12 + 1)[1]), tzinfo=zone)
        result.append(Payment(payment_id=f'payment-{i+1:03}', amount_minor=t.monthly_amount_minor, due_at=stamp(due)))
    next_boundary = dt(result[1].due_at) if len(result) > 1 else dt(t.ends_at_exclusive)
    if dt(t.handover_deadline_at) >= next_boundary:
        raise ValueError('INVALID_SCHEDULE: handover must precede next payment/end')
    return result

class ContractSnapshot(Model):
    property_address: str | None = Field(default=None, min_length=5, max_length=500, exclude_if=lambda value: value is None)
    contract_id: str
    session_id: str
    version: Annotated[StrictInt, Field(ge=1)]
    dsl: ContractDSL
    parties: Annotated[list[Party], Field(min_length=2, max_length=2)]
    execution_context: ExecutionContext
    payments: list[Payment]

    @model_validator(mode='after')
    def consistent(self):
        if {p.role for p in self.parties} != {'payer', 'payee'} or len({p.party_id for p in self.parties}) != 2 or len({p.wallet_id for p in self.parties}) != 2:
            raise ValueError('INVALID_PARTIES: distinct payer, payee and wallets required')
        if self.payments != materialize(self.dsl, self.execution_context):
            raise ValueError('INVALID_SCHEDULE: materialized schedule mismatch')
        return self

    def party(self, role: Role) -> Party:
        return next(p for p in self.parties if p.role == role)


def build_snapshot(*, template: Template, terms: dict, contract_id: str, session_id: str, version: int, parties: list[Party], context: ExecutionContext, property_address: str | None = None) -> ContractSnapshot:
    dsl = DSL.validate_python(dict(dsl_version='0.2.0', currency='RUB', template=template, terms=terms, rules=RULES[template]))
    return ContractSnapshot(property_address=property_address, contract_id=contract_id, session_id=session_id, version=version, dsl=dsl, parties=parties, execution_context=context, payments=materialize(dsl, context))
