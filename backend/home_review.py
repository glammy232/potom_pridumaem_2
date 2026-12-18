"""Home-only semantic review. Formal execution and public chat stay unchanged."""
import asyncio
from copy import deepcopy
import json
import logging
from pathlib import Path
import re
from typing import Literal
from pydantic import Field, model_validator
from shared.models.contracts import Model, TERMS, RULES, Party, ExecutionContext, build_snapshot, canonical_hash
from shared.chat_money import NUMBER, number_value
from ai_adapter.adapter import interview_json
from .domain.verifier import verify_contract
from .home_review_questions import render_question
from shared.models.verification import AnalysisLimits

VERSION='home-grounded-v6'
ERROR='Не удалось проверить соответствие исходному запросу. Черновик сохранён. Повторите отправку, чтобы проверить условия ещё раз.'


class Source(Model):
    id:str=Field(min_length=1,max_length=200)
    author:str=Field(min_length=1,max_length=128)
    content:str=Field(min_length=1,max_length=2000)


class ProposalInput(Model):
    template:Literal['sale','service','rental']
    terms:dict
    messages:list[Source]=Field(min_length=1,max_length=40)

    @model_validator(mode='after')
    def unique(self):
        if len({s.id for s in self.messages})!=len(self.messages) or len({s.author for s in self.messages})!=1:
            raise ValueError('invalid private sources')
        return self


class Issue(Model):
    field:str
    reason:Literal['missing','mismatch']
    message_ids:list[str]=Field(min_length=1)
    source_span_ids:list[str]=Field(min_length=1)
    question:str=Field(min_length=1,max_length=400,pattern=r'^[^?\n]+\?$')
    missing_parts:list[Literal['year','timezone','time']]=Field(default_factory=list,max_length=3)


class Review(Model):
    issue:Issue|None


def required(d):
    return bool(d.get('home_review_required') and not d.get('marketplace_conversation_id'))


def append_source(d,id,text):
    sources=d.setdefault('home_request_sources',[])
    if any(s['id']==id+':0' for s in sources):
        return
    for i in range(0,len(text),2000):
        sources.append(dict(id=id+':'+str(i),author=d['creator_id'],content=text[i:i+2000]))


def initialize(d,enabled):
    if not enabled or d.get('marketplace_conversation_id'):
        return
    d['home_review_required']=True
    d['home_request_sources']=[]
    d['home_review']=dict(status='unreviewed')
    append_source(d,d['deal_id']+':'+str(d['version'])+':description',d['description'])


def binding(d,initial_time):
    return canonical_hash(dict(reviewer=VERSION,analysis_limits=AnalysisLimits().model_dump(),version=d['version'],template=d['template'],terms=d['terms'],
        address=d.get('property_address'),duration=d.get('rental_duration_months'),timezone=d['timezone'],
        sources=d.get('home_request_sources'),description=d['description'],
        initial_time=d['terms'].get('starts_at',initial_time)))


def current(d,initial_time,confirmed_amounts=None):
    if not required(d) or d.get('contract'):
        return True
    review=d.get('home_review') or {}
    return (review.get('status')=='passed' and review.get('binding')==binding(d,initial_time)
        and (confirmed_amounts is None or all(d['terms'].get(k)==v for k,v in confirmed_amounts.items())))


def spans(dialogue):
    result=[]
    for m in dialogue.messages:
        for i,match in enumerate(re.finditer(r'[^.!?]+[.!?]?',m.content)):
            if match.group().strip():
                result.append(dict(id=f'{m.id}:span:{i}',message_id=m.id,start=match.start(),end=match.end(),text=match.group()))
    return result


def validate(raw,dialogue,fields,fragments):
    result=Review.model_validate(interview_json(raw))
    issue=result.issue
    if issue is None:return result
    by_id={s['id']:s for s in fragments}
    if issue.field not in fields:raise ValueError('invalid issue field')
    if issue.missing_parts and not (issue.field.endswith('_at') or issue.field=='ends_at_exclusive'):raise ValueError('date parts require a date field')
    if [m.id for m in dialogue.messages if m.id in issue.message_ids]!=issue.message_ids:raise ValueError('invalid evidence messages')
    if len(set(issue.source_span_ids))!=len(issue.source_span_ids):raise ValueError('duplicate evidence')
    if any(s not in by_id or by_id[s]['message_id'] not in issue.message_ids for s in issue.source_span_ids):raise ValueError('invalid evidence spans')
    return result


