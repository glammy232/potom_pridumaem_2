import pytest
from shared.models import EngineEvent
from backend.domain import engine

def command(c, s, kind, role='payer', at=None, **payload):
    result = engine.transition(c, s, EngineEvent(type=kind, actor_role=role, virtual_time=at or engine.time_string(s.now), payload=payload))
    assert engine.invariant_error(c, result.state) is None
    return result.state


@pytest.mark.parametrize('template,confirm', [('sale','delivery_confirmed'), ('service','service_accepted')])
def test_one_off_payout_and_no_double_release(template, confirm, make_contract):
    c = make_contract(template); cost=c.payments[0].amount_minor
    s = engine.initial_state(c, cost+100).state
    assert s.payer == 100 and sum(s.reserves.values()) == cost
    with pytest.raises(engine.DomainError): command(c, s, confirm, role='payee')
    s = command(c, s, confirm)
    assert s.payee == cost and not s.reserves and s.lifecycle == 'completed'
    with pytest.raises(engine.DomainError): command(c, s, confirm)


@pytest.mark.parametrize('offset', [0, 1])
def test_deadline_exclusive_and_timeout_wins(offset, make_contract):
    c=make_contract(); s=engine.initial_state(c, c.payments[0].amount_minor).state
    at=engine.time_string(engine.deadline(c)+offset)
    s=command(c, s, 'delivery_confirmed', at=at)
    assert s.lifecycle == 'cancelled' and s.payee == 0 and not s.reserves


def test_dispute_other_party_and_timeout(make_contract):
    c=make_contract(); s=engine.initial_state(c, c.payments[0].amount_minor).state
    s=command(c,s,'dispute_opened','payee')
    s=command(c,s,'dispute_resolution_proposed','payee',recipient_role='payee')
    with pytest.raises(engine.DomainError): command(c,s,'dispute_resolution_approved','payee')
    settled=command(c,s,'dispute_resolution_approved','payer')
    assert settled.lifecycle=='completed' and settled.payee==c.payments[0].amount_minor
    timed=command(c,s,'advance_time',at=engine.time_string(s.dispute_deadline))
    assert timed.lifecycle=='cancelled' and not timed.reserves and timed.payee==0


