"""Replace FixtureAi with Dmitry's implementation of shared.models.ai.AiAdapter."""
import json
from pathlib import Path
from shared.models import AiInterviewResult, AiComposeResult, CritiqueResult, DraftState, DealSpec, RepairContext, ChatMessage, ContractSnapshot, VerificationResult, ConflictingField, missing

class FixtureAi:
    model_name = 'fixture'

    async def interview(self, history: list[ChatMessage], draft: DraftState) -> AiInterviewResult:
        latest = history[-1].content
        terms = dict(draft.terms)
        address=draft.property_address
        conflicts = [item.model_copy(deep=True) for item in draft.conflicting_fields]
        if latest.strip().casefold() == 'пример':
            path = Path(__file__).resolve().parents[1] / 'shared' / 'examples' / 'v0.2' / f'{draft.template}.json'
            terms = json.loads(path.read_text())['terms']
            conflicts = []
            if draft.template=='rental':address='г. Екатеринбург, ул. Учебная, д. 1, кв. 10'
        else:
            try:
                value = json.loads(latest)
                if not isinstance(value, dict) or not {'terms'} <= set(value) or set(value) - {'terms', 'conflicting_fields', 'property_address'} or not isinstance(value['terms'], dict):
                    raise ValueError('fixture expects {terms: {...}}')
                terms.update(value['terms'])
                address=value.get('property_address',address)
                conflicts = [item for item in conflicts if item.path.removeprefix('/terms/') not in value['terms']]
                if 'conflicting_fields' in value:
                    conflicts = [ConflictingField.model_validate(item) for item in value['conflicting_fields']]
            except json.JSONDecodeError:
                # No pretending that natural language was understood by a model.
                pass
        absent = [path for path in missing(draft.template, terms) if path not in {item.path for item in conflicts}]
        return AiInterviewResult(property_address=address,template=draft.template, terms=terms, missing_fields=absent, conflicting_fields=conflicts, ready_for_generation=not absent and not conflicts,
            assistant_message=('Демо: условия собраны. Проверьте карточку и фиксированные правила шаблона.' if not absent and not conflicts else 'Fixture-режим: пришлите JSON {"terms": {...}} с недостающими полями либо явно выберите «пример». Нужны: ' + ', '.join(absent)))

    async def compose(self, deal_spec: DealSpec, *, repair: RepairContext | None = None) -> AiComposeResult:
        return AiComposeResult(status='composed', template=deal_spec.template, terms=deal_spec.terms, explanation='Fixture: подтверждённые terms переданы без изменения. Не результат live LLM.')

    async def critique(self, deal_spec: DealSpec, contract: ContractSnapshot, verification: VerificationResult) -> CritiqueResult:
        # Demonstration only; never fabricate discovered/resolved semantic risks.
        return CritiqueResult(status='not_run')
