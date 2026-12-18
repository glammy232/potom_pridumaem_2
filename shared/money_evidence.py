"""Reject invented numeric prices without assigning a cash value to words/slang."""
import re
from decimal import Decimal

_AMOUNT = re.compile(r'(?<![\w])(?P<number>(?:[1-9]\d{0,2}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d{1,2})?))\s*(?P<unit>миллион\w*|млн\.?|лям\w*|тысяч\w*|тыс\.?|[кk]|руб\w*|₽)?(?![\w])',re.I)
_UNITS = re.compile(r'^(?:миллион\w*|млн|лям\w*|тысяч\w*|тыс|руб\w*|[кk])$',re.I)
QUESTION = 'Не буду переводить непонятное дополнительное условие в деньги. Какова согласованная денежная цена сделки в рублях без дополнительных услуг или обмена?'


def ambiguous_addon(text):
    # Explicit timezone offsets are not a noncash part of the price.
    text=re.sub(r'\b(?:мск|msk|utc|gmt)\s*[+−-]\s*\d{1,2}(?::[0-5]\d)?\b',' ',text,flags=re.I)
    text=re.sub(r'(?<![\w])\+\s*\d{1,2}\s*(?:к\s+)?(?:мск|москве|московскому\s+времени)\b',' ',text,flags=re.I)
    # A nonnumeric addend is not a million, a discount or an implied payment.
    left=re.search(r'\b([а-яa-z][\w-]*)\s*\+\s*\d',text,re.I)
    right=re.search(r'\d\s*(?:[кk]|тыс\.?|руб\w*|₽)?\s*\+\s*([а-яa-z][\w-]*)\b',text,re.I)
    return any(match and not _UNITS.fullmatch(match[1]) for match in (left,right))


def unsupported_amount(minor,quote,*,source=None):
    if ambiguous_addon(source or quote):return True
    if source:
        # A truncated quote ("200") can lose a multiplier ("200 к месяц").
        # Never combine prices from unrelated clauses.
        simple = re.fullmatch(r'\s*(\d{1,8}(?:[.,]\d{1,2})?)\s*([кk]|тыс\.?)(?:\s*руб(?:лей)?|\s*₽)?(?:\s*(?:в|за|/)?\s*мес(?:яц)?)?\s*[.!]?\s*',source,re.I)
        if simple:
            return Decimal(minor) != Decimal(simple[1].replace(',','.'))*100000
        if quote.strip() and quote not in source:
            return True
    matches=list(_AMOUNT.finditer(quote))
    if not matches:return False  # Written-out amounts still use the semantic interview.
    entries=[]
    for match in matches:
        from shared.chat_money import number_value
        number=number_value(match['number'])
        unit=(match['unit'] or '').lower()
        scale=1_000_000 if unit.startswith(('миллион','млн','лям')) else 1000 if unit in ('к','k') or unit.startswith('тыс') else 1
        entries.append((match.start(),match.end(),number*scale*100))
    for match in re.finditer(r'\b(миллион|лям|тысяча)\b',quote,re.I):
        if not any(start<=match.start()<end for start,end,_ in entries):
            entries.append((match.start(),match.end(),Decimal(100_000_000 if match[1].lower() in ('миллион','лям') else 100_000)))
    entries.sort()
    amounts=[amount for _,_,amount in entries]
    if Decimal(minor) in amounts:return False
    # Only explicit arithmetic between named monetary amounts can support a total.
    for start in range(len(entries)-1):
        total=amounts[start]
        for end in range(start+1,len(entries)):
            separator=quote[entries[end-1][1]:entries[end][0]].strip()
            if separator not in ('+','плюс'):break
            total+=amounts[end]
            if Decimal(minor)==total:return False
    return True
