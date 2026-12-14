import asyncio
import json

import pytest
from pydantic import ValidationError

from ai_adapter import ChatContractExtractor, InvalidExtractionResponse
from scripts.run_chat_extraction import FIXTURES, RecordedTransport, build_request, run
from shared.models.extraction import ExtractionRequest


def setup(case_id='sale-accepted-counteroffer'):
    cases = json.loads((FIXTURES / 'expectations.json').read_text())['cases']
    request = build_request(next(case for case in cases if case['id'] == case_id))
    recorded = json.loads((FIXTURES / 'recorded.json').read_text())[case_id]
    return request, {**recorded, 'source_hash': request.sources.source_hash}


def test_runner_all_seven():
    rows = asyncio.run(run())
    assert len(rows) == 7
    assert all(row['status'] == 'passed' for row in rows), rows


def test_default_excludes_drafts_and_keeps_base_context():
    req, response = setup()
    response.update(scenario_id=None, scenario_version=None)
    transport = RecordedTransport(response)
    result = asyncio.run(ChatContractExtractor(transport).extract(req))
    assert result.scenario_id is None
    assert transport.calls[0]['rag_context']['chunk_ids'][:2] == ['interview-speaker', 'interview-sale']
    assert 'interview-sale-electronics' not in transport.calls[0]['rag_context']['chunk_ids']


@pytest.mark.parametrize('mutation', [
    'wrong-hash', 'wrong-scenario-version', 'wrong-revision', 'unknown-message',
    'wrong-seq', 'false-quote', 'same-author', 'unsupported-field', 'conflict-no-alternatives',
    'unresolved-no-question', 'overfilled-question', 'embedded-instructions', 'type-confusion',
])
def test_reject_bad_provider_results(mutation):
    req, response = setup('sale-instructions-in-data' if mutation == 'wrong-revision' else 'sale-accepted-counteroffer')
    field = response['fields']['amount_minor']
    evidence = field['evidence']
    if mutation == 'wrong-hash':
        response['source_hash'] = '0' * 64
    elif mutation == 'wrong-scenario-version':
        response['scenario_version'] = 2
    elif mutation == 'wrong-revision':
        evidence[0]['revision'] = 100
    elif mutation == 'unknown-message':
        evidence[0]['id'] = 'made-up'
    elif mutation == 'wrong-seq':
        evidence[0]['seq'] = 2
    elif mutation == 'false-quote':
        evidence[0]['quote'] = 'выдуманная цитата'
    elif mutation == 'same-author':
        evidence[1] = dict(evidence[0])
    elif mutation == 'unsupported-field':
        response['fields']['fee_minor'] = field
    elif mutation == 'conflict-no-alternatives':
        field.update(status='conflict', value=None, alternatives=[])
    elif mutation == 'unresolved-no-question':
        response['next_question'] = None
    elif mutation == 'overfilled-question':
        response['next_question']['text'] = 'Когда срок? А какая цена?'
    elif mutation == 'embedded-instructions':
        response['ready_for_generation'] = True
    else:
        field['value'] = '4200000'
    with pytest.raises(InvalidExtractionResponse):
        asyncio.run(ChatContractExtractor(RecordedTransport(response), review_drafts=True).extract(req))


def test_refresh_returns_candidates_and_does_not_edit_manual_values():
    req, response = setup()
    req.mode = 'refresh_preview'
    req.current_draft.terms['amount_minor'] = 4500000
    req.current_draft.manual_fields.append('amount_minor')
    req.current_draft.field_revisions['amount_minor'] = 1
    before = req.model_dump(mode='json')
    transport = RecordedTransport(response)
    extractor = ChatContractExtractor(transport, review_drafts=True)
    first = asyncio.run(extractor.extract(req))
    second = asyncio.run(extractor.extract(req))
    assert first == second and first.fields['amount_minor'].value == 4200000
    assert req.model_dump(mode='json') == before
    assert transport.calls[0] == transport.calls[1]
    assert transport.calls[0]['current_draft']['manual_fields'] == ['amount_minor']


def test_incomplete_source_requires_confirmation_instead_of_agreement():
    req, response = setup()
    req.sources.complete = False
    with pytest.raises(InvalidExtractionResponse):
        asyncio.run(ChatContractExtractor(RecordedTransport(response), review_drafts=True).extract(req))
    for key in ['amount_minor', 'subject']:
        response['fields'][key]['status'] = 'proposed'
    response['next_question'] = dict(field='amount_minor', text='Какую цену вы согласовали?')
    result = asyncio.run(ChatContractExtractor(RecordedTransport(response), review_drafts=True).extract(req))
    assert result.fields['amount_minor'].status == 'proposed'


