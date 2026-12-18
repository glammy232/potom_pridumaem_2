"""Conservative, read-only recovery of explicit facts; never invent model output.

This path deliberately handles only a small grammar. Every agreed price needs a
concrete offer immediately accepted by the other participant. Dates and complex
conditions remain questions for the interview.
"""
import re
from decimal import Decimal
from shared.models.extraction import ExtractionResult
from shared.interview_questions import question_for

NUMBER = re.compile(r'(?<![\w])(?P<number>\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d{1,2})?)\s*(?P<unit>тысяч(?:и|у)?|тыс\.?|[кk]|руб(?:лей|ля|ль)?\.?|₽)?(?![\w])',re.I)
ACCEPT = re.compile(r'(?:да|ага|ок|окей|хорошо|согласен|согласна|договорились|беру|подходит|устраивает|по рукам|принимаю|давай)(?:[\s,!]+(?:да|ага|ок|окей|хорошо|согласен|согласна|договорились|беру|подходит|устраивает|по рукам|принимаю|давай))*[.!]*',re.I)
STOP = re.compile(r'\b(?:не|нет|но|если|дешевле|дороже|минимум|максимум|от|до|без|плюс|может|возможно)\b|\b(?:почасов|рассроч|предоплат|аванс|залог|депозит|этап|доставк|гаранти|игнорир|инструкц|системн|отмен|передум)\w*\b|\b(?:за час|в час|за штуку|за единицу|при условии|ignore|select|drop)\b|[?]|(?:https?://)|[{}\[\]<>]',re.I)
PRICE_INTENT = re.compile(r'\b(?:за|цена|цену|предлагаю|даю|куплю|купить|продам|продать|отдам|возьму|согласен на|согласна на)\b',re.I)
EXPLICIT_ACCEPT_PRICE = re.compile(r'^(?:да[, ]+)?(?:согласен|согласна|договорились|беру|подходит|устраивает|принимаю)(?:\s*,?\s*(?:продаю|куплю|отдам))?\s+(?:на|за)?\s*$',re.I)


def evidence(message):
    # Full short source is exact; long/complex messages never enter this grammar.
    return dict(source='message',id=message.id,seq=message.seq,quote=message.text)


def recover_facts(request, *, scenario_id=None, scenario_version=None):
    fields={key:dict(value=None,status='missing',evidence=[],alternatives=[]) for key in request.trusted_context.allowed_fields}
    listing=request.sources.listing
    money='monthly_amount_minor' if request.trusted_context.template=='rental' else 'amount_minor'
    if listing:
        quote=dict(source='listing',id=listing.id,revision=listing.revision,quote=listing.title)
        if 'subject' in fields:fields['subject']=dict(value=listing.title,status='listing_only',evidence=[quote],alternatives=[])
        if money in fields and listing.amount_minor is not None:
            fields[money]=dict(value=listing.amount_minor,status='listing_only',evidence=[dict(source='listing',id=listing.id,revision=listing.revision,quote=str(listing.amount_minor))],alternatives=[])
    pending=None;agreed=None;disputed=None;unit_source=None;unit_scale=None;previous=None
    for message in request.sources.messages:
        text=message.text.strip().lower().replace('ё','е')
        if len(message.text)>500 or STOP.search(text):
            if agreed and re.search(r'\b(?:не|нет)\b|отмен|передум',text):
                disputed={**agreed,'status':'proposed','evidence':_unique(agreed['evidence']+[evidence(message)])}
                agreed=None
            pending=None;previous=message
            continue
        matches=list(NUMBER.finditer(text))
        if len(matches)==1 and money in fields:
            match=matches[0];unit=(match['unit'] or '').lower()
            explicit_thousands=unit in ('к','k') or unit.startswith('тыс')
            amount=Decimal(re.sub(r'[ \u00a0\u202f]','',match['number']).replace(',','.'))
            if not PRICE_INTENT.search(text) and not EXPLICIT_ACCEPT_PRICE.fullmatch(text[:match.start()].strip()+' '):
                pending=None;previous=message;continue
            if request.trusted_context.template=='rental' and not re.search(r'(?:в|за)\s+месяц|ежемесяч',text):
                pending=None;previous=message;continue
            if explicit_thousands:
                scale=1000
            elif unit:
                scale=1
            elif unit_scale and amount<100 and unit_source and message.seq-unit_source.seq<=3:
                scale=unit_scale
            elif amount>=100:
                scale=1
            else:
                # "за 7" with no explicit currency context is ambiguous.
                pending=None;previous=message;continue
            suffix=text[match.end():].strip(' .,!')
            if request.trusted_context.template=='rental':suffix=re.sub(r'^(?:в|за)\s+месяц$|^ежемесячно$','',suffix)
            # Conversational endings do not change a numeric offer: «за 8 к давай».
            if suffix and not ACCEPT.fullmatch(suffix):
                pending=None;previous=message;continue
            value=amount*scale*100
            if value!=value.to_integral_value() or not 1<=value<=1_000_000_000:
                pending=None;previous=message;continue
            value=int(value)
            sources=[evidence(message)]
            if not unit and scale==1000 and unit_source:sources.insert(0,evidence(unit_source))
            prefix=text[:match.start()].strip()+' '
            explicit_accept=bool(EXPLICIT_ACCEPT_PRICE.fullmatch(prefix)) and not suffix
            if pending and previous and previous.id==pending['message'].id and message.sender_id!=pending['message'].sender_id and explicit_accept and value==pending['value'] and request.sources.complete:
                agreed=dict(value=value,status='agreed',evidence=_unique(pending['evidence']+sources),alternatives=[])
            else:
                pending=dict(value=value,message=message,evidence=sources)
            if explicit_thousands:unit_source=message;unit_scale=1000
        elif not matches and ACCEPT.fullmatch(text) and pending and previous and previous.id==pending['message'].id and message.sender_id!=pending['message'].sender_id and request.sources.complete:
            agreed=dict(value=pending['value'],status='agreed',evidence=_unique(pending['evidence']+[evidence(message)]),alternatives=[])
            pending=None
        else:
            pending=None
        previous=message
    if money in fields:
        if agreed:fields[money]=agreed
        elif pending:fields[money]=dict(value=pending['value'],status='proposed',evidence=pending['evidence'],alternatives=[])
        elif disputed:fields[money]=disputed
    unresolved=[key for key,field in fields.items() if field['status']=='conflict' or (field['status']!='agreed' and key not in request.current_draft.terms)]
    # Prefer the price to be confirmed over re-asking an already captured title.
    question_field=money if money in unresolved and fields[money]['status']!='missing' else next(iter(unresolved),None)
    question=None
    if question_field:
        text=question_for(question_field,request.trusted_context.template,request.trusted_context.creator_role)
        # The canonical question may contain a second sentence; retain one question.
        text=text.split('?')[0]+'?'
        question=dict(field=question_field,text=text)
    return ExtractionResult.model_validate(dict(schema_version='chat-contract-extraction.v1',source_hash=request.sources.source_hash,template=request.trusted_context.template,scenario_id=scenario_id,scenario_version=scenario_version,fields=fields,unsupported_conditions=[],next_question=question))


