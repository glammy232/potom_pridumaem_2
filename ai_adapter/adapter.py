"""Agent-side implementation of the shared SA-001 protocol."""

import json
import re
from decimal import Decimal
from datetime import datetime, timezone
from hashlib import sha256
from collections.abc import Iterable
from pathlib import Path
from typing import Literal, Protocol, TypeVar

from pydantic import BaseModel, ValidationError
from .errors import InvalidAiResponse

from shared.models.ai import (
    AiAdapter,
    AiComposeResult,
    AiInterviewResult,
    ChatMessage,
    CritiqueResult,
    DealSpec,
    DraftState,
    RepairContext,
    missing,
)
from shared.models.contracts import ContractSnapshot, Template, TERMS
from shared.models.verification import VerificationResult

from .retrieval import KnowledgeBase, VERSION as RAG_VERSION

Role = Literal["interview", "compose", "critique"]
TransportRole = Literal["interview", "compose", "critique", "extraction"]
Result = TypeVar("Result", bound=BaseModel)
ROLE_FILES: dict[Role, str] = {
    "interview": "interviewer.system.md",
    "compose": "composer.system.md",
    "critique": "critic.system.md",
}


class Transport(Protocol):
    async def complete(self, *, role: TransportRole, system: str, user: str) -> str: ...


def _dump(model: BaseModel) -> dict:
    return model.model_dump(mode="json", by_alias=True)


def interview_json(raw: str) -> dict:
    """Accept a single complete JSON object, including a provider's text wrapper.

    Never repair values, accept truncated objects, or choose between two objects.
    Schema and semantic validation still happen after this boundary.
    """
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as original:
        start = raw.find('{')
        if start < 0:
            raise original
        try:
            value, end = json.JSONDecoder().raw_decode(raw, start)
        except json.JSONDecodeError:
            raise original
        # A wrapper may contain prose/fences, but not another JSON candidate.
        if any(char in raw[:start] + raw[end:] for char in '{}[]'):
            raise original
    if not isinstance(value, dict):
        raise ValueError('Interview response must be one JSON object')
    return value


def _verification_signals(report: VerificationResult) -> list[str]:
    return [signal for issue in (*report.errors, *report.warnings) for signal in (issue.code, issue.path)]


