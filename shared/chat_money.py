"""Russian price notation at chat boundaries. DSL amounts remain integer kopecks."""
import re
from decimal import Decimal

NUMBER = re.compile(
    r'(?<![\w])(?P<number>(?:[1-9]\d{0,2}(?:\.\d{3})+(?:,\d{1,2})?|'
    r'\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d{1,2})?))'
    r'\s*(?P<unit>тысяч(?:и|у)?|тыс\.?|[кk]|руб(?:лей|ля|ль)?\.?|₽)?(?![\w])', re.I)


def number_value(token):
    token = re.sub(r'[ \u00a0\u202f]', '', token)
    if re.fullmatch(r'[1-9]\d{0,2}(?:\.\d{3})+(?:,\d{1,2})?', token):
        token = token.replace('.', '')
    return Decimal(token.replace(',', '.'))


def guard_message(text, terms):
    """Correct an exact minor-unit echo only in a price context."""
    amounts = {v for k,v in terms.items() if k.endswith('_minor') and type(v) is int and v > 0}
    def replace(m):
        unit = (m['unit'] or '').lower()
        if unit and not (unit.startswith('руб') or unit == '₽'):
            return m[0]
        if not unit and not re.search(r'(?:цен[ауые]|стоимость|сумм[ауые]|залог|плат[её]ж|оплат[ауые]|за)\s*[:=—-]?\s*$', text[:m.start()], re.I):
            return m[0]
        value = number_value(m['number'])
        if value not in amounts or value * 100 in amounts:
            return m[0]
        rub = format(value / 100, ',.2f').replace(',', ' ').replace('.', ',').removesuffix(',00')
        return rub + ' ₽' + (m[0][len(m['number']):] if not unit else '')
    return NUMBER.sub(replace, text)
