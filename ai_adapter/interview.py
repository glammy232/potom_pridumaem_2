"""Merge interview patches and validate cross-field dependencies."""
from shared.rental_rules import period_problem, period_state, period_selection
from datetime import datetime
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from shared.chat_money import guard_message
from shared.models.ai import missing,validate_terms,ConflictingField
from shared.models.contracts import TERMS, add_months


class LocalDateInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    value: str = Field(description='Local calendar date YYYY-MM-DD or local datetime YYYY-MM-DDTHH:MM:SS, without UTC conversion')
    timezone: str | None = Field(default=None,description='IANA zone explicitly named by the user; otherwise omit to use execution_context.timezone')


class InterviewTurn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    template: Literal['sale','service','rental']
    terms: dict
    money_rubles: dict[str,Decimal] = Field(default_factory=dict)
    money_evidence: dict[str,str] = Field(default_factory=dict, description='Exact quote from the latest user_message supporting each new or changed ruble amount; never quote draft or assistant examples')
    local_dates: dict[str,LocalDateInput] = Field(default_factory=dict)
    payment_day_input: StrictInt | None = None
    property_address: str | None = Field(default=None,min_length=5,max_length=500)
    clear_property_address: bool = False
    assistant_message: str = Field(min_length=1,max_length=4000)
    conflicting_fields: list[ConflictingField] = Field(default_factory=list)
    cleared_fields: list[str] = Field(default_factory=list)
    rental_duration_months: StrictInt | None = Field(default=None,ge=1,le=12)
    clear_duration: bool = False
    deposit_months: Decimal | None = Field(default=None,ge=0,le=100)
    amount_kind: Literal['total','unit_rate','unknown'] | None = None
    question_field: str | None = None
    response_kind: Literal['collect', 'clarify', 'explain'] = Field(
        default='collect',
        description='collect: next missing condition; clarify: ambiguity in one named condition; explain: answer a user question about one condition. Never request multiple conditions in assistant_message.',
    )
    explanation_topic: Literal['handover'] | None = None


