import json
from jsonschema import Draft202012Validator
from shared.models import AiInterviewResult, AiComposeResult, GenerationResult, RepairContext
from conftest import ROOT


def load(name):
    return json.loads((ROOT/name).read_text())

def test_exported_interview_schema_supports_conflicts_and_rejects_false_readiness():
    schema=load('shared/schemas/v0.2/ai-interview.schema.json')
    validator=Draft202012Validator(schema)
    for name in ['interview-complete','interview-partial','interview-conflict']:
        value=load(f'shared/examples/v0.2/{name}.json')['response']
        value.pop('session_id')
        validator.validate(value)
        AiInterviewResult.model_validate(value)
    conflict=load('shared/examples/v0.2/interview-conflict.json')['response']
    conflict.pop('session_id'); conflict['ready_for_generation']=True
    assert list(validator.iter_errors(conflict))

def test_exported_validation_repair_has_no_fake_bfs_and_preserves_integer_contract():
    example=load('shared/examples/v0.2/generation-validation-repair.json')
    calls=example['agent_calls']
    assert [call['role'] for call in calls]==['compose','compose','critique']
    assert isinstance(calls[0]['response']['terms']['amount_minor'],str)
    repair=RepairContext.model_validate(calls[1]['request']['repair'])
    assert repair.verification is None and repair.critique is None
    assert repair.validation_errors[0].path=='/terms/amount_minor'
    AiComposeResult.model_validate(calls[1]['response'])
    result=GenerationResult.model_validate(example['response'])
    assert result.status=='verified' and result.attempts==1
    rejected=GenerationResult.model_validate(load('shared/examples/v0.2/generation-schema-rejected.json')['response'])
    assert rejected.status=='rejected' and rejected.verification is None and rejected.validation_errors