def numeric_equalities(dialogue):
    """Own exact arithmetic, never infer price agreement or a total from a rate."""
    if dialogue.template not in ('sale','service'):return {}
    values=[]
    for m in dialogue.messages:
        if re.search(r'(?:за\s+(?:час\w*|день|штук\w*|единиц\w*|квадратн\w*\s+метр\w*|кв\.?\s*(?:метр\w*|м)\b|м[²2])|/\s*(?:час|шт|м[²2])|(?:в|за)\s+(?:месяц|недел\w*|год|сутки)|[€$]|\b(?:евро|доллар\w*))',m.content,re.I):return {}
        for n in NUMBER.finditer(m.content):
            if n['unit']:
                prefix=m.content[max(0,n.start()-50):n.start()]
                suffix=m.content[n.end():n.end()+50]
                if (re.search(r'\bне(?:\s+\w+){0,3}\s*$',prefix,re.I)
                        or re.search(r'^\s*[,—-]?\s*не\s+(?:подход|устраив|соглас)',suffix,re.I)):return {}
                scale=100000 if n['unit'].lower().startswith(('тыс','к','k')) else 100
                values.append(int(number_value(n['number'])*scale))
    amount=dialogue.terms.get('amount_minor')
    return {'amount_minor':amount} if values and set(values)=={amount} else {}