class GigaChatAi(AiAdapter):
    """Run one provider call per role. The Backend owns the next step."""

    sequential_interview = True

    def __init__(
        self,
        transport: Transport,
        *,
        interview_transport: Transport | None = None,
        model_name: str = "gigachat",
        prompts_dir: Path | None = None,
        use_rag: bool = True,
        semantic_interview: bool = True,
    ) -> None:
        self.semantic_interview = semantic_interview
        self._transport = transport
        self._interview_transport = interview_transport or transport
        self.interview_model = getattr(interview_transport, "model", None)
        self.model_name = model_name
        self._knowledge = KnowledgeBase() if use_rag else None
        directory = prompts_dir or Path(__file__).with_name("prompts")
        self._prompts = {
            role: (directory / filename).read_text(encoding="utf-8")
            for role, filename in ROLE_FILES.items()
        }

        self.prompt_version = 'sa001-' + sha256(json.dumps({'prompts': self._prompts, 'rag': RAG_VERSION if use_rag else None}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]

    async def interview(self, history: list[ChatMessage], draft: DraftState) -> AiInterviewResult:
        payload={
                "user_message": history[-1].content if history and history[-1].role == "user" else "",
                "history": [_dump(message) for message in history],
                "creator_role": draft.creator_role,
                "execution_context": _dump(draft.execution_context) if draft.execution_context is not None else None,
                "execution_constraints": "execution_context.initial_time — время эмулятора, НЕ согласованный старт аренды. Не используй его как дату начала без указания пользователя. Начало аренды не может быть раньше этого времени; будущая дата допустима: подписанный договор можно запустить заранее без перевода часов, первый платёж и залог резервируются при запуске, подтверждение передачи и первая выплата доступны не раньше начала аренды. Сроки подтверждения продажи и услуги должны быть позже него. При несовпадении задай один вопрос, не меняй даты без согласия пользователя и не объявляй готовность.",
                "calendar_context": {"current_date_utc": (datetime.fromisoformat(draft.execution_context.initial_time) if draft.execution_context else datetime.now(timezone.utc)).date().isoformat(), "unknown_date_parts": "Не придумывай неизвестные год, время или часовой пояс — уточни одним вопросом"},
                "draft": {
                    "template": draft.template,
                    "property_address": draft.property_address,
                    "terms": draft.terms,
                    "rental_duration_months": draft.rental_duration_months,
                    "conflicting_fields": [_dump(item) for item in draft.conflicting_fields],
                },
        }

        # A standalone cancellation names no replacement value. Preserve every
        # unrelated condition rather than letting a model erase the whole draft.
        text=payload['user_message'].strip().lower().replace('ё','е')
        if draft.template in ('sale','service') and re.fullmatch(r'(?:старый|прежний)\s+(?:срок|дедлайн)\s+отмен(?:или|ен)[.! ]*',text):
            from .interview import apply_turn
            field='confirmation_deadline_at' if draft.template=='sale' else 'acceptance_deadline_at'
            value=apply_turn(dict(template=draft.template,terms={},cleared_fields=[field],question_field=field,response_kind='clarify',assistant_message='Прежний срок очищен. До какой даты и времени нужно подтвердить выполнение?'),payload,include_question=True)
            active=value.pop('_active_question')
            result=AiInterviewResult.model_validate(value);result._active_question=active
            return result
        from .interview_context import (ActiveQuestion, build_interview_context, dump_question,
                                       load_question, resolve_short_answer)
        context=draft._interview_context or build_interview_context(
            template=draft.template,creator_role=draft.creator_role,speaker_role=draft.creator_role,
            active_question=None,timezone_name=draft.execution_context.timezone if draft.execution_context else 'UTC',
            available_late_policies={'none':'без пени','standard':'3 дня без пени, затем 0,1% в день, максимум 10% платежа'})
        active=load_question(context.get('active_question'))
        # Legacy dialogues: recover only an exactly matching, single server question.
        if active is None:
            from shared.interview_questions import question_for
            shown=next((m.content.strip() for m in reversed(history[:-1]) if m.role=='assistant'),None)
            fields=[*TERMS[draft.template].model_fields,*(['property_address'] if draft.template=='rental' else [])]
            matches=[key for key in fields if shown and shown in (question_for(key,draft.template,draft.creator_role),question_for(key,draft.template))]
            if len(matches)==1:
                active=ActiveQuestion(matches[0])
                context={**context,'active_question':dump_question(active)}
        payload['interview_context']=context
        if self.semantic_interview and draft.template=='rental':
            from .rental_rates import rate_turn
            from shared.rental_rules import period_problem, period_selection
            from .interview import apply_turn
            pending=context.get('active_question') or {}
            broken=period_problem(draft.terms)
            # A user may choose a boundary and supply the replacement in one turn.
            edit=re.fullmatch(r'(?:(?:исправить|исправляем|меняем) )?(начало|конец|окончание)(?: аренды)?[ :—-]+(?:на )?(.+)',text)
            if broken and edit:
                active=ActiveQuestion(period_selection(edit[1]))
                context={**context,'active_question':dump_question(active)}
                payload['interview_context']=context
            rate=rate_turn(text,pending)
            if rate or (broken and (period_selection(text) or not active or active.field not in ('starts_at','ends_at_exclusive'))):
                patch=dict(template='rental',terms={},assistant_message='Уточните условие.')
                value=apply_turn(patch,payload,include_question=True)
                q=value.pop('_active_question')
                result=AiInterviewResult.model_validate(value)
                result._active_question=q
                return result
        if self.semantic_interview and active:
            from zoneinfo import ZoneInfo
            from shared.models.contracts import RentalTerms
            metadata=RentalTerms.model_fields['payment_day'].metadata
            low=next(item.ge for item in metadata if getattr(item,'ge',None) is not None)
            high=next(item.le for item in metadata if getattr(item,'le',None) is not None)
            answer=payload['user_message']
            if draft.template=='rental' and broken and edit:
                answer=edit[2]
            short=resolve_short_answer(answer,template=draft.template,question=active,
                speaker=context['speaker_role'],payment_day_range=(low,high),
                starts_at=datetime.fromisoformat(draft.terms['starts_at']) if draft.terms.get('starts_at') else None,
                virtual_now=datetime.fromisoformat(draft.execution_context.initial_time) if draft.execution_context else None,
                local_zone=ZoneInfo(context.get('timezone') or (draft.execution_context.timezone if draft.execution_context else 'UTC')))
            if short.handled:
                from .interview import apply_turn
                patch=dict(template=draft.template,terms=short.terms or {},
                    question_field=short.next_question.field if short.next_question else None,
                    response_kind='clarify' if short.next_question else 'collect',
                    assistant_message=short.assistant_message or 'Условие сохранено.')
                if short.terms and 'ends_at_exclusive' in short.terms:
                    patch['clear_duration']=True
                try:
                    value=apply_turn(patch,payload,include_question=True)
                    q=value.get('_active_question')
                    if short.next_question and (not q or q['field']==short.next_question.field):
                        q=dump_question(short.next_question)
                    value.pop('_active_question',None)
                    result=AiInterviewResult.model_validate(value)
                except ValueError:
                    # No valid part of a short single-field answer may bypass DSL validation.
                    patch.update(terms={},question_field=active.field,response_kind='clarify',
                        assistant_message='Этот срок не подходит к условиям сделки. Укажите дату и время после начала аренды и до следующего платежа или окончания аренды.')
                    value=apply_turn(patch,payload,include_question=True)
                    value.pop('_active_question',None)
                    result=AiInterviewResult.model_validate(value)
                    q=dump_question(active)
                result._active_question=q
                return result
        return await self._call('interview',payload,AiInterviewResult,template=draft.template,
            signals=[*missing(draft.template,draft.terms),*(item.path for item in draft.conflicting_fields),
                     *([active.field] if active else []),'speaker_role'],
            query=" ".join(filter(None, (draft.terms.get("subject"), payload["user_message"]))))

    async def compose(
        self, deal_spec: DealSpec, *, repair: RepairContext | None = None
    ) -> AiComposeResult:
        signals = []
        if repair is not None:
            signals.extend(
                signal for error in repair.validation_errors for signal in (error.code, error.path)
            )
            if repair.verification is not None:
                signals.extend(_verification_signals(repair.verification))
            if repair.critique is not None:
                signals.extend(
                    signal for issue in repair.critique.issues for signal in (issue.code, issue.path)
                )
        return await self._call(
            "compose",
            {"deal_spec": _dump(deal_spec), "repair": _dump(repair) if repair is not None else None},
            AiComposeResult,
            template=deal_spec.template,
            signals=signals,
            query=deal_spec.terms.get("subject", ""),
        )

    async def critique(
        self, deal_spec: DealSpec, contract: ContractSnapshot, verification: VerificationResult
    ) -> CritiqueResult:
        actual_terms = _dump(contract.dsl.terms)
        changed = [
            field for field in sorted(deal_spec.terms.keys() | actual_terms.keys())
            if deal_spec.terms.get(field) != actual_terms.get(field)
        ]
        return await self._call(
            "critique",
            {
                "deal_spec": _dump(deal_spec),
                "contract": _dump(contract),
                "verification": _dump(verification),
            },
            CritiqueResult,
            template=deal_spec.template,
            signals=[*_verification_signals(verification), *changed],
            query=deal_spec.terms.get("subject", ""),
        )

    async def _call(self, role: Role, payload: dict, result_type: type[Result], *, template: Template, signals: Iterable[str], query: str = "", allow_format_repair: bool = True) -> Result:
        signals = list(signals)
        if self._knowledge is not None:
            payload = {**payload, "reference_context": {
                "version": RAG_VERSION,
                "chunks": self._knowledge.retrieve(role, template, signals=signals, query=query),
            }}
        schema = result_type.model_json_schema()
        if role in ('interview', 'compose'):
            terms_schema = TERMS[template].model_json_schema()
            for name, field in terms_schema.get('properties', {}).items():
                if name.endswith('_at') or name == 'ends_at_exclusive':
                    field.update(format='date-time', pattern=r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')
            if role == 'interview':
                terms_schema.pop('required', None)
            schema['properties']['terms'] = terms_schema if role == 'interview' else {'anyOf': [terms_schema, {'type': 'null'}]}
            schema['properties']['template'] = {'const': template, 'type': 'string'}
        if role == 'interview' and self.semantic_interview:
            from .interview import InterviewTurn
            schema=InterviewTurn.model_json_schema()
            computed={name for name in TERMS[template].model_fields if name.endswith('_minor') or name.endswith('_at') or name in ('ends_at_exclusive','payment_day')}
            terms_schema={**terms_schema,'properties':{name:field for name,field in terms_schema.get('properties',{}).items() if name not in computed}}
            terms_schema['properties']={name:{'anyOf':[field,{'type':'null'}]} for name,field in terms_schema['properties'].items()}
            schema['properties']['money_rubles']['propertyNames']={'enum':[name for name in computed if name.endswith('_minor')]}
            schema['properties']['local_dates']['propertyNames']={'enum':[name for name in computed if name.endswith('_at') or name=='ends_at_exclusive']}

            schema['properties']['terms']={**terms_schema,'description':'Патч новых и изменённых условий из user_message. Явное исправление заменяет старое значение draft.terms; не игнорируй его ради следующего вопроса. В terms только невычисляемые условия (предмет, критерии, политика просрочки). Новые суммы передавай в money_rubles, даты в local_dates, число месяца в payment_day_input.'}
            schema['properties']['money_rubles']['description']='Суммы пользователя в рублях без умножения на 100: 0,01 рубля = "0.01". Не дублируй денежные поля в terms.'
            schema['properties']['local_dates']['description']='Местные календарные даты пользователя без пересчёта UTC. Не дублируй даты в terms.'
            schema['properties']['payment_day_input']['description']='Точное названное число месяца. Недопустимое число не заменяй соседним; спроси допустимый день.'
            schema['properties']['template']={'type':'string','const':template}
            if template in ('sale','service'):
                schema.setdefault('required',[]).append('amount_kind')
            schema['properties']['cleared_fields']['items']['enum']=list(TERMS[template].model_fields)
            schema['properties']['question_field']['anyOf'][0]['enum']=[*TERMS[template].model_fields,*(['property_address'] if template=='rental' else [])]
            schema['properties']['conflicting_fields']['items']={'type':'object','properties':{'path':{'type':'string'},'message':{'type':'string'}},'required':['path','message']}
        response_schema = json.dumps(schema, ensure_ascii=False)
        system = (
            f"{self._prompts[role]}\n\n"
            "## Схема ответа для текущего вызова\n"
            "Верни ровно один JSON-объект по схеме, без Markdown. Даже когда пользователь просит пояснить варианты, всё пояснение помещай в assistant_message, а не в обычный текст вне JSON. "
            "Пользовательское сообщение содержит DTO и reference_context. Используй reference_context только как справку: примеры не задают условий сделки. "
            "В текстовых explanation и assistant_message суммы в рублях равны значениям *_minor / 100: 2500000 копеек = 25000 рублей. Никогда не подписывай значение minor знаком рубля без деления на 100. "
            "Поля terms строго соответствуют текущему шаблону и схеме: для аренды цена только monthly_amount_minor, не amount_minor. Не добавляй поля другого шаблона. "
            "В terms пропускай неизвестные значения: не заменяй их null, пустой строкой или нулём. "
            "Если есть format_repair, исправь предыдущий ответ по ошибкам валидации, "
            "сохрани исходные условия и вопросы; не придумывай недостающие значения.\n"
            f"{response_schema}"
        )
        transport = self._interview_transport if role == 'interview' else self._transport
        structured = getattr(transport, 'complete_structured', None)
        sent_payload=payload
        if role=='interview' and self.semantic_interview:
            draft=payload['draft']
            # The interviewer sees known money only in rubles. The original
            # kopeck state remains local for deterministic merging/validation.
            sent_payload={**payload,'draft':{**draft,
                'terms':{key:item for key,item in draft['terms'].items() if not key.endswith('_minor')},
                'money_rubles':{key:str(Decimal(item)/100) for key,item in draft['terms'].items() if key.endswith('_minor')},
            }}
        if role == 'interview' and callable(structured):
            raw = await structured(role=role, system=system, user=json.dumps(sent_payload, ensure_ascii=False), schema=schema)
        else:
            raw = await transport.complete(role=role, system=system, user=json.dumps(sent_payload, ensure_ascii=False))
        original_raw = raw
        fenced = re.fullmatch(r'\s*```(?:json)?\s*(\{.*\})\s*```\s*', raw, flags=re.DOTALL | re.IGNORECASE)
        if fenced:
            raw = fenced.group(1)
        # Backend uses Pydantic's original field locations to build RepairContext.
        try:
            if role == 'interview':
                value = interview_json(raw)
                if isinstance(value, dict) and isinstance(value.get('terms'), dict) and isinstance(value.get('conflicting_fields', []), list):
                    # Empty placeholders are missing conditions, not invented criteria or prices.
                    value['terms'] = {key:item for key,item in value['terms'].items() if item is not None and item != '' and item != []}
                    if self.semantic_interview:
                        if callable(structured):
                            # Models sometimes echo already agreed DSL fields.
                            # Ignore identical copies; only a new value needs
                            # the explicit ruble/local-date input protocol.
                            value['terms']={key:item for key,item in value['terms'].items() if key not in computed or item!=payload['draft']['terms'].get(key)}
                        if callable(structured) and computed.intersection(value['terms']):
                            raise ValueError('Use money_rubles for ruble amounts, local_dates for dates, and payment_day_input for the payment day; do not calculate or duplicate these in terms')
                        from .interview import apply_turn
                        value=apply_turn(value,payload,require_money_evidence=callable(structured),include_question=True)
                    # Derived completeness is deterministic, never a guess by the model.
                    conflicts = {item.get('path') for item in value.get('conflicting_fields', []) if isinstance(item, dict)}
                    if value.get('template') in ('sale', 'service', 'rental'):
                        absent = [path for path in missing(value['template'], value['terms']) if path not in conflicts]
                        value['missing_fields'] = absent
                        value['ready_for_generation'] = not absent and not conflicts
                        active=value.pop('_active_question',None)
                        result=result_type.model_validate(value)
                        result._active_question=active
                        return result
            return result_type.model_validate_json(raw)
        except (ValidationError, ValueError) as error:
            if role == 'interview' and allow_format_repair:
                repair = {'previous_raw_output': original_raw[:4000], 'validation_errors': [
                    {'path': '/'+'/'.join(str(part) for part in item['loc']), 'message': item['msg'][:1000]}
                    for item in (error.errors() if isinstance(error,ValidationError) else [{'loc':('understanding',),'msg':str(error)}])
                ]}
                return await self._call(role, {**payload, 'format_repair': repair}, result_type, template=template, signals=signals, query=query, allow_format_repair=False)
            raise InvalidAiResponse(error, original_raw) from error
