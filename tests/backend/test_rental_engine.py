import pytest
from shared.models import EngineEvent
from backend.domain import engine

def command(c, s, kind, role='payer', at=None, **payload):
    result = engine.transition(c, s, EngineEvent(type=kind, actor_role=role, virtual_time=at or engine.time_string(s.now), payload=payload))
    assert engine.invariant_error(c, result.state) is None
    return result.state


def test_insufficient_start_never_partially_freezes(make_contract):
    c=make_contract('rental')
    with pytest.raises(engine.DomainError, match='full start reserve'):
        engine.initial_state(c, 4_999_999)


def test_mutual_cancellation_only_before_fulfillment(make_contract):
    c=make_contract('rental'); s=engine.initial_state(c, 10_000_000).state
    s=command(c,s,'cancel_requested')
    assert s.reserves
    with pytest.raises(engine.DomainError): command(c,s,'cancel_approved')
    cancelled=command(c,s,'cancel_approved','payee')
    assert cancelled.payer==10_000_000 and not cancelled.reserves
    fulfilled=command(c,s,'apartment_handover_confirmed')
    with pytest.raises(engine.DomainError): command(c,fulfilled,'cancel_approved','payee')


def test_rental_late_fee_50_rubles_and_deposit_not_spent(make_contract):
    c=make_contract('rental'); s=engine.initial_state(c, 10_000_000).state
    s=command(c,s,'apartment_handover_confirmed')
    s=command(c,s,'advance_time',at='2027-03-06T00:00:00Z')
    assert s.payments[3]=='overdue' and s.payer==0 and s.reserves=={'deposit':2_500_000}
    assert engine.penalty(c,s,3)==5000
    short=command(c,s,'funds_added',amount_minor=2_504_999)
    assert short.payments[3]=='overdue' and short.payee==7_500_000
    s=command(c,s,'funds_added',amount_minor=2_505_000)
    assert s.payments[3]=='paid' and s.payee==10_005_000 and s.payer==0


def test_default_at_fourteen_days_precedes_same_time_topup(make_contract):
    c=make_contract('rental'); s=engine.initial_state(c, 5_000_000).state
    s=command(c,s,'apartment_handover_confirmed')
    s=command(c,s,'funds_added',at='2027-01-15T00:00:00Z',amount_minor=10_000_000)
    assert s.lifecycle=='defaulted' and s.payer==2_500_000 and s.payee==2_500_000 and s.external_total==5_000_000


def test_advance_crosses_entire_schedule_and_returns_deposit(make_contract):
    c=make_contract('rental'); s=engine.initial_state(c, 20_000_000).state
    s=command(c,s,'apartment_handover_confirmed')
    s=command(c,s,'advance_time',at='2027-06-01T00:00:00Z')
    assert s.lifecycle=='completed' and s.payee==15_000_000 and s.payer==5_000_000 and not s.reserves


def test_early_rental_activation_reserves_now_but_pays_only_after_start(make_contract):
    c=make_contract('rental')
    early=engine.time_string(engine.seconds(c.execution_context.initial_time)-20*engine.DAY)
    activated=engine.initial_state(c,20_000_000,activation_time=early)
    s=activated.state
    assert engine.time_string(s.now)==early
    assert all(op.virtual_time==early for op in activated.operations)
    assert engine.invariant_error(c,s) is None
    assert s.payee==0 and s.reserves
    with pytest.raises(engine.DomainError,match='before the agreed start'):
        command(c,s,'apartment_handover_confirmed')
    at_start=command(c,s,'advance_time',at=c.execution_context.initial_time)
    assert at_start.payee==0 and at_start.reserves==s.reserves
    paid=command(c,at_start,'apartment_handover_confirmed')
    assert paid.payee==c.payments[0].amount_minor
    timed=command(c,s,'advance_time',at=engine.time_string(engine.deadline(c)))
    assert timed.lifecycle=='cancelled' and timed.payer==20_000_000 and not timed.reserves


def test_rental_advance_pays_schedule_without_reusing_wallet(make_contract):
    c=make_contract('rental')
    s=engine.initial_state(c,17_500_000).state
    s=command(c,s,'advance_reserved',amount_minor=12_500_000)
    assert s.payer==0 and s.reserves['advance']==12_500_000
    s=command(c,s,'apartment_handover_confirmed')
    result=engine.transition(c,s,EngineEvent(type='advance_time',actor_role='payer',virtual_time='2027-01-01T00:00:00Z'))
    assert engine.invariant_error(c,result.state) is None
    assert result.state.reserves=={'deposit':2_500_000,'advance':10_000_000}
    assert sum(o.amount_minor for o in result.operations if o.type=='allocate')==2_500_000
    assert not any(o.type=='freeze' for o in result.operations)
    s=command(c,result.state,'advance_time',at='2027-06-01T00:00:00Z')
    assert s.lifecycle=='completed' and not s.reserves
    assert s.payer==2_500_000 and s.payee==15_000_000


def test_partial_advance_combines_with_wallet_and_is_withdrawable(make_contract):
    c=make_contract('rental'); s=engine.initial_state(c,10_000_000).state
    s=command(c,s,'advance_reserved',amount_minor=3_000_000)
    s=command(c,s,'advance_withdrawn',amount_minor=1_000_000)
    assert s.payer==3_000_000 and s.reserves['advance']==2_000_000
    s=command(c,s,'apartment_handover_confirmed')
    s=command(c,s,'advance_time',at='2027-01-01T00:00:00Z')
    assert s.payer==2_500_000 and s.payee==5_000_000
    assert s.reserves=={'deposit':2_500_000}


