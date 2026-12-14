"""Run the seven contract examples with a recorded or live provider."""

import argparse
import asyncio
import json
from pathlib import Path
import sys

from ai_adapter import ChatContractExtractor, open_gigachat
from shared.models.contracts import TERMS, canonical_hash
from shared.models.extraction import ExtractionRequest

FIXTURES = Path(__file__).parents[1] / 'tests/ai_integration/cases/extraction'


class RecordedTransport:
    def __init__(self, response: dict):
        self.response = response
        self.calls = []

    async def complete(self, *, role, system, user):
        assert role == 'extraction'
        self.calls.append(json.loads(user))
        return json.dumps(self.response, ensure_ascii=False)


def build_request(case):
    data = case['input']
    template = data['template']
    listing = {**data['listing'], 'template': template}
    messages = data['messages']
    return ExtractionRequest(
        schema_version='chat-contract-input.v1', request_id=case['id'], mode='initial', session_id='private-demo-session',
        draft_id='demo-deal', draft_revision=1,
        trusted_context=dict(owner_id='payer', counterparty_id='payee', creator_role='payer',
                             template=template, timezone=data['timezone'],
                             captured_at='2026-12-11T13:00:00+05:00', allowed_fields=list(TERMS[template].model_fields)),
        sources=dict(conversation_id='demo-conversation', source_max_seq=max(m['seq'] for m in messages),
                     source_hash=canonical_hash(dict(listing=listing, messages=messages)), complete=data['complete'],
                     listing=listing, messages=messages),
        current_draft=dict(terms={'subject': listing['title']}),
    )


def check_case(result, case):
    expected = case['expected']
    actual_scenario = f'{result.scenario_id}.v{result.scenario_version}'
    if actual_scenario != expected['scenario_id']:
        raise AssertionError('scenario mismatch')
    for key, should in expected['fields'].items():
        actual = result.fields[key]
        value = actual.value
        expected_value = should['value']
        if isinstance(expected_value, list) and isinstance(value, list):
            value = [entry.strip().rstrip('.').casefold() for entry in value]
            expected_value = [entry.strip().rstrip('.').casefold() for entry in expected_value]
        if (value, actual.status) != (expected_value, should['status']):
            raise AssertionError(f'{key}: value or status mismatch')
        evidence = actual.evidence if actual.status != 'conflict' else [
            item for alternative in actual.alternatives for item in alternative.evidence
        ]
        if {e.id for e in evidence} != set(should['evidence_ids']):
            raise AssertionError(f'{key}: source IDs mismatch')
    if (result.next_question.field if result.next_question else None) != expected['next_question_field']:
        raise AssertionError('next question field mismatch')


async def run(live_transport=None):
    cases = json.loads((FIXTURES / 'expectations.json').read_text())['cases']
    recorded = json.loads((FIXTURES / 'recorded.json').read_text())
    reports = []
    for case in cases:
        request = build_request(case)
        response = {**recorded[case['id']], 'source_hash': request.sources.source_hash}
        extractor = ChatContractExtractor(live_transport or RecordedTransport(response), review_drafts=True)
        row = {'id': case['id']}
        try:
            result = await extractor.extract(request)
            # These fixtures are synthetic. Do not persist raw replies for real snapshots.
            row['actual'] = result.model_dump(mode='json')
            check_case(result, case)
            row['status'] = 'passed'
        except (ValueError, AssertionError, TimeoutError) as error:
            row.update(status='failed', error=str(error))
        except Exception as error:
            if live_transport is None:
                raise
            row.update(status='failed', error=type(error).__name__)
        reports.append(row)
    return reports


async def main(live, output):
    mode = 'gigachat' if live else 'recorded'
    if live:
        try:
            async with open_gigachat() as transport:
                reports = await run(transport)
        except Exception as error:
            reason = str(error) if str(error).startswith('Set GIGACHAT_CREDENTIALS') else type(error).__name__
            output.write_text(json.dumps({'mode': mode, 'status': 'blocked', 'reason': reason}, ensure_ascii=False) + '\n')
            return 2
    else:
        reports = await run()
    output.write_text(json.dumps({'mode': mode, 'cases': reports}, ensure_ascii=False, indent=2) + '\n')
    return int(any(row['status'] != 'passed' for row in reports))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    options = parser.parse_args()
    sys.exit(asyncio.run(main(options.live, options.output)))
