"""Validated human changes; the model never approves these values."""
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from shared.models.contracts import Model,TERMS,add_months
from shared.models.ai import validate_terms,missing
from pydantic import Field,ValidationError


def edit_error_message(error):
    """Never expose a validation dump, input values or documentation URLs."""
    if isinstance(error,ValidationError):
        return 'Не удалось сохранить условия. Проверьте суммы, даты и обязательные поля.'
    if isinstance(error,KeyError):
        return 'Не удалось сохранить условия. Проверьте выбранный часовой пояс и заполненные поля.'
    message=str(error)
    if 'INVALID_SCHEDULE' in message:
        if 'full rental months' in message:
            return 'Срок аренды должен составлять целое число месяцев от даты начала. Уточните дату окончания или срок аренды.'
        if '1–12 months' in message:
            return 'Срок аренды должен составлять от 1 до 12 месяцев. Проверьте даты и годы начала и окончания.'
        if 'handover must precede' in message:
            return 'Срок подтверждения получения ключей должен быть раньше следующего ежемесячного платежа или окончания аренды. Уточните срок передачи ключей.'
        if 'initial time must precede' in message:
            return 'Срок подтверждения уже наступил по времени эмулятора. Укажите более позднюю дату в интервью.'
        return 'Сроки договора несовместимы. Проверьте начало, передачу ключей и окончание аренды.'
    return message


def check_rental_order(terms,zone):
    def date(key):return datetime.fromisoformat(terms[key]) if terms.get(key) else None
    def display(value):return value.astimezone(zone).strftime('%d.%m.%Y %H:%M')+' ('+str(zone)+')'
    start,handover,end=(date(k) for k in ('starts_at','handover_deadline_at','ends_at_exclusive'))
    if start and end and end<=start:
        raise ValueError(f'Окончание аренды ({display(end)}) должно быть позже начала ({display(start)}). Уточните дату начала или окончания.')
    if start and handover and handover<=start:
        raise ValueError(f'Срок подтверждения получения ключей ({display(handover)}) должен быть позже начала аренды ({display(start)}). Уточните срок передачи ключей.')
    if end and handover and handover>=end:
        raise ValueError(f'Срок подтверждения получения ключей ({display(handover)}) должен быть раньше окончания аренды ({display(end)}). Уточните срок передачи ключей или окончание аренды.')

class EditTermsRequest(Model):
    expected_version:int=Field(ge=1)
    expected_updated_at:str
    terms:dict=Field(default_factory=dict)
    local_dates:dict[str,str|None]=Field(default_factory=dict)
    rental_last_day:str|None=None
    timezone:str
    property_address:str|None=None

def local_timestamp(value,zone):
    parsed=datetime.fromisoformat(value)
    if parsed.tzinfo is not None or parsed.microsecond:raise ValueError('Укажите местное время без UTC-смещения, с точностью до секунды')
    aware=parsed.replace(tzinfo=zone)
    if aware.astimezone(ZoneInfo('UTC')).astimezone(zone).replace(tzinfo=None)!=parsed:raise ValueError('Такого местного времени не существует')
    if aware.utcoffset()!=parsed.replace(tzinfo=zone,fold=1).utcoffset():raise ValueError('Неоднозначное местное время: выберите другое время')
    return aware.astimezone(ZoneInfo('UTC')).isoformat().replace('+00:00','Z')

def edited_values(d,body,clock):
    zone=ZoneInfo(body.timezone)
    allowed=set(TERMS[d['template']].model_fields)
    if set(body.terms)-allowed or set(body.local_dates)-allowed:raise ValueError('Неизвестное поле условий')
    dates={k for k in allowed if k.endswith('_at') or k=='ends_at_exclusive'}
    if set(body.terms)&dates or set(body.local_dates)-dates:raise ValueError('Для дат используйте местное календарное время')
    terms=dict(d['terms'])
    for key,value in body.terms.items():
        if value is None:terms.pop(key,None)
        else:terms[key]=value
    for key,value in body.local_dates.items():
        if value is None or value=='':terms.pop(key,None)
        else:terms[key]=local_timestamp(value,zone)
    if body.rental_last_day is not None:
        if d['template']!='rental':raise ValueError('Окончание аренды допустимо только для аренды')
        if 'ends_at_exclusive' in body.local_dates:raise ValueError('Передайте один вариант окончания аренды')
        if body.rental_last_day:
            day=datetime.strptime(body.rental_last_day,'%Y-%m-%d')+timedelta(days=1)
            terms['ends_at_exclusive']=local_timestamp(day.isoformat(),zone)
        else:terms.pop('ends_at_exclusive',None)
    validate_terms(d['template'],terms,partial=True)
    if d['template']=='rental':check_rental_order(terms,zone)
    if not missing(d['template'],terms):
        from types import SimpleNamespace
        from shared.models.contracts import materialize,ExecutionContext
        validated=TERMS[d['template']].model_validate(terms)
        try:
            materialize(SimpleNamespace(template=d['template'],terms=validated),ExecutionContext(initial_time=terms.get('starts_at',clock),timezone=body.timezone))
        except ValueError as exc:
            if d['template']=='rental' and 'full rental months' in str(exc):
                begin=datetime.fromisoformat(terms['starts_at']).astimezone(zone)
                end=datetime.fromisoformat(terms['ends_at_exclusive']).astimezone(zone)
                count=(end.year-begin.year)*12+end.month-begin.month
                if 1<=count<=12:
                    expected=add_months(begin,count).strftime('%d.%m.%Y %H:%M')
                    raise ValueError(f'Срок аренды должен составлять целое число месяцев от даты начала. Для срока {count} мес. окончание — {expected} ({zone}). Уточните окончание или срок аренды.') from None
            raise
    from .interview import time_conflicts
    issues=time_conflicts(d['template'],terms,clock)
    if issues:raise ValueError(issues[0]['message'])
    address=body.property_address.strip() if body.property_address is not None else d.get('property_address')
    if address and (d['template']!='rental' or not 5<=len(address)<=500):raise ValueError('Проверьте адрес объекта аренды')
    return terms,address