@pytest.mark.parametrize('kind', ['advance_reserved','advance_withdrawn'])
def test_advance_rejects_invalid_amounts_roles_and_templates(kind,make_contract):
    c=make_contract('rental'); s=engine.initial_state(c,20_000_000).state
    for amount in [True,0,-1,1.5,'100',1_000_000_001]:
        with pytest.raises(engine.DomainError): command(c,s,kind,amount_minor=amount)
    with pytest.raises(engine.DomainError): command(c,s,kind,role='payee',amount_minor=100)
    for template in ['sale','service']:
        c=make_contract(template); s=engine.initial_state(c,20_000_000).state
        with pytest.raises(engine.DomainError): command(c,s,kind,amount_minor=100)


def test_advance_cannot_take_deposit_overfund_or_withdraw_payment(make_contract):
    c=make_contract('rental'); s=engine.initial_state(c,20_000_000).state
    with pytest.raises(engine.DomainError): command(c,s,'advance_reserved',amount_minor=12_500_001)
    with pytest.raises(engine.DomainError): command(c,s,'advance_withdrawn',amount_minor=1)
    s=command(c,s,'advance_reserved',amount_minor=1_000_000)
    with pytest.raises(engine.DomainError): command(c,s,'advance_withdrawn',amount_minor=1_000_001)
    s=command(c,s,'advance_withdrawn',amount_minor=1_000_000)
    assert s.reserves=={'deposit':2_500_000,c.payments[0].payment_id:2_500_000}


@pytest.mark.parametrize('exit_kind',['timeout','dispute','cancel'])
def test_unused_advance_returns_on_every_early_exit(exit_kind,make_contract):
    c=make_contract('rental'); s=engine.initial_state(c,10_000_000).state
    s=command(c,s,'advance_reserved',amount_minor=5_000_000)
    if exit_kind=='dispute':
        s=command(c,s,'dispute_opened','payee')
        assert s.payer==5_000_000 and 'advance' not in s.reserves
        s=command(c,s,'dispute_resolution_proposed','payee',recipient_role='payee')
        s=command(c,s,'dispute_resolution_approved')
        assert s.payee==5_000_000 and s.payer==5_000_000
    elif exit_kind=='cancel':
        s=command(c,s,'cancel_requested')
        s=command(c,s,'cancel_approved','payee')
        assert s.payer==10_000_000
    else:
        s=command(c,s,'advance_time',at=engine.time_string(engine.deadline(c)))
        assert s.payer==10_000_000
    assert s.lifecycle in engine.TERMINAL and not s.reserves


def test_due_payment_precedes_same_time_advance_withdrawal(make_contract):
    c=make_contract('rental'); s=engine.initial_state(c,10_000_000).state
    s=command(c,s,'advance_reserved',amount_minor=5_000_000)
    s=command(c,s,'apartment_handover_confirmed')
    # At the due instant 25k is already owed: only the remaining 25k is free.
    s=command(c,s,'advance_withdrawn',at='2027-01-01T00:00:00Z',amount_minor=2_500_000)
    assert s.payments[1]=='paid' and s.payer==2_500_000 and 'advance' not in s.reserves


def test_advance_cannot_hide_penalty_or_withdraw_overdue_principal(make_contract):
    c=make_contract('rental'); s=engine.initial_state(c,5_000_000).state
    s=command(c,s,'apartment_handover_confirmed')
    s=command(c,s,'advance_time',at='2027-01-06T00:00:00Z')
    s=command(c,s,'funds_added',amount_minor=2_500_000)
    # Principal is covered but fee is missing. Earmarking does not waive it.
    s=command(c,s,'advance_reserved',amount_minor=2_500_000)
    assert s.payments[1]=='overdue' and engine.withdrawable_advance(c,s)==0
    with pytest.raises(engine.DomainError): command(c,s,'advance_withdrawn',amount_minor=1)
    s=command(c,s,'funds_added',amount_minor=5000)
    assert s.payments[1]=='paid' and s.payer==0 and s.reserves=={'deposit':2_500_000}


def test_advance_alone_does_not_create_a_dispute(make_contract):
    c=make_contract('rental',deposit_minor=0)
    s=engine.initial_state(c,5_000_000).state
    s=command(c,s,'advance_reserved',amount_minor=2_500_000)
    s=command(c,s,'apartment_handover_confirmed')
    with pytest.raises(engine.DomainError): command(c,s,'dispute_opened','payee')


@pytest.mark.parametrize('start,end,day,handover',[
 ('2027-01-15T00:00:00Z','2027-04-15T00:00:00Z',15,'2027-01-16T00:00:00Z'),
 ('2027-01-31T00:00:00Z','2027-04-30T00:00:00Z',31,'2027-02-01T00:00:00Z'),
])
def test_arbitrary_start_completes_all_payments_and_refunds_deposit(make_contract,start,end,day,handover):
 c=make_contract('rental',starts_at=start,ends_at_exclusive=end,payment_day=day,handover_deadline_at=handover)
 cost=sum(p.amount_minor for p in c.payments)
 s=engine.initial_state(c,cost+c.dsl.terms.deposit_minor).state
 s=command(c,s,'apartment_handover_confirmed',at=start)
 s=command(c,s,'advance_time',at=end)
 assert s.lifecycle=='completed' and not s.reserves
 assert s.payee==cost and s.payer==c.dsl.terms.deposit_minor


