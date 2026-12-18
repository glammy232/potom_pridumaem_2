"""Present exactly one next question from validated interview state."""
from datetime import datetime

from shared.interview_questions import QUESTIONS


def unsupported_question(items):
    """Present the model's unresolved condition; never reinterpret or waive it."""
    item=items[0]
    description=(item.get('description','') if isinstance(item,dict) else item.description).rstrip(' .?')
    return f'Нужно уточнить условие: «{description}». Как изменить его для этого договора?'


def build_deal_interview_context(deal: dict) -> dict:
    from ai_adapter.interview_context import build_interview_context,load_question
    from shared.models.contracts import TERMS
    active=None
    if deal.get('active_question_version')==deal['version'] and deal.get('active_question_message_count')==len(deal.get('messages',[])):
        try:
            candidate=load_question(deal.get('active_question'))
            fields={*TERMS[deal['template']].model_fields,*(['property_address'] if deal['template']=='rental' else [])}
            if candidate and candidate.field in fields and (not candidate.choices or set(candidate.choices.values())<={None,'none','standard'}):active=candidate
        except (KeyError,ValueError,TypeError):pass
    role=deal.get('creator_role','payee')
    result=build_interview_context(template=deal['template'],creator_role=role,speaker_role=role,
        active_question=active,timezone_name=deal['timezone'],
        available_late_policies={'none':'без пени','standard':'3 дня без пени, затем 0,1% в день, максимум 10% платежа'})

    raw=deal.get('active_question') or {}
    if (deal['template']=='rental' and deal.get('active_question_version')==deal['version']
            and deal.get('active_question_message_count')==len(deal.get('messages',[]))
            and raw.get('field') in ('rental_period','monthly_quote','monthly_hours','rental_scope','hourly_rate')):
        result['active_question']=raw
    return result


def present_interview(value: dict) -> dict:
    terms = value.get('terms', {})
    conflicts = list(value['conflicting_fields'])
    if value.get('template') == 'rental' and terms.get('starts_at') and terms.get('ends_at_exclusive'):
        start, end = (datetime.fromisoformat(terms[key]) for key in ('starts_at', 'ends_at_exclusive'))
        if end <= start:
            return apply_time_context(value, terms['starts_at'])
        months = (end.year - start.year) * 12 + end.month - start.month
        if not 1 <= months <= 12 and not any(item['path'] == '/terms/starts_at' for item in conflicts):
            conflicts.append({'path':'/terms/starts_at', 'message':'В датах получился период вне допустимых 1–12 месяцев. Уточните год начала аренды'})
            value = {**value, 'conflicting_fields':conflicts, 'ready_for_generation':False}
    if value['ready_for_generation']:
        message = 'Все обязательные условия собраны. Проверьте сводку и выберите участника сделки.'
    elif value['conflicting_fields']:
        conflict = value['conflicting_fields'][0]
        key = conflict['path'].removeprefix('/terms/')
        message = f"В условии есть противоречие: {conflict['message'].split('?')[0].rstrip('. ')}. {QUESTIONS[key]}"
    else:
        dates = [key for key in ('starts_at', 'ends_at_exclusive') if value.get('template') == 'rental' and '/terms/' + key in value['missing_fields']]
        key = dates[0] if dates else value['missing_fields'][0].removeprefix('/terms/')
        message = QUESTIONS[key]
    return {**value, 'assistant_message': message}


TIME_PREFIX = 'Время эмулятора:'


def time_conflicts(template: str, terms: dict, virtual_time: str) -> list[dict]:
    current = datetime.fromisoformat(virtual_time)
    readable = current.strftime('%d.%m.%Y %H:%M UTC')
    if template == 'rental' and terms.get('starts_at') and datetime.fromisoformat(terms['starts_at']) < current:
        return [dict(path='/terms/starts_at', message=f'{TIME_PREFIX} {readable}. Начало аренды уже прошло относительно времени эмулятора. Выберите дату не раньше этого времени. Какую дату начала согласуем?')]
    key = {'sale':'confirmation_deadline_at', 'service':'acceptance_deadline_at'}.get(template)
    if key and terms.get(key) and datetime.fromisoformat(terms[key]) <= current:
        return [dict(path='/terms/' + key, message=f'{TIME_PREFIX} {readable}. Срок подтверждения уже наступил. Какую более позднюю дату и время согласуем?')]
    return []


