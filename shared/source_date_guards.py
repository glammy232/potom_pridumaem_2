"""Conservative checks against impossible source dates and negated deadlines."""
import re
from datetime import date

MONTHS={'января':1,'февраля':2,'марта':3,'апреля':4,'мая':5,'июня':6,'июля':7,'августа':8,'сентября':9,'октября':10,'ноября':11,'декабря':12}

def invalid_calendar_date(text):
    found=[]
    for m in re.finditer(r'\b(\d{1,2})\s+('+ '|'.join(MONTHS)+r')\s+(\d{4})\b',text.lower()):
        found.append((int(m[3]),MONTHS[m[2]],int(m[1])))
    for m in re.finditer(r'\b(\d{4})-(\d{2})-(\d{2})\b',text):found.append(tuple(map(int,m.groups())))
    for m in re.finditer(r'\b(\d{1,2})[./](\d{1,2})[./](\d{4})\b',text):found.append((int(m[3]),int(m[2]),int(m[1])))
    for values in found:
        try:date(*values)
        except ValueError:return True
    return False

def denies_confirmation_deadline(text):
    text=text.lower().replace('ё','е')
    return bool(re.search(r'(?:не\s+(?:является\s+)?срок\w*\s+(?:для\s+)?подтверждени|срок\w*\s+(?:для\s+)?подтверждени[^.!?]{0,80}(?:не\s+согласован|не\s+определен|отменен)|(?:старый|прежний)\s+(?:срок|дедлайн)[^.!?]{0,50}отмен)',text))
