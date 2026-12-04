import json
from copy import deepcopy
import pytest
from pydantic import ValidationError
from jsonschema import Draft202012Validator, FormatChecker
from shared.models import *
from conftest import ROOT

@pytest.mark.parametrize('template', ['sale', 'service', 'rental'])
def test_full_examples_match_both_schemas(template, make_contract):
    value = json.loads((ROOT / f'shared/examples/v0.2/{template}.json').read_text())
    old = json.loads((ROOT / 'proposals/dsl-mvp-v0.2/dsl.schema.json').read_text())
    Draft202012Validator(old, format_checker=FormatChecker()).validate(value)
    parsed = DSL.validate_python(value)
    assert parsed.model_dump(mode='json') == value
    c = make_contract(template)
    assert c.payments
    assert canonical_hash(c) == canonical_hash(c.model_dump(mode='json'))

@pytest.mark.parametrize('amount', [-1, 0, True, 1.5, '4500000', 1000000001])
def test_money_is_strict(amount):
    with pytest.raises(ValidationError):
        SaleTerms(subject='Laptop', amount_minor=amount, confirmation_deadline_at='2026-12-15T00:00:00Z')

def test_ai_cannot_invent_server_ids_or_rules():
    base = dict(template='sale', terms={'subject': 'Laptop'}, missing_fields=['/terms/amount_minor', '/terms/confirmation_deadline_at'], ready_for_generation=False, assistant_message='Price and deadline?')
    for extra in ({'party_id': 'evil'}, {'rules': {}}, {'contract_id': 'evil'}):
        with pytest.raises(ValidationError): AiInterviewResult(**base, **extra)
    base['terms']['wallet_id'] = 'evil'
    with pytest.raises(ValidationError): AiInterviewResult(**base)

def test_readiness_cannot_hide_unknown_conditions():
    with pytest.raises(ValidationError):
        AiInterviewResult(template='sale', terms={'subject': 'Laptop'}, missing_fields=[], ready_for_generation=True, assistant_message='OK')
    with pytest.raises(ValidationError):
        AiInterviewResult(template='sale', terms={}, missing_fields=[], ready_for_generation=False, assistant_message='OK')

def test_calendar_month_and_hash_binding(make_contract):
    with pytest.raises(ValueError): make_contract('rental', ends_at_exclusive='2027-06-02T00:00:00Z')
    with pytest.raises(ValueError): make_contract('rental', handover_deadline_at='2027-01-02T00:00:00Z')
    c = make_contract()
    other = c.model_copy(deep=True); other.parties[0].login = 'different'
    assert canonical_hash(other) != canonical_hash(c)
    raw = c.model_dump(); raw['payments'][0]['amount_minor'] += 1
    with pytest.raises(ValidationError): ContractSnapshot.model_validate(raw)

def test_generation_gate_rejects_inconsistent_verdict(make_contract):
    with pytest.raises(ValidationError): VerificationResult(valid=True, contract_id='c', version=1, dsl_sha256='x', errors=[VerificationIssue(code='bad', path='/', message='bad')])
    with pytest.raises(ValidationError): GenerationResult(status='verified', explanation='fake')
    with pytest.raises(ValidationError): GenerationResult(status='failed', explanation='fake', contract=make_contract())

def test_filled_terms_can_be_blocked_by_a_real_conflict(make_contract):
    terms=make_contract().dsl.terms.model_dump()
    result=AiInterviewResult(template='sale',terms=terms,missing_fields=[],conflicting_fields=[ConflictingField(path='/terms/amount_minor',message='45 000 или 40 000 ₽?')],ready_for_generation=False,assistant_message='Уточните цену')
    assert result.conflicting_fields and not result.ready_for_generation
    with pytest.raises(ValidationError):
        AiInterviewResult(**{**result.model_dump(),'ready_for_generation':True})
    with pytest.raises(ValidationError):
        AiInterviewResult(**{**result.model_dump(),'conflicting_fields':[{'path':'/terms/unknown','message':'Unknown field'}]})

def test_conflicted_unknown_value_is_a_conflict_not_a_missing_field():
    result=AiInterviewResult(template='sale',terms={'subject':'Ноутбук','confirmation_deadline_at':'2026-12-15T13:00:00Z'},missing_fields=[],conflicting_fields=[ConflictingField(path='/terms/amount_minor',message='Уточните цену')],ready_for_generation=False,assistant_message='Какая цена?')
    assert not result.ready_for_generation
    with pytest.raises(ValidationError):
        AiInterviewResult(**{**result.model_dump(),'missing_fields':['/terms/amount_minor']})


def test_optional_address_preserves_legacy_snapshot_hash(make_contract):
    from shared.models import ContractSnapshot,canonical_hash
    c=make_contract('rental')
    old=c.model_dump(mode='json')
    assert 'property_address' not in old
    assert canonical_hash(ContractSnapshot.model_validate(old))==canonical_hash(old)


@pytest.mark.parametrize('start,end,day,expected',[
 ('2027-01-15T00:00:00Z','2027-04-15T00:00:00Z',15,['2027-01-15T00:00:00Z','2027-02-15T00:00:00Z','2027-03-15T00:00:00Z']),
 ('2027-01-31T00:00:00Z','2027-04-30T00:00:00Z',31,['2027-01-31T00:00:00Z','2027-02-28T00:00:00Z','2027-03-31T00:00:00Z']),
 ('2028-01-31T00:00:00Z','2028-03-31T00:00:00Z',31,['2028-01-31T00:00:00Z','2028-02-29T00:00:00Z']),
 ('2027-12-20T00:00:00Z','2028-02-20T00:00:00Z',10,['2027-12-20T00:00:00Z','2028-01-10T00:00:00Z']),
])
def test_any_start_day_has_exact_month_count_and_short_month_payments(make_contract,start,end,day,expected):
 from datetime import datetime,timedelta
 handover=(datetime.fromisoformat(start)+timedelta(days=1)).isoformat().replace('+00:00','Z')
 c=make_contract('rental',starts_at=start,ends_at_exclusive=end,payment_day=day,handover_deadline_at=handover)
 assert [p.due_at for p in c.payments]==expected
 assert sum(p.amount_minor for p in c.payments)==len(expected)*c.dsl.terms.monthly_amount_minor


def test_any_day_calendar_arithmetic_preserves_timezone_across_dst(make_contract):
 from shared.models import build_snapshot,ExecutionContext
 from shared.models.contracts import add_months,stamp
 from datetime import datetime
 from zoneinfo import ZoneInfo
 c=make_contract('rental')
 start=datetime(2027,3,15,tzinfo=ZoneInfo('Europe/Berlin'))
 terms=c.dsl.terms.model_dump()
 terms.update(starts_at=stamp(start),ends_at_exclusive=stamp(add_months(start,2)),handover_deadline_at=stamp(start.replace(day=16)),payment_day=31)
 result=build_snapshot(template='rental',terms=terms,contract_id='dst',session_id='dst',version=1,parties=c.parties,context=ExecutionContext(initial_time=stamp(start),timezone='Europe/Berlin'))
 assert [p.due_at for p in result.payments]==['2027-03-14T23:00:00Z','2027-04-29T22:00:00Z']
 assert result.dsl.terms.ends_at_exclusive=='2027-05-14T22:00:00Z'