def apply_time_context(value: dict, virtual_time: str, *, active_question=None) -> dict:
    conflicts = [item for item in value['conflicting_fields'] if not item['message'].startswith(TIME_PREFIX)]
    if value['template']=='rental':
        from shared.rental_rules import period_state
        selected=(active_question or value.get('_active_question') or {}).get('field')
        if selected not in ('starts_at','ends_at_exclusive'):
            selected=None
        conflicts, field, prompt = period_state(value['terms'],conflicts,selected)
        if field:
            from shared.models.ai import missing
            paths={c['path'] for c in conflicts}
            return {**value,'conflicting_fields':conflicts,'ready_for_generation':False,
                    'missing_fields':[k for k in missing('rental',value['terms']) if k not in paths],
                    'assistant_message':prompt}
    for issue in time_conflicts(value['template'], value['terms'], virtual_time):
        conflicts = [item for item in conflicts if item['path'] != issue['path']]
        conflicts.insert(0, issue)
    from shared.models.ai import missing
    paths = {item['path'] for item in conflicts}
    absent = [path for path in missing(value['template'], value['terms']) if path not in paths]
    result = {**value, 'conflicting_fields':conflicts, 'missing_fields':absent, 'ready_for_generation':not absent and not conflicts}
    if conflicts and conflicts[0]['message'].startswith(TIME_PREFIX):
        result['assistant_message'] = conflicts[0]['message']
    return result



def apply_unit_price_guard(value: dict, user_text: str, pending: bool) -> tuple[dict, bool]:
    import re
    if value['template'] not in ('sale', 'service'):
        return value, False
    text = user_text.casefold()
    unit_rate = bool(re.search(r'(?:за\s+(?:квадратн\w*\s+метр\w*|кв\.?\s*(?:метр\w*|м)\b|м[²2]\b|час\w*\b|день\b|штук\w*\b|единиц\w*\b)|/\s*(?:м[²2]\b|час\b|шт\b))', text))
    explicit_total = bool(re.search(r'итог|общая\s+(?:сумма|стоимость)|полная\s+(?:сумма|стоимость)|всего', text))
    amount_answer = bool(re.search(r'\d[\d\s.,]*(?:руб|₽|тыс)', text) or re.fullmatch(r'\s*\d+(?:[.,]\d{1,2})?\s*', text))
    pending = (unit_rate and not explicit_total) or (pending and not explicit_total and not (amount_answer and not unit_rate))
    if pending and value['template'] in ('sale','service'):
        terms = {key:item for key,item in value['terms'].items() if key != 'amount_minor'}
        from shared.models.ai import missing
        conflicts = [item for item in value['conflicting_fields'] if item['path'] != '/terms/amount_minor']
        paths = {item['path'] for item in conflicts}
        return {**value, 'terms':terms, 'ready_for_generation':False, 'conflicting_fields':conflicts,
            'missing_fields':[path for path in missing(value['template'], terms) if path not in paths],
            'assistant_message':'Сейчас указана ставка за единицу. Какова согласованная полная стоимость всей работы или покупки в рублях?'}, True
    return value, pending

RECOVERY_EXAMPLES = {
    'subject':'Предмет сделки — квартира',
    'property_address':'Адрес — г. Екатеринбург, ул. Ленина, д. 10, кв. 5',
    'amount_minor':'Полная стоимость — 45 000 рублей',
    'monthly_amount_minor':'Аренда — 25 000 рублей в месяц',
    'deposit_minor':'Залог — 25 000 рублей',
    'starts_at':'Начало аренды — 10 марта 2027 г.',
    'ends_at_exclusive':'Срок аренды — 6 месяцев',
    'payment_day':'Оплата каждого месяца — 15-го числа',
    'handover_deadline_at':'Ключи нужно получить до 11 марта 2027, 18:00 по Екатеринбургу',
    'late_policy_preset':'Выбираю стандартные правила просрочки',
    'confirmation_deadline_at':'Подтвердить получение до 11 марта 2027, 18:00 UTC',
    'acceptance_deadline_at':'Принять работу до 11 марта 2027, 18:00 UTC',
    'acceptance_criteria':'Принимаем работу, если форма отправляет заявки',
}


def recovery_reply(draft, *, unavailable=False):
    """Offer an optional illustration, never use it as input or change agreed terms."""
    from shared.models.ai import missing
    terms=dict(draft.terms)
    conflicts=[item.model_dump() for item in draft.conflicting_fields]
    paths={item['path'] for item in conflicts}
    absent=[path for path in missing(draft.template,terms) if path not in paths]
    if unavailable:
        message='Сервис помощника сейчас недоступен. Ваше сообщение сохранено, условия не изменены. Попробуйте отправить его ещё раз немного позже.'
    else:
        key=(conflicts[0]['path'] if conflicts else absent[0] if absent else '').removeprefix('/terms/')
        if not key and draft.template=='rental' and not draft.property_address:key='property_address'
        example=RECOVERY_EXAMPLES.get(key,'Измени стоимость на 45 000 рублей')
        message=f'Не удалось разобрать сообщение; условия не изменены. Можно ответить своими словами, например: «{example}». Это только пример.'
    return dict(template=draft.template,terms=terms,conflicting_fields=conflicts,missing_fields=absent,ready_for_generation=False,assistant_message=message,property_address=draft.property_address,rental_duration_months=draft.rental_duration_months,interview_recovery='unavailable' if unavailable else 'unparsed')