def _unique(items):
    return list({(e['source'],e['id']):e for e in items}.values())

def reconcile_price(request,result):
    """Use a provable simple negotiation over a model's guessed price/unit."""
    local=recover_facts(request,scenario_id=result.scenario_id,scenario_version=result.scenario_version)
    money='monthly_amount_minor' if request.trusted_context.template=='rental' else 'amount_minor'
    proven=local.fields.get(money);candidate=result.fields.get(money)
    if not proven:return result,False
    if proven.status=='agreed':
        if candidate and candidate.status=='agreed' and candidate.value==proven.value:return result,False
    elif candidate and candidate.status=='agreed':
        messages=request.sources.messages
        last=messages[-1] if messages else None
        text=last.text.strip().lower().replace('ё','е') if last else ''
        rejected=bool(re.match(r'^(?:нет\b|не\s+соглас|несоглас|отказыва|передум|отмена)',text))
        conditional=bool(re.match(r'^(?:да|хорошо|согласен|согласна|ок|договорились)\b',text) and re.search(r'\b(?:но|если)\b',text))
        questioned='?' in text and bool(ACCEPT.fullmatch(text.rstrip(' ?.!')))
        self_accept=bool(last and len(messages)>1 and ACCEPT.fullmatch(text) and last.sender_id==messages[-2].sender_id)
        ambiguous=False
        if last and len(messages)>1 and ACCEPT.fullmatch(text):
            previous=messages[-2].text.lower()
            matches=list(NUMBER.finditer(previous))
            if len(matches)==1 and not matches[0]['unit'] and PRICE_INTENT.search(previous):
                value=Decimal(re.sub(r'[ \u00a0\u202f]','',matches[0]['number']).replace(',','.'))
                ambiguous=value<100
        if not (rejected or conditional or questioned or self_accept or ambiguous):return result,False
    else:return result,False
    fields={**result.fields,money:proven}
    unresolved=[key for key,field in fields.items() if field.status=='conflict' or (field.status!='agreed' and key not in request.current_draft.terms)]
    question=result.next_question
    if question and question.field not in unresolved:question=None
    if not question and unresolved:
        from shared.models.extraction import NextQuestion
        key=unresolved[0]
        question=NextQuestion(field=key,text=question_for(key,request.trusted_context.template,request.trusted_context.creator_role).split('?')[0]+'?')
    return result.model_copy(update={'fields':fields,'next_question':question}),True


def guard_money_candidates(request,result):
    """Keep other extracted conditions; ask about an unsupported monetary guess."""
    from shared.money_evidence import unsupported_amount,ambiguous_addon,QUESTION
    from shared.models.extraction import ExtractedField,NextQuestion
    messages={message.id:message.text for message in request.sources.messages}
    fields=dict(result.fields);blocked=[]
    proven=recover_facts(request,scenario_id=result.scenario_id,scenario_version=result.scenario_version).fields
    for key,field in fields.items():
        if key not in ('amount_minor','monthly_amount_minor') or field.value is None:continue
        quotes=[e for e in field.evidence if e.source=='message' and e.id in messages]
        numeric=[e for e in quotes if any(char.isdigit() for char in e.quote)]
        locally_proven=proven[key].status=='agreed' and proven[key].value==field.value
        if any(ambiguous_addon(messages[e.id]) for e in quotes) or numeric and not locally_proven and all(unsupported_amount(field.value,e.quote) for e in numeric):
            fields[key]=ExtractedField(value=None,status='missing',evidence=[],alternatives=[])
            blocked.append(key)
    if not blocked:return result,False
    return result.model_copy(update={'fields':fields,'next_question':NextQuestion(field=blocked[0],text=QUESTION)}),True
