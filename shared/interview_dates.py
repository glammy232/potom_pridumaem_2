"""Keep rental dates grounded in user input; derive only an agreed duration."""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from shared.models.ai import missing
from shared.models.contracts import add_months

WORDS = {'один':1, 'одного':1, 'одну':1, 'два':2, 'двух':2, 'три':3, 'трех':3,
         'четыре':4, 'четырех':4, 'пять':5, 'пяти':5, 'шесть':6, 'шести':6,
         'семь':7, 'семи':7, 'восемь':8, 'восьми':8, 'девять':9, 'девяти':9,
         'десять':10, 'десяти':10, 'одиннадцать':11, 'двенадцать':12}
DATE = re.compile(r'\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{4}|\d{1,2}\s+(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр)\w*\s+\d{4}|сегодня|завтра', re.I)


def duration_months(history):
    duration = None
    pattern = r'(?<!\w)(\d+|' + '|'.join(WORDS) + r')\s*месяц\w*'
    for message in history:
        if message.role != 'user':
            continue
        text = message.content.casefold().replace('ё', 'е')
        matches = list(re.finditer(pattern, text))
        if matches:
            token = matches[-1][1]
            duration = int(token) if token.isdigit() else WORDS[token]
        elif re.search(r'(?:на|сроком)\s+(?:один\s+)?месяц\b', text):
            duration = 1
        elif re.search(r'на\s+полгода\b', text):
            duration = 6
        elif re.search(r'на\s+(?:один\s+)?год\b', text):
            duration = 12
    return duration


def ground_rental_dates(value, history, previous, timezone='UTC'):
    if value['template'] != 'rental':
        return value
    terms = dict(value['terms'])
    user_text = history[-1].content
    previous_question = next((m.content.casefold() for m in reversed(history[:-1]) if m.role == 'assistant'), '')
    dated = bool(DATE.search(user_text))
    # Structured DTO examples already carry explicitly supplied dates.
    start_explicit = 'starts_at' in user_text or (dated and (
        bool(re.search(r'\bс\s+\d|начал|начн|старт|сегодня|завтра', user_text, re.I))
        or 'нач' in previous_question or 'старт' in previous_question))
    end_explicit = 'ends_at_exclusive' in user_text or (dated and (
        bool(re.search(r'\b(?:по|до)\s+\d|конец|оконч|законч', user_text, re.I))
        or 'последний день' in previous_question or 'конец' in previous_question or 'оконч' in previous_question))
    date_error = False
    if start_explicit and not user_text.lstrip().startswith('{') and not re.search(r'\d{1,2}:\d{2}', user_text):
        months = {'января':1,'февраля':2,'марта':3,'апреля':4,'мая':5,'июня':6,'июля':7,'августа':8,'сентября':9,'октября':10,'ноября':11,'декабря':12}
        named = re.search(r'(\d{1,2})\s+(' + '|'.join(months) + r')\s+(\d{4})', user_text.casefold())
        numeric = re.search(r'(?<!\d)(\d{1,2})[./](\d{1,2})[./](\d{4})(?!\d)', user_text)
        iso = re.search(r'(?<!\d)(\d{4})-(\d{2})-(\d{2})(?![\dT])', user_text)
        parts = (int(named[3]), months[named[2]], int(named[1])) if named else (int(numeric[3]),int(numeric[2]),int(numeric[1])) if numeric else tuple(map(int,iso.groups())) if iso else None
        if parts:
            try:
                start = datetime(*parts, tzinfo=ZoneInfo(timezone))
                terms['starts_at'] = start.astimezone(ZoneInfo('UTC')).isoformat().replace('+00:00','Z')
            except ValueError:
                date_error = True
        # An isolated start edit cannot mutate independently agreed commercial terms.
        if not re.search(r'залог|плат[её]ж|плат[ауые]|цен[ауые]|стоимост|руб|тысяч|предмет|объект|адрес|просроч|пен[ия]', user_text, re.I):
            for key in ('subject','monthly_amount_minor','deposit_minor','payment_day','late_policy_preset'):
                if key in previous:
                    terms[key] = previous[key]
    for key, explicit in [('starts_at', start_explicit), ('ends_at_exclusive', end_explicit)]:
        if not explicit:
            if key in previous:
                terms[key] = previous[key]
            else:
                terms.pop(key, None)
    if 'starts_at' not in terms and 'handover_deadline_at' not in previous and 'handover_deadline_at' not in user_text:
        terms.pop('handover_deadline_at', None)
    duration = duration_months(history)
    conflicts = list(value['conflicting_fields'])
    if duration is not None:
        supplied_end = terms.pop('ends_at_exclusive', None)
        conflicts = [c for c in conflicts if c['path'] != '/terms/ends_at_exclusive']
        if not 1 <= duration <= 12:
            conflicts = [c for c in conflicts if c['path'] != '/terms/starts_at']
            conflicts.append(dict(path='/terms/starts_at', message='Шаблон поддерживает срок от 1 до 12 полных месяцев аренды. Какой срок согласуем?'))
        elif terms.get('starts_at'):
            start = datetime.fromisoformat(terms['starts_at']).astimezone(ZoneInfo(timezone))
            end=add_months(start,duration)
            calculated=end.astimezone(ZoneInfo('UTC')).isoformat().replace('+00:00','Z')
            if end_explicit and supplied_end and datetime.fromisoformat(supplied_end)!=datetime.fromisoformat(calculated):
                terms['ends_at_exclusive']=supplied_end
                conflicts.append(dict(path='/terms/ends_at_exclusive',message=f'Дата окончания расходится со сроком {duration} мес. Сохранить указанную дату или длительность?'))
            else:terms['ends_at_exclusive']=calculated
    # Preserve the independently agreed handover deadline, even if the model
    # silently moved it together with the start. Ask again when it no longer fits.
    if start_explicit and terms.get('starts_at') != previous.get('starts_at') and previous.get('handover_deadline_at') and not re.search(r'передач|handover_deadline_at', user_text, re.I):
        terms['handover_deadline_at'] = previous['handover_deadline_at']
    # A changed start must not be reverted merely to keep an old dependent deadline valid.
    if terms.get('starts_at') and terms.get('ends_at_exclusive') and terms.get('handover_deadline_at'):
        start, end, handover = (datetime.fromisoformat(terms[k]) for k in ('starts_at','ends_at_exclusive','handover_deadline_at'))
        if not start < handover < end:
            terms.pop('handover_deadline_at')
            conflicts = [c for c in conflicts if c['path'] != '/terms/handover_deadline_at']
    if date_error:
        conflicts = [c for c in conflicts if c['path'] != '/terms/starts_at']
        conflicts.append(dict(path='/terms/starts_at',message='Такой календарной даты не существует. Укажите корректную дату начала с годом.'))
    paths = {c['path'] for c in conflicts}
    absent = [p for p in missing('rental', terms) if p not in paths]
    result = {**value, 'terms':terms, 'conflicting_fields':conflicts,
              'missing_fields':absent, 'ready_for_generation':not absent and not conflicts}
    if not conflicts and 'starts_at' not in terms:
        result['assistant_message'] = 'С какой даты начинается аренда? Укажите год и часовой пояс.'
    elif not conflicts and 'ends_at_exclusive' not in terms:
        result['assistant_message'] = 'До какой даты длится аренда? Можно вместо даты указать срок в месяцах.'
    return result