def rubles(value):return str(value//100)+'.'+str(value%100).zfill(2)


def money_view(value):
    """Lossless display projection; never used to store or execute a contract."""
    if isinstance(value,list):return [money_view(v) for v in value]
    if isinstance(value,dict):
        return {(k.removesuffix('_minor')+'_rub' if k.endswith('_minor') and type(v) is int else k):
            rubles(v) if k.endswith('_minor') and type(v) is int else money_view(v) for k,v in value.items()}
    return value


async def review_model(dialogue,transport,contract,verification):
    fields=list(TERMS[dialogue.template].model_fields)+['rules.'+k for k in RULES[dialogue.template]]
    offered=numeric_equalities(dialogue)
    fields=[f for f in fields if f not in offered]
    fragments=spans(dialogue)
    message_alias={m.id:'m'+str(i+1) for i,m in enumerate(dialogue.messages)}
    span_alias={s['id']:'s'+str(i+1) for i,s in enumerate(fragments)}
    messages_back={v:k for k,v in message_alias.items()}
    spans_back={v:k for k,v in span_alias.items()}
    schema=Review.model_json_schema()
    schema['$defs']['Issue']['properties']['field']['enum']=fields
    schema['$defs']['Issue']['properties']['source_span_ids']['items']['enum']=list(spans_back)
    schema['$defs']['Issue']['properties']['message_ids']['items']['enum']=list(messages_back)
    prompt=Path(__file__).with_name('prompts').joinpath('home_proposal_review.system.md').read_text()
    prompt=prompt.replace('source_quote должен быть точной непустой подстрокой одной из этих реплик и подтверждать причину вопроса.',
        'source_span_ids содержит ID переданных source_spans, подтверждающих замечание. Выбирай точные готовые фрагменты, не переписывай их.')
    prompt=prompt.replace('Деньги в *_minor — копейки, 100 копеек = 1 рубль.',
        'Во входном представлении деньги показаны только в рублях: *_rub — точные десятичные строки в RUB. Для поля замечания используй исходное backend имя *_minor из схемы ответа. Не умножай входные рубли на 100 и не дели их на 100 при смысловом сравнении.')
    payload=dialogue.model_dump(mode='json')
    payload['messages']=[{**m,'id':message_alias[m['id']],'author':'initiator'} for m in payload['messages']]
    payload['server_context']=dict(scope='home_initiator_proposal',agreement_state='initiator_proposal',
        currency='RUB',minor_units_per_ruble=100,draft_contract=contract,verification=verification,
        source_spans=[{**s,'id':span_alias[s['id']],'message_id':message_alias[s['message_id']]} for s in fragments],
        backend_verified_equalities=[dict(field=k,source_value_minor=offered[k],draft_value_minor=v,equal=True)
            for k,v in dialogue.terms.items() if k.endswith('_minor') and offered.get(k)==v])
    payload['server_context']['backend_owned_equal_fields']=list(offered)
    payload['server_context']['money_display']=dict(unit='RUB',format='exact_decimal_string',
        output_field_aliases={k.removesuffix('_minor')+'_rub':k for k in dialogue.terms if k.endswith('_minor')},
        actual_contract_sha256=canonical_hash(contract))
    payload=money_view(payload)
    def decoded(raw):
        parsed=Review.model_validate(interview_json(raw))
        if parsed.issue:
            try:
                parsed.issue.message_ids=[messages_back[k] for k in parsed.issue.message_ids]
                parsed.issue.source_span_ids=[spans_back[k] for k in parsed.issue.source_span_ids]
            except KeyError:raise ValueError('invalid evidence aliases') from None
        return parsed
    def encoded(result):
        value=result.model_dump(mode='json')
        if value['issue']:
            value['issue']['message_ids']=[message_alias[k] for k in value['issue']['message_ids']]
            value['issue']['source_span_ids']=[span_alias[k] for k in value['issue']['source_span_ids']]
        return value
    repaired=False
    async def call(system):
        nonlocal repaired
        raw=await transport.complete(role='critique',system=system+'\n'+json.dumps(schema,ensure_ascii=False),user=json.dumps(payload,ensure_ascii=False))
        candidate=decoded(raw)
        if candidate.issue and candidate.issue.field in offered and not repaired:
            repaired=True
            feedback=dict(code='BACKEND_PROVEN_EQUALITY',field=candidate.issue.field,
                source_value_rub=rubles(offered[candidate.issue.field]),draft_value_rub=rubles(dialogue.terms[candidate.issue.field]),
                rejected_response=encoded(candidate))
            retry_payload={**payload,'backend_validation':feedback}
            repair_instruction=('\nПредыдущий ответ отклонён валидатором: замечание относится к полю с доказанным арифметическим равенством. '
                'Не повторяй это замечание. Заново проверь весь исходный запрос и договор по остальным допустимым полям. '
                'Если есть другая реальная смысловая проблема — верни её; если проблем нет — issue=null. '
                'Это исправление ответа, а не разрешение пропускать другие условия.')
            raw=await transport.complete(role='critique',system=system+repair_instruction+'\n'+json.dumps(schema,ensure_ascii=False),
                user=json.dumps(retry_payload,ensure_ascii=False))
        candidate=decoded(raw)
        return validate(candidate.model_dump_json(),dialogue,fields,fragments)
    result=await call(prompt)
    if result.issue:
        payload['candidate_review']=encoded(result)
        question_prompt=Path(__file__).with_name('prompts').joinpath('home_question_validation.system.md').read_text()
        question_prompt=question_prompt.replace('Суммы *_minor указаны в копейках, 100 копеек = 1 рубль.',
            'Во входном представлении *_rub — точные десятичные строки в рублях. Сравнивай их с исходными рублями без пересчёта; имена *_minor используются только для поля ответа.')
        result=await call(question_prompt)
    return result,fragments


async def evaluate(d,initial_time,app):
    fingerprint=binding(d,initial_time)
    if current(d,initial_time):return deepcopy(d['home_review'])
    async def check():
        dialogue=ProposalInput(template=d['template'],terms=deepcopy(d['terms']),messages=d['home_request_sources'])
        try:
            contract=build_snapshot(template=d['template'],terms=d['terms'],contract_id=d['deal_id'],session_id=d['session_id'],version=d['version'],
                parties=[Party(party_id='proposal:'+r,wallet_id='proposal-wallet:'+r,login=r,role=r) for r in ('payer','payee')],
                context=ExecutionContext(initial_time=d['terms'].get('starts_at',initial_time),timezone=d['timezone']),property_address=d.get('property_address'))
        except ValueError as exc:
            from .contract_edits import edit_error_message
            field='ends_at_exclusive' if d['template']=='rental' else {'sale':'confirmation_deadline_at','service':'acceptance_deadline_at'}.get(d['template'])
            message=edit_error_message(exc)
            if 'initial time must precede' in str(exc):
                message='Уточните дату, год и часовой пояс срока подтверждения: указанный срок уже наступил по времени эмулятора. Какой будущий срок нужно зафиксировать?'
            return dict(status='error',stage='formal',field=field,message=message,binding=fingerprint)
        report=await asyncio.to_thread(verify_contract,contract)
        if not report.valid:
            return dict(status='error',message='Формальная проверка не пройдена. Уточните сроки и условия в интервью.',binding=fingerprint)
        callback=getattr(app.state,'home_reviewer',None)
        if callback:
            reply=Review.model_validate(await callback(dialogue,contract,report))
            fragments=spans(dialogue)
            reply=validate(reply.model_dump_json(),dialogue,list(TERMS[d['template']].model_fields)+['rules.'+k for k in RULES[d['template']]],fragments)
        else:
            transport=getattr(app.state,'home_review_transport',None)
            if transport is None:raise RuntimeError('review unavailable')
            reply,fragments=await review_model(dialogue,transport,contract.model_dump(mode='json'),report.model_dump(mode='json'))
        issue=reply.issue.model_dump() if reply.issue else None
        if issue:
            issue['question']=render_question(issue,fragments,contract.model_dump(mode='json'))
        return dict(status='question' if issue else 'passed',issue=issue,binding=fingerprint,reviewer=VERSION)
    try:
        return await asyncio.wait_for(check(),35)
    except Exception as exc:
        logging.getLogger(__name__).warning('Home review failed type=%s',type(exc).__name__)
        return dict(status='error',message=ERROR,binding=fingerprint,reviewer=VERSION)


def apply(d,state):
    d['home_review']=state
    if state['status']=='passed':
        return
    d['ready_for_generation']=False
    text=state['issue']['question'] if state.get('issue') else state.get('message',ERROR)
    if d.get('messages') and d['messages'][-1]['role']=='assistant':
        d['messages'][-1]['content']=text
    else:d.setdefault('messages',[]).append(dict(role='assistant',content=text))
    field=(state.get('issue') or {}).get('field') or state.get('field')
    d['active_question']=dict(field=field,choices=None,local_date=None) if field in TERMS[d['template']].model_fields else None
    d['active_question_version']=d['version'];d['active_question_message_count']=len(d['messages'])
    if state.get('stage')=='formal':
        d.pop('interview_recovery',None)
        if field in TERMS[d['template']].model_fields:
            d['conflicting_fields']=[c for c in d.get('conflicting_fields',[]) if c['path']!='/terms/'+field]+[dict(path='/terms/'+field,message=text)]
    elif state['status'] in ('error','stale'):d['interview_recovery']='unavailable'