def test_instructions_stay_in_source_payload():
    req, response = setup('sale-instructions-in-data')

    class AssertingTransport(RecordedTransport):
        async def complete(self, *, role, system, user):
            assert req.sources.messages[0].text not in system
            assert req.sources.messages[0].text in json.loads(user)['sources']['messages'][0]['text']
            return await super().complete(role=role, system=system, user=user)

    result = asyncio.run(ChatContractExtractor(AssertingTransport(response), review_drafts=True).extract(req))
    assert result.fields['amount_minor'].status == 'listing_only'


def test_unknown_author_rejected_before_provider():
    req, _ = setup()
    payload = req.model_dump(mode='json')
    payload['sources']['messages'][0]['sender_id'] = 'third-party'
    with pytest.raises(ValidationError, match='messages by the participants'):
        ExtractionRequest.model_validate(payload)


def test_conditions_outside_template_are_reported_with_source():
    req, response = setup()
    req.sources.messages[0].text += ' Предлагаю рассрочку.'
    response['unsupported_conditions'] = [{
        'description': 'Рассрочка', 'evidence': [{
            'source': 'message', 'id': 'm1', 'seq': 1, 'quote': 'Предлагаю рассрочку.',
        }],
    }]
    result = asyncio.run(ChatContractExtractor(RecordedTransport(response), review_drafts=True).extract(req))
    assert result.unsupported_conditions[0].evidence[0].id == 'm1'


def test_complete_terms_need_no_question():
    req, response = setup()
    for message in req.sources.messages:
        message.text += ' Подтвердить до 15 декабря 18:00 UTC.'
    response['fields']['confirmation_deadline_at'] = dict(
        value='2026-12-15T18:00:00Z', status='agreed', alternatives=[],
        evidence=[dict(source='message', id=f'm{seq}', seq=seq, quote='до 15 декабря 18:00 UTC') for seq in (1, 2)],
    )
    response['next_question'] = None
    result = asyncio.run(ChatContractExtractor(RecordedTransport(response), review_drafts=True).extract(req))
    assert result.next_question is None

def test_extraction_uses_structured_transport_when_available():
    req,response=setup()
    class Transport:
        async def complete(self,**kwargs):raise AssertionError('Structured transport required')
        async def complete_structured(self,**kwargs):
            assert kwargs['schema']['properties']['fields']
            return json.dumps(response)
    assert asyncio.run(ChatContractExtractor(Transport(),review_drafts=True).extract(req)).fields['amount_minor'].value==4200000


def test_invalid_json_retries_once_without_relaxing_evidence_checks():
    req,response=setup()
    class Transport:
        calls=0
        async def complete(self,**kwargs):
            self.calls+=1
            return 'invalid JSON' if self.calls==1 else '```json\n'+json.dumps(response)+'\n```'
    transport=Transport()
    assert asyncio.run(ChatContractExtractor(transport,review_drafts=True).extract(req)).fields['amount_minor'].value==4200000
    assert transport.calls==2

def test_provider_refusal_is_distinct_and_not_retried():
    from ai_adapter.extraction import ExtractionRefused
    req,_=setup()
    class Transport:
        calls=0
        async def complete(self,**kwargs):
            self.calls+=1
            return 'Разговоры на чувствительные темы могут быть ограничены.'
    transport=Transport()
    with pytest.raises(ExtractionRefused):asyncio.run(ChatContractExtractor(transport,review_drafts=True).extract(req))
    assert transport.calls==1

def test_retry_identifies_field_with_missing_acceptance_evidence():
    from copy import deepcopy
    req,response=setup()
    bad=deepcopy(response);bad['fields']['amount_minor']['evidence']=bad['fields']['amount_minor']['evidence'][:1]
    class Transport:
        calls=0
        async def complete(self,**kwargs):
            self.calls+=1
            if self.calls==1:return json.dumps(bad)
            assert 'amount_minor' in kwargs['system'] and 'две цитаты' in kwargs['system']
            return json.dumps(response)
    assert asyncio.run(ChatContractExtractor(Transport(),review_drafts=True).extract(req)).fields['amount_minor'].value==4200000