def apply_turn(value,payload,*,require_money_evidence=False,include_question=False):
    value={**value,'terms':dict(value.get('terms',{}))}
    # Tolerate misplaced envelope metadata without interpreting or changing its value.
    for key in ('rental_duration_months','deposit_months','amount_kind','clear_duration','cleared_fields','question_field','response_kind','property_address','clear_property_address','explanation_topic','money_rubles','money_evidence','local_dates','payment_day_input'):
        if key in value['terms']:
            nested=value['terms'].pop(key)
            if key in value and value[key]!=nested:raise ValueError(f'Conflicting metadata locations for {key}')
            value[key]=nested
    from shared.source_date_guards import invalid_calendar_date, denies_confirmation_deadline
    source=payload.get('user_message','')
    pending=(payload.get('interview_context') or {}).get('active_question') or {}
    followup=None
    money_blocked=[]
    if payload['draft']['template']=='rental':
        from .rental_rates import rate_turn
        rate=rate_turn(source,pending)
        if rate:
            amount,prompt,followup=rate
            value=dict(template='rental',terms={'monthly_amount_minor':amount} if amount else {},
                       assistant_message=prompt or 'Условие сохранено.')
    invalid_date=invalid_calendar_date(source)
    denied_deadline=payload['draft']['template']=='sale' and denies_confirmation_deadline(source)
    blocked=set()
    if invalid_date:
        blocked.update(k for k in value.get('local_dates',{}) if k.endswith('_at') or k=='ends_at_exclusive')
        blocked.update(k for k in value['terms'] if k.endswith('_at') or k=='ends_at_exclusive')
        question=value.get('question_field')
        if question and (question.endswith('_at') or question=='ends_at_exclusive'):blocked.add(question)
    if invalid_date and not blocked:
        # A provider may omit its target after rejecting an impossible date.
        # Use the server-owned question before falling back to the template.
        date_fields={k for k in TERMS[payload['draft']['template']].model_fields
                     if k.endswith('_at') or k=='ends_at_exclusive'}
        target=pending.get('field')
        blocked.add(target if target in date_fields else
                    {'sale':'confirmation_deadline_at','service':'acceptance_deadline_at','rental':'starts_at'}[payload['draft']['template']])
    if denied_deadline:blocked.add('confirmation_deadline_at')
    for key in blocked:
        value['terms'].pop(key,None)
        value.get('local_dates',{}).pop(key,None)
    if blocked:
        if 'ends_at_exclusive' in blocked:
            value['clear_duration']=True
            value.pop('rental_duration_months',None)
        value['cleared_fields']=list(set(value.get('cleared_fields',[]))|blocked)
        value['conflicting_fields']=[c for c in value.get('conflicting_fields',[]) if (c.get('path') if isinstance(c,dict) else c.path) not in {'/terms/'+k for k in blocked}]
        key=sorted(blocked)[0]
        value.update(question_field=key,response_kind='clarify',assistant_message=('Такой календарной даты не существует. Укажите правильную дату и время.' if invalid_date else 'Срок самовывоза не задаёт срок подтверждения получения. До какой даты и времени покупатель должен подтвердить получение?'))
    turn=InterviewTurn.model_validate(value)
    template=payload['draft']['template']
    speaker=(payload.get('interview_context') or {}).get('speaker_role') or payload.get('creator_role')
    from shared.interview_questions import question_for
    active_field=None
    active_choices=None
    # A conflict in one condition must not invalidate unrelated clear fields.
    conflict_keys={c.path.removeprefix('/terms/') for c in turn.conflicting_fields}
    normalized={k:v for k,v in turn.terms.items() if k not in conflict_keys}

    for key,rubles in turn.money_rubles.items():
        if key in conflict_keys:continue
        if key not in TERMS[template].model_fields or not key.endswith('_minor'):
            raise ValueError('money_rubles must use supported monetary field names')
        if key in normalized:raise ValueError('Use money_rubles or terms for a monetary field, not both')
        if not rubles.is_finite() or not 0<=rubles<=10_000_000:
            raise ValueError('Amount is outside 0–10,000,000 rubles; ask for a supported amount, do not clamp it')
        if rubles*100 != (rubles*100).to_integral_value():
            raise ValueError('Amounts must use whole kopecks; do not round the user amount, ask for a supported amount')
        if require_money_evidence and int(rubles*100)!=payload['draft']['terms'].get(key):
            quote=turn.money_evidence.get(key,'').strip()
            if not quote or quote not in payload.get('user_message',''):
                raise ValueError(f'{key}: a new amount needs money_evidence quoting the latest user_message. Preserve the previous amount when only another condition was supplied; never convert draft kopecks into rubles again.')
        if require_money_evidence and int(rubles*100)!=payload['draft']['terms'].get(key):
            from shared.money_evidence import unsupported_amount
            if unsupported_amount(int(rubles*100),quote,source=source):
                money_blocked.append(key)
                continue
        normalized[key]=int(rubles*100)
    date_fields={name for name in TERMS[template].model_fields if name.endswith('_at') or name=='ends_at_exclusive'}
    for key,local in turn.local_dates.items():
        if key in conflict_keys:continue
        if key not in date_fields:raise ValueError('local_dates must use supported date field names')
        if key in normalized:raise ValueError('Use local_dates or terms for a date, not both')
        parsed=datetime.fromisoformat(local.value)
        if parsed.microsecond:raise ValueError('Use whole-second local dates')
        if parsed.tzinfo is not None:
            if local.timezone:raise ValueError('Use an explicit UTC offset or an IANA zone, not both')
            normalized[key]=parsed.astimezone(ZoneInfo('UTC')).isoformat().replace('+00:00','Z')
            continue
        try:zone=ZoneInfo(local.timezone or (payload.get('execution_context') or {}).get('timezone','UTC'))
        except (ZoneInfoNotFoundError,ValueError) as error:raise ValueError('Unknown timezone; ask for a supported timezone') from error
        aware=parsed.replace(tzinfo=zone)
        if aware.astimezone(ZoneInfo('UTC')).astimezone(zone).replace(tzinfo=None)!=parsed:
            raise ValueError('This local time does not exist due to a timezone transition; ask for another time')
        if aware.utcoffset()!=parsed.replace(tzinfo=zone,fold=1).utcoffset():
            raise ValueError('This local time is ambiguous; ask for an explicit UTC offset')
        normalized[key]=aware.astimezone(ZoneInfo('UTC')).isoformat().replace('+00:00','Z')
    if turn.payment_day_input is not None:
        if template!='rental' or 'payment_day' in normalized:raise ValueError('Use payment_day_input only for rental, without a duplicate payment_day')
        normalized['payment_day']=turn.payment_day_input
    turn=turn.model_copy(update={'terms':normalized})
    if turn.clear_duration and turn.rental_duration_months is not None:
        raise ValueError('Do not clear duration and set a new duration in the same patch')
    if turn.clear_property_address and turn.property_address is not None:
        raise ValueError('Do not clear address and supply a new address in the same patch')
    if turn.deposit_months is not None and 'deposit_minor' in turn.terms:
        raise ValueError('Use one deposit representation: a full amount or a monthly multiplier')
    if turn.template!=template:raise ValueError('Do not change the selected template')
    if template in ('sale','service') and turn.amount_kind is None:
        price_touched='amount_minor' in turn.terms or 'amount_minor' in turn.cleared_fields or turn.question_field=='amount_minor' or any(c.path=='/terms/amount_minor' for c in turn.conflicting_fields)
        if price_touched:
            raise ValueError('For a new/changed/ambiguous price return amount_kind: total for a full price, unit_rate for a rate per unit, unknown if no full price is agreed. Do not store a unit rate as amount_minor.')
        # A non-price turn may leave the already agreed price classification
        # untouched. Never discard an unrelated, valid answer just for that.
        turn=turn.model_copy(update={'amount_kind':'total' if payload['draft']['terms'].get('amount_minor') else 'unknown'})
    validate_terms(template,turn.terms,partial=True)
    known=set(TERMS[template].model_fields)
    clears=set(turn.cleared_fields)
    if clears-known or clears&set(turn.terms):raise ValueError('Clear only known fields without a simultaneous replacement')
    previous=payload['draft']['terms']
    terms={**{k:v for k,v in previous.items() if k not in clears},**turn.terms}
    active_key=((payload.get('interview_context') or {}).get('active_question') or {}).get('field')
    protect_start=(template=='rental' and active_key=='ends_at_exclusive' and previous.get('starts_at')
                   and 'starts_at' not in turn.terms)
    if template=='rental' and period_problem(previous):
        # A model's clear operation is not an explicit correction of either endpoint.
        for key in ('starts_at','ends_at_exclusive','handover_deadline_at'):
            if key in previous and key not in turn.terms:
                terms[key]=previous[key]
    if protect_start:
        terms['starts_at']=previous['starts_at']
    conflicts=[item.model_dump() for item in turn.conflicting_fields
               if not (protect_start and item.path=='/terms/starts_at')]
    if any(item['path'] not in {'/terms/'+name for name in known} for item in conflicts):
        raise ValueError('Clarify only a known condition of the selected template')
    paths={item.get('path') for item in conflicts}
    for item in payload['draft'].get('conflicting_fields',[]):
        if item['path'].removeprefix('/terms/') not in set(turn.terms)|clears and item['path'] not in paths:
            conflicts.append(item)
    duration=None if turn.clear_duration else turn.rental_duration_months if turn.rental_duration_months is not None else payload['draft'].get('rental_duration_months')
    if template!='rental' and (duration or turn.deposit_months is not None):raise ValueError('Rental calculations cannot apply to another template')
    if turn.deposit_months is not None:
        if require_money_evidence:
            quote=turn.money_evidence.get('deposit_minor','').strip()
            if not quote or quote not in payload.get('user_message',''):
                raise ValueError('Relative deposit needs money_evidence from the latest user_message; do not recalculate it when discussing another condition')
        if terms.get('monthly_amount_minor'):
            amount=turn.deposit_months*terms['monthly_amount_minor']
            if amount!=amount.to_integral_value():raise ValueError('Relative deposit must resolve to integer kopecks')
            terms['deposit_minor']=int(amount)
        else:terms.pop('deposit_minor',None)
    address=None if turn.clear_property_address else turn.property_address or payload['draft'].get('property_address')
    if template!='rental' and (address or turn.clear_property_address):raise ValueError('Address is only collected for rental')
    forced=None
    if template=='rental':
        zone=ZoneInfo((payload.get('execution_context') or {}).get('timezone','UTC'))
        start=datetime.fromisoformat(terms['starts_at']).astimezone(zone) if terms.get('starts_at') else None
        if 'ends_at_exclusive' in turn.terms and turn.rental_duration_months is None:
            duration=None
        if period_problem(previous) and 'starts_at' in turn.terms and turn.rental_duration_months is None:
            duration=None
        if duration is not None and (not period_problem(terms) or turn.rental_duration_months is not None or ('starts_at' in turn.terms and not period_problem(previous))):
            if not 1<=duration<=12:raise ValueError('This template supports 1–12 full calendar months; ask for a supported duration')
            if start:
                end=add_months(start,duration).astimezone(ZoneInfo('UTC')).isoformat().replace('+00:00','Z')
                if 'ends_at_exclusive' in turn.terms and datetime.fromisoformat(turn.terms['ends_at_exclusive'])!=datetime.fromisoformat(end):
                    conflicts=[c for c in conflicts if c['path']!='/terms/ends_at_exclusive']
                    conflicts.append(dict(path='/terms/ends_at_exclusive',message='Дата окончания и длительность расходятся. Уточните, что сохраняем.'))
                else:terms['ends_at_exclusive']=end
            else:terms.pop('ends_at_exclusive',None)
        selection=period_selection(source) if period_problem(previous) else None
        conflicts, active_field, forced = period_state(terms, conflicts, selection)
        if not forced:
            conflicts=[c for c in conflicts if not (c['path']=='/terms/handover_deadline_at' and c['message'].startswith('Прежний срок передачи ключей вне периода'))]
        if not forced and all(terms.get(k) for k in ('starts_at','ends_at_exclusive','handover_deadline_at')):
            begin,end,handover=(datetime.fromisoformat(terms[k]) for k in ('starts_at','ends_at_exclusive','handover_deadline_at'))
            if not begin<handover<end:
                conflicts=[c for c in conflicts if c['path']!='/terms/handover_deadline_at']
                if ('handover_deadline_at' not in turn.terms
                        and any(terms.get(k) != previous.get(k) for k in ('starts_at', 'ends_at_exclusive'))):
                    # Only invalidate an inherited deadline after a valid period change.
                    terms.pop('handover_deadline_at')
                forced='Прежний срок передачи ключей вне периода аренды. До какой даты и времени подтвердить получение ключей?'
                active_field='handover_deadline_at'
                conflicts.append(dict(path='/terms/handover_deadline_at',message=forced))
    if template in ('sale','service') and turn.amount_kind in ('unit_rate','unknown'):
        if 'amount_minor' not in clears and previous.get('amount_minor') and not any(c.get('path')=='/terms/amount_minor' for c in conflicts):
            terms['amount_minor']=previous['amount_minor']
            conflicts.append(dict(path='/terms/amount_minor',message='Полная стоимость требует уточнения; прежняя сумма не заменена предположением.'))
        elif not any(c.get('path')=='/terms/amount_minor' for c in conflicts):terms.pop('amount_minor',None)
    if template in ('sale','service') and turn.amount_kind=='unit_rate':
        forced='Сейчас указана ставка за единицу. Какова согласованная полная стоимость всей работы или покупки в рублях?'
        active_field='amount_minor'
    # Asking to clarify an existing, unchanged value is an explicit uncertainty signal.
    # The agent need not duplicate that signal in a second metadata list.
    changed=set(turn.terms)|clears
    if turn.deposit_months is not None:changed.add('deposit_minor')
    if duration and terms.get('starts_at'):
        changed.add('ends_at_exclusive')
        if turn.rental_duration_months and not forced and 'ends_at_exclusive' not in turn.terms:
            conflicts=[c for c in conflicts if c['path']!='/terms/ends_at_exclusive']
    if not forced and not (protect_start and turn.question_field=='starts_at') and turn.explanation_topic is None and turn.response_kind!='explain' and turn.question_field in previous and turn.question_field not in changed and not any(c.get('path')=='/terms/'+turn.question_field for c in conflicts):
        conflicts.append(dict(path='/terms/'+turn.question_field,message='Агент запросил уточнение прежнего значения; оно сохранено до согласования.'))
    if money_blocked and not forced:
        from shared.money_evidence import QUESTION, ambiguous_addon
        forced=QUESTION if ambiguous_addon(source) else "Какую сумму в рублях вы хотите зафиксировать?"
        active_field=money_blocked[0]
    if followup and not forced:
        forced=prompt
        active_field=followup['field']
        money_blocked.append('monthly_amount_minor')
    else:
        followup=None
    for key in money_blocked:
        path='/terms/'+key
        conflicts=[c for c in conflicts if c['path']!=path]
        conflicts.append(dict(path=path,message=forced))
    paths={c.get('path') for c in conflicts}
    absent=[p for p in missing(template,terms) if p not in paths]
    ready=not absent and not conflicts
    message=turn.assistant_message
    if blocked and not forced:
        forced=message
        active_field=sorted(blocked)[0]
    if template=='rental' and not address and ready and turn.question_field!='property_address':
        message='Укажите полный адрес объекта: населённый пункт, улицу, дом и квартиру, если она есть.'
    if not forced and turn.explanation_topic=='handover':
        if template!='rental':raise ValueError('Handover explanation applies to rental only')
        message='Подтверждение делает арендатор — тот, кто снимает квартиру. Когда он получил ключи и может заселяться, он нажимает «Ключи получены, можно заселяться». После этого оплата первого месяца поступит арендодателю. Пока ключи не получены, нажимать кнопку нельзя. Если подтверждение не поступит до согласованного срока, резерв вернётся арендатору. Это одно подтверждение при начале аренды, не ежемесячная процедура.'
        if not terms.get('handover_deadline_at'):message+=' До какой даты и времени арендатор должен получить ключи и подтвердить заселение?'
        if speaker=='payer':
            message=message.replace('Подтверждение делает арендатор — тот, кто снимает квартиру.', 'Вы — арендатор: получение ключей подтверждаете вы.').replace('Когда он получил ключи и может заселяться, он нажимает', 'Когда вы получили ключи и можете заселяться, нажмите').replace('резерв вернётся арендатору', 'резерв вернётся вам')
        if not terms.get('handover_deadline_at'):
            message=message.rsplit(' До какой даты',1)[0]+' '+question_for('handover_deadline_at',template,speaker)
            active_field='handover_deadline_at'
    if (not ready or template=='rental' and not address) and not forced and turn.explanation_topic is None:
        needs={p.removeprefix('/terms/') for p in [*absent,*paths]}
        if template=='rental' and not address:needs.add('property_address')
        # Extraction can fill any number of conditions. Presentation collects
        # exactly one missing condition, even if the model wrote a checklist.
        # Keep targeted explanations/clarifications instead of discarding them.
        if turn.response_kind=='collect' or (turn.response_kind!='explain' and turn.question_field not in needs):
            priority=['subject','property_address','starts_at','ends_at_exclusive',*TERMS[template].model_fields] if template=='rental' else ['subject','amount_minor',*TERMS[template].model_fields]
            key=conflicts[0]['path'].removeprefix('/terms/') if conflicts else next(key for key in priority if key in needs)
            message=question_for(key,template,speaker)
            # Keep one relevant natural clarification instead of forcing a script.
            if (template=='rental' and key==turn.question_field and key=='subject'
                    and not conflicts and turn.assistant_message.count('?')==1
                    and turn.assistant_message.endswith('?') and len(turn.assistant_message)<180):
                message=turn.assistant_message
            active_field=key
            if key=='late_policy_preset' and speaker:
                from .interview_context import late_policy_question
                q,message=late_policy_question({'none':'без пени','standard':'3 дня без пени, затем 0,1% в день, максимум 10% платежа'})
                active_choices=q.choices
        elif turn.question_field in needs:
            active_field=turn.question_field
    elif ready and not forced and turn.explanation_topic is None and turn.response_kind=='collect':
        message='Все обязательные условия собраны. Проверьте сводку и выберите участника сделки.'
    result=dict(property_address=address,template=template,terms=terms,conflicting_fields=conflicts,missing_fields=absent,ready_for_generation=ready,assistant_message=guard_message(forced or message,terms),rental_duration_months=duration)
    if include_question:
        result['_active_question']=followup or ({'field':active_field,'choices':active_choices,'local_date':None} if active_field else None)
    return result
