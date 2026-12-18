import pytest
from shared.models import AnalysisLimits
from backend.domain import engine
from backend.domain.verifier import verify_contract, replay_counterexample

@pytest.mark.parametrize('template', ['sale', 'service', 'rental'])
def test_bfs_valid_templates(template,make_contract):
    c=make_contract(template)
    result=verify_contract(c)
    assert result.valid, result.model_dump()
    assert result.states_explored>1 and result.transitions_explored>0 and result.dsl_sha256

def test_bfs_limits_fail_closed(make_contract):
    result=verify_contract(make_contract(),limits=AnalysisLimits(states=1,transitions=1,elapsed_ms=5000))
    assert not result.valid and result.errors[0].code=='ANALYSIS_LIMIT'

def test_bfs_detects_missing_timeout_and_trace_replays(make_contract,monkeypatch):
    c=make_contract()
    original=engine.next_boundaries
    monkeypatch.setattr(engine,'next_boundaries',lambda c,s: [] if s.lifecycle=='active' else original(c,s))
    result=verify_contract(c)
    assert not result.valid and result.errors[0].code=='FUNDS_LOCKED'
    trace=result.errors[0].counterexample
    assert trace and trace.steps and replay_counterexample(c,trace)

def test_bfs_detects_money_creation_and_trace_replays(make_contract,monkeypatch):
    c=make_contract(); original=engine.transition
    def broken(c,s,event):
        result=original(c,s,event)
        if event.type=='delivery_confirmed': result.state.payee+=1
        return result
    monkeypatch.setattr(engine,'transition',broken)
    result=verify_contract(c)
    assert not result.valid and result.errors[0].code=='MONEY_NOT_CONSERVED'
    assert replay_counterexample(c,result.errors[0].counterexample)


def test_bfs_checks_optional_advance_transfers_and_returns(make_contract,monkeypatch):
    c=make_contract('rental'); original=engine.transition
    seen=set()
    def observe(c,s,event):
        result=original(c,s,event)
        if event.type.startswith('advance_'):
            seen.add(event.type)
        return result
    monkeypatch.setattr(engine,'transition',observe)
    result=verify_contract(c)
    assert result.valid,result.model_dump()
    assert {'advance_reserved','advance_withdrawn'} <= seen
    assert result.model_scope=='bounded-template-v2-advance'


def test_bfs_detects_advance_money_creation_with_replay(make_contract,monkeypatch):
    c=make_contract('rental'); original=engine.transition
    def broken(c,s,event):
        result=original(c,s,event)
        if event.type=='advance_withdrawn': result.state.payer+=1
        return result
    monkeypatch.setattr(engine,'transition',broken)
    result=verify_contract(c)
    assert not result.valid and result.errors[0].code=='MONEY_NOT_CONSERVED'
    assert replay_counterexample(c,result.errors[0].counterexample)


def test_annual_rental_completes_with_default_budget():
    import json
    from pathlib import Path
    from shared.models import build_snapshot,Party,ExecutionContext
    c=json.loads((Path(__file__).parent/'fixtures/annual-rental.json').read_text())
    snapshot=build_snapshot(template=c['template'],terms=c['terms'],contract_id=c['id'],session_id='annual-regression',version=1,parties=[Party(party_id=r,wallet_id='w:'+r,login=r,role=r) for r in ('payer','payee')],context=ExecutionContext(initial_time=c['initial_time'],timezone=c['timezone']),property_address=c.get('property_address'))
    result=verify_contract(snapshot)
    assert result.valid,result.model_dump()
    assert result.limits==AnalysisLimits()
    assert result.states_explored<=result.limits.states
    assert result.transitions_explored<=result.limits.transitions
