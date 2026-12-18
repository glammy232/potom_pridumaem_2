"""Render a critic's finding without free-form changes to source meaning.

This does not detect issues, choose values, or decide accept/reject. It only
renders model-selected evidence and the actual field, with fixed money rules.
No corpus IDs or expected outcomes are available to this module.
"""
import json


def render_question(issue, source_spans, contract):
    selected=[s for s in source_spans if s['id'] in issue['source_span_ids']]
    if len(selected)!=len(issue['source_span_ids']):
        raise ValueError('missing evidence span')
    quote=' '.join(s['text'].strip() for s in selected)
    field=issue['field']
    prefix=f'В исходном запросе: «{quote}». '
    if issue.get('missing_parts'):
        names={'year':'год','timezone':'часовой пояс','time':'точное время'}
        parts=' и '.join(names[p] for p in dict.fromkeys(issue['missing_parts']))
        return prefix+f'Уточните {parts} для этого срока?'
    if field=='rules.release':
        return prefix+'Поддерживается выплата после приёмки результата. Как изменить условие передачи результата, сохранив этот порядок?'
    if field.startswith('rules.'):
        return prefix+'Бессрочная блокировка не поддерживается: сохраняется выход через выплату после приёмки или возврат. Как изменить противоречащее этому условие либо отказаться от договора?'
    value=contract['dsl']['terms'][field]
    displayed='; '.join(value) if isinstance(value,list) else str(value)
    if field.endswith('_minor'):
        displayed=f'{value} копеек'
    return prefix+f'В черновике: «{displayed}». Какое непротиворечивое условие зафиксировать в договоре?'
