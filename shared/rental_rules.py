"""Pure checks for a partially specified rental. Never rewrite a date here."""
from datetime import datetime
import re

START = 'starts_at'
END = 'ends_at_exclusive'
KEYS = 'handover_deadline_at'
PERIOD = 'rental_period'
PATHS = {'/terms/'+START, '/terms/'+END}
CHOICE = 'Какую дату исправляем — начало или окончание?'


def period_problem(terms):
    if not terms.get(START) or not terms.get(END):
        return None
    start, end = [datetime.fromisoformat(terms[k]) for k in (START, END)]
    if end > start:
        return None
    return ('Окончание раньше начала. ' if end < start else 'Окончание совпадает с началом. ') + CHOICE


def period_selection(text):
    text=re.sub(r'^(?:давай |хочу )?(?:изменить|поменять|исправить|исправляем|меняем) ', '', text.lower().strip(' .!'))
    if re.fullmatch(r'(?:1|начало|дату начала|первую)(?: аренды)?', text):
        return START
    if re.fullmatch(r'(?:2|конец|окончание|дату окончания|вторую)(?: аренды)?', text):
        return END


def period_state(terms, conflicts, selection=None):
    question = period_problem(terms)
    # Clear only diagnostics produced by this guard after the dates are fixed.
    other = [c for c in conflicts if not (c['path'] in PATHS and CHOICE in c['message'])]
    if not question:
        return other, None, None
    other = [c for c in other if c['path'] not in PATHS]
    both = [dict(path='/terms/'+k, message=question) for k in (START, END)]
    if selection in (START,END):
        question = ('Укажите новую дату и время начала аренды.' if selection == START
                    else 'Укажите новую дату и время окончания аренды.')
    return both + other, selection or PERIOD, question
