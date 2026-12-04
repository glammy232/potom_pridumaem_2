import asyncio
from shared.models import *
from backend.anchors import chat_step, generate_and_verify
from backend.ai_adapter import FixtureAi


def request(c, mode='multi_agent'):
    return GenerationRequest(contract_id=c.contract_id,session_id=c.session_id,version=c.version,deal_spec=DealSpec(template=c.dsl.template,terms=c.dsl.terms.model_dump()),parties=c.parties,execution_context=c.execution_context,mode=mode)

def test_full_input_closes_interview_in_one_call_and_partial_only_asks_missing(make_contract):
    import json
    c=make_contract()
    result=asyncio.run(chat_step(InterviewRequest(contract_id='c',session_id='s',message_id='m',template='sale',user_message=json.dumps({'terms':c.dsl.terms.model_dump()}))))
    assert result.ready_for_generation and result.missing_fields==[]
    partial=asyncio.run(chat_step(InterviewRequest(contract_id='c',session_id='s',message_id='m',template='sale',user_message=json.dumps({'terms':{'subject':'Ноутбук','amount_minor':12300}}))))
    assert partial.missing_fields==['/terms/confirmation_deadline_at']

def test_fixture_generation_has_real_verification_but_no_fake_critic(make_contract):
    result=asyncio.run(generate_and_verify(request(make_contract())))
    assert result.status=='verified' and result.verification.valid
    assert result.critique.status=='not_run' and result.trace['model']=='fixture'

def test_unrequested_price_change_is_repaired_or_rejected(make_contract):
    class ChangingAi(FixtureAi):
        async def compose(self,deal_spec,*,repair=None):
            terms=dict(deal_spec.terms); terms['amount_minor']+=100
            return AiComposeResult(status='composed',template=deal_spec.template,terms=terms,explanation='changed')
    result=asyncio.run(generate_and_verify(request(make_contract()),ai=ChangingAi()))
    assert result.status=='rejected' and result.contract is None
    assert result.attempts==2 and result.validation_errors[0].code=='TERMS_MISMATCH'

def test_repair_is_explicit_bounded_and_baseline_never_uses_it(make_contract):
    class BrokenAi(FixtureAi):
        def __init__(self): self.repairs=[]; self.critics=0
        async def compose(self,deal_spec,*,repair=None):
            self.repairs.append(repair)
            return {'party_id':'invented'}
        async def critique(self,*args): self.critics+=1; raise AssertionError('critic must not get invalid JSON')
    ai=BrokenAi(); result=asyncio.run(generate_and_verify(request(make_contract()),ai=ai))
    assert result.status=='rejected' and result.attempts==2 and len(ai.repairs)==3 and ai.critics==0
    assert ai.repairs[0] is None and ai.repairs[1].validation_errors
    baseline=BrokenAi(); asyncio.run(generate_and_verify(request(make_contract(),'baseline'),ai=baseline))
    assert baseline.repairs==[None] and baseline.critics==0

def test_invalid_integer_is_repaired_before_bfs_and_critic(make_contract):
    class RepairingAi(FixtureAi):
        def __init__(self): self.repairs=[]; self.critics=0
        async def compose(self,deal_spec,*,repair=None):
            self.repairs.append(repair)
            if repair is None:
                terms=dict(deal_spec.terms); terms['amount_minor']=str(terms['amount_minor'])
                return dict(status='composed',template=deal_spec.template,terms=terms,explanation='Wrong JSON type')
            assert repair.verification is None and repair.critique is None
            assert repair.validation_errors[0].path=='/terms/amount_minor'
            assert repair.previous_draft is None and repair.previous_raw_output
            return await super().compose(deal_spec,repair=repair)
        async def critique(self,*args):
            self.critics+=1
            return CritiqueResult(status='passed')
    ai=RepairingAi(); result=asyncio.run(generate_and_verify(request(make_contract()),ai=ai))
    assert result.status=='verified' and result.attempts==1 and ai.critics==1
    assert len(ai.repairs)==2 and not result.validation_errors
    assert result.trace['repair_history'][0]['validation_errors'][0]['path']=='/terms/amount_minor'

def test_agent_restores_agreed_price_automatically(make_contract):
    class RestoringAi(FixtureAi):
        async def compose(self,deal_spec,*,repair=None):
            if repair is None:
                terms=dict(deal_spec.terms); terms['amount_minor']+=100
                return AiComposeResult(status='composed',template=deal_spec.template,terms=terms,explanation='Wrong price')
            assert repair.validation_errors[0].code=='TERMS_MISMATCH'
            return await super().compose(deal_spec,repair=repair)
    result=asyncio.run(generate_and_verify(request(make_contract()),ai=RestoringAi()))
    assert result.status=='verified' and result.attempts==1
    assert result.contract.dsl.terms.amount_minor==make_contract().dsl.terms.amount_minor

def test_user_correction_resolves_persisted_interview_conflict(make_contract):
    import json
    terms=make_contract().dsl.terms.model_dump()
    result=asyncio.run(chat_step(InterviewRequest(contract_id='c',session_id='s',message_id='m',template='sale',terms=terms,
        conflicting_fields=[ConflictingField(path='/terms/amount_minor',message='Какая цена?')],user_message=json.dumps({'terms':{'amount_minor':4_000_000}}))))
    assert result.ready_for_generation and result.conflicting_fields==[] and result.terms['amount_minor']==4_000_000

def test_technical_critic_issue_is_sent_back_for_repair(make_contract):
    class CriticAi(FixtureAi):
        def __init__(self): self.attempt=0
        async def compose(self,deal_spec,*,repair=None):
            if repair:
                assert repair.verification.valid and repair.critique.issues[0].issue_id=='technical'
            self.attempt+=1
            return await super().compose(deal_spec,repair=repair)
        async def critique(self,*args):
            issue=CritiqueIssue(issue_id='technical',code='EXPLANATION_MISMATCH',severity='blocking',path='/explanation',message='Описание расходится с подтверждёнными terms',suggested_fix='Сверить пояснение с DealSpec',status='open' if self.attempt==1 else 'resolved',resolution=None if self.attempt==1 else 'Описание исправлено',requires_user_clarification=False)
            return CritiqueResult(status='issues_found' if self.attempt==1 else 'passed',issues=[issue])
    result=asyncio.run(generate_and_verify(request(make_contract()),ai=CriticAi()))
    assert result.status=='verified' and result.attempts==1
    assert result.critique.issues[0].status=='resolved'
    assert result.trace['repair_history'][0]['critique_issues'][0]['status']=='open'

def test_critic_semantic_ambiguity_returns_conflict_without_fake_missing_fields(make_contract):
    class ClarifyingAi(FixtureAi):
        async def critique(self,*args):
            issue=CritiqueIssue(issue_id='ambiguous-price',code='AMBIGUOUS_TERMS',severity='blocking',path='/terms/amount_minor',message='В описании две неоднозначные цены',suggested_fix='Уточнить итоговую цену у пользователя',status='open',requires_user_clarification=True)
            return CritiqueResult(status='issues_found',issues=[issue])
    result=asyncio.run(generate_and_verify(request(make_contract()),ai=ClarifyingAi()))
    assert result.status=='needs_clarification' and not result.missing_fields
    assert result.conflicting_fields[0].path=='/terms/amount_minor' and result.attempts==0
