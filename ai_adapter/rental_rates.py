"""Recognize isolated rental amounts, keeping complex negotiation with the agent."""
from decimal import Decimal
import re

PRICE = r'(?P<n>\d{1,8}(?:[ ]\d{3})*(?:[.,]\d{1,2})?)\s*(?P<scale>[кk]|тыс(?:яч[аиу]?)?\.?)?\s*(?:₽|р\.?|руб(?:лей|ля|ль)?\.?)?'
MONTH = r'(?:(?:в|за|/)\s*)?мес(?:яц)?\.?'
HOUR = r'(?:в|за|/)\s*(?:час|ч)\.?'
UNSUPPORTED = 'Этот шаблон рассчитан на аренду от 1 до 12 полных месяцев. Почасовую аренду оформить здесь нельзя. Хотите обсудить помесячную аренду?'
LIMIT = 1_000_000_000


def minor(m):
    amount = Decimal(m['n'].replace(' ','').replace(',','.')) * (100000 if m['scale'] else 100)
    return int(amount) if 0 < amount <= LIMIT else None


def rub(value):
    return f'{Decimal(value)/100:,.2f}'.replace(',', ' ').replace('.', ',').removesuffix(',00')+' ₽'


def rate_turn(text, active):
    text = ' '.join(text.lower().replace('ё','е').split()).rstrip('!.')
    field = active.get('field')
    if re.search(r'(?:^|\b(?:на|сроком на)\s+)(?:\d+|один|два|три|четыре|пять)\s*(?:час(?:а|ов)?|ч)\b(?!\s*(?:(?:в|за|/)\s*)?мес)', text):
        return None, UNSUPPORTED, {'field':'rental_scope'}
    if field=='rental_scope' and text in ('нет','не хочу','нет спасибо','отмена'):
        return None,'Почасовые условия не перенесены. Можно оставить черновик или выбрать другой формат сделки.',{'field':'rental_scope'}
    if field=='rental_scope' and text in ('да','согласен','давай','да, помесячно','помесячно'):
        return None,'Какой платёж в месяц согласовали?',{'field':'monthly_amount_minor'}
    if field in ('monthly_quote','monthly_hours'):
        unit=active.get('rate_minor')
        hours=active.get('hours') if field=='monthly_quote' else 1
        if type(unit) is not int or type(hours) is not int or not (1<=hours<=999 and 0<unit*hours<=LIMIT):
            return None,'Уточните ставку за час в рублях.',{'field':'hourly_rate'}
    if field=='monthly_quote' and text in ('да','подтверждаю','согласен','верно','давай','ок'):
        return active['rate_minor']*active['hours'], None, None
    if field in ('hourly_rate','monthly_quote','monthly_hours') and text in ('нет','отмена','не согласен'):
        return None,'Расчёт отменён. Какой платёж в месяц согласовали?',{'field':'monthly_amount_minor'}
    if field=='rental_scope':
        return None, 'Для смены формата подтвердите помесячную аренду. Перейти к ней?', {'field':'rental_scope'}
    price = re.fullmatch(r'(?:аренда |плата |цена |по )?'+PRICE+r'\s*(?P<month>'+MONTH+r')?',text)
    if price and (price['month'] or field=='monthly_amount_minor'):
        value = minor(price)
        if value:
            return value, None, None
    quote = re.fullmatch(r'(?:по |ставка )?'+PRICE+r'\s*'+HOUR+r'(?:[, ]+?(\d{1,3})\s*(?:час(?:а|ов)?|ч)\s*'+MONTH+r')?',text)
    if quote:
        rate, hours = minor(quote), quote[3]
    elif field in ('monthly_hours','monthly_quote'):
        count = re.fullmatch(r'(\d{1,3})(?:\s*(?:час(?:а|ов)?|ч)(?:\s*'+MONTH+r')?)?',text)
        if not count:
            return None,'Укажите число часов в месяц или напишите «отмена».',{'field':'monthly_hours','rate_minor':active['rate_minor']}
        rate, hours = active['rate_minor'], count[1]
    elif re.search(r'(?:\d|₽|руб\w*)\s*(?:в|за|/)\s*(?:час|ч)\b', text):
        return None,'Для расчёта месячной платы уточните ставку за один час в рублях.',{'field':'hourly_rate'}
    elif field=='hourly_rate' and price:
        rate, hours = minor(price), None
    else:
        return
    if not rate:
        return None,'Уточните ставку за час в рублях.',{'field':'hourly_rate'}
    if hours and int(hours)*rate>LIMIT:
        return None,'Сумма превышает 10 000 000 ₽. Уточните число часов или напишите «отмена».',{'field':'monthly_hours','rate_minor':rate}
    if not hours or int(hours)==0:
        return None,'Сколько оплачиваемых часов в месяц вы согласовали для фиксированного платежа?',{'field':'monthly_hours','rate_minor':rate}
    hours=int(hours)
    return None,f'{rub(rate)} × {hours} ч = {rub(rate*hours)} в месяц. Сохранить фиксированный ежемесячный платёж?',{'field':'monthly_quote','rate_minor':rate,'hours':hours}
