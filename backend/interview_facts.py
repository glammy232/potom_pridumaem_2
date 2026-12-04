"""Preserve collected terms and ground unambiguous rental facts in user text."""
import re
from shared.models.ai import missing


def ground_interview_facts(value, history, previous):
    terms = {**previous, **value['terms']}
    conflicts = list(value['conflicting_fields'])
    if value['template'] == 'rental':
        users = [m.content for m in history if m.role == 'user']
        text = '\n'.join(users).casefold().replace('ё','е')
        if not terms.get('subject'):
            # Keep the user's object word verbatim; do not invent an address or attributes.
            for message in reversed(users):
                found = re.search(r'\b(?:квартир[ауые]|комнат[ауые]|дом|офис|гараж|помещени[ея])\b', message, re.I)
                if found and not re.search(r'\bне\s+(?:квартир|комнат|дом|офис|гараж|помещени)', message, re.I):
                    terms['subject'] = found[0][0].upper() + found[0][1:]
                    break
        # Automatic payments do not imply a calendar day. A bare answer is accepted
        # only in response to the application's payment-day question.
        explicit_day = 'payment_day' in text or bool(re.search(r'каждого\s+\d{1,2}(?:-?го|\s*числа)|(?:оплата|платеж|платить|платежи)\s+(?:до\s+)?\d{1,2}(?:-?го|\s*числа)', text)) or bool(re.search(r'(?:кажд(?:ого|ый)\s+месяц\w*\s+|плат[еи]ж\w*\s+(?:кажд\w*\s+)?|оплат\w*\s+)(?:до\s+|по\s+)?\d{1,2}(?:-?го|\s*числа)|\d{1,2}-?го\s+(?:числа|кажд)', text))
        for before, after in zip(history, history[1:]):
            if before.role == 'assistant' and after.role == 'user' and ('какого числа' in before.content.casefold() or 'день платежа' in before.content.casefold()):
                if re.fullmatch(r'\s*\d{1,2}(?:-?го|\s*числа)?[.!]?\s*', after.content):
                    explicit_day = True
        if not explicit_day:
            terms.pop('payment_day', None)
        # Resolve relative deposit answers only in the deposit context.
        relative_deposit = None
        last_question = ''
        for message in history:
            if message.role == 'assistant':
                last_question = message.content.casefold()
                continue
            reply = message.content.casefold().replace('ё','е')
            if reply.lstrip().startswith('{'):
                continue
            deposit_context = 'залог' in reply or 'залог' in last_question
            if not deposit_context:
                continue
            if re.search(r'без\s+залога|залог\w*\s+(?:не\s+нужен|нет|0\b)|^\s*0\s*$', reply):
                relative_deposit = 0
            else:
                count = re.search(r'\b(один|одного|одна|одной|два|двух|две|2|1)\s+(?:(?:месячн|ежемесячн)\w*\s+)?(?:плат[её]ж\w*|месяц\w*|оплат\w*)\b', reply)
                if count:
                    multiple = 2 if count[1] in ('два','двух','две','2') else 1
                    relative_deposit = multiple * terms['monthly_amount_minor'] if terms.get('monthly_amount_minor') else None
                elif re.search(r'\bмесячн\w*\s+(?:оплат|платеж|аренд)', reply):
                    relative_deposit = terms.get('monthly_amount_minor')
                elif re.search(r'\d|руб|тысяч', reply):
                    # A later explicit amount supersedes the earlier relative answer;
                    # its extraction remains the interviewer's responsibility.
                    relative_deposit = None
        if relative_deposit is not None:
            terms['deposit_minor'] = relative_deposit
            conflicts = [c for c in conflicts if c['path'] != '/terms/deposit_minor']

    paths = {c['path'] for c in conflicts}
    absent = [p for p in missing(value['template'], terms) if p not in paths]
    return {**value, 'terms':terms, 'missing_fields':absent,
            'ready_for_generation':not absent and not conflicts}
