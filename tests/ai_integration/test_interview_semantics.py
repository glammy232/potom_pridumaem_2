"""Production protocol: language is interpreted by the agent, not regex helpers."""
import asyncio,json
from collections import deque
from decimal import Decimal
import pytest
from ai_adapter import GigaChatAi
from ai_adapter.interview import apply_turn
from backend.anchors import chat_step
from shared.models import InterviewRequest
from shared.interview_questions import QUESTIONS

class Transport:
    def __init__(self,*replies):self.replies=deque(replies);self.calls=[]
    async def complete(self,**call):
        self.calls.append(call)
        return json.dumps(self.replies.popleft(),ensure_ascii=False)

def payload(previous=None,template='rental',duration=None):
    return dict(draft=dict(template=template,terms=previous or {},rental_duration_months=duration),execution_context=dict(timezone='UTC'))

def turn(terms=None,template='rental',**metadata):
    return dict(template=template,terms=terms or {},assistant_message='С какой даты начинается аренда?',question_field='starts_at',**metadata)


@pytest.mark.parametrize('template,field,actor',[
    ('rental','handover_deadline_at','арендатор'),
    ('sale','confirmation_deadline_at','покупатель'),
    ('service','acceptance_deadline_at','заказчик'),
])
@pytest.mark.parametrize('role',['payer','payee'])
def test_six_speaker_roles_control_questions_and_trusted_provider_context(template,field,actor,role):
    from pathlib import Path
    previous=json.loads(Path(f'shared/examples/v0.2/{template}.json').read_text())['terms']
    previous.pop(field)
    patch=dict(template=template,terms={},question_field=field,assistant_message='Неправильная формулировка роли')
    if template!='rental':patch['amount_kind']='total'
    transport=Transport(patch)
    request=InterviewRequest(session_id='s',contract_id='c',message_id='m',template=template,creator_role=role,
        terms=previous,user_message='Какой срок ещё нужно указать?',property_address='Москва, Ленина, д. 1, кв. 2' if template=='rental' else None)
    result=asyncio.run(chat_step(request,ai=GigaChatAi(transport)))
    assert ('вы должны' if role=='payer' else actor+' должен') in result.assistant_message
    assert result.terms==previous and result._active_question['field']==field
    context=json.loads(transport.calls[0]['user'])['interview_context']
    assert context['creator_role']==role and context['speaker_role']==role
    assert context['counterparty_role']==('payee' if role=='payer' else 'payer')


def test_provider_sees_known_money_in_rubles_and_stale_minor_echo_cannot_change_it():
    class Structured:
        calls=[]
        async def complete_structured(self,**call):
            self.calls.append(json.loads(call['user']))
            return json.dumps(dict(template='rental',terms={'monthly_amount_minor':2500000},payment_day_input=15,question_field='property_address',assistant_message='Укажите адрес'))
    transport=Structured()
    request=InterviewRequest(session_id='s',contract_id='c',message_id='m',template='rental',terms={'subject':'Квартира','monthly_amount_minor':2500000},user_message='Платить 15 числа')
    result=asyncio.run(chat_step(request,ai=GigaChatAi(transport)))
    assert result.terms['monthly_amount_minor']==2500000 and result.terms['payment_day']==15
    assert 'monthly_amount_minor' not in transport.calls[0]['draft']['terms']
    assert transport.calls[0]['draft']['money_rubles']['monthly_amount_minor']=='25000'


def test_checklist_response_is_replaced_by_one_question_without_losing_extracted_terms():
    raw=dict(template='rental',terms={'subject':'Квартира'},
        money_rubles={'monthly_amount_minor':'25000'},
        question_field='property_address',
        assistant_message='Укажите адрес и желаемый день месяца. Также уточните размер залога.')
    first=apply_turn(raw,payload())
    assert first['assistant_message']==QUESTIONS['property_address']
    assert first['terms']=={'subject':'Квартира','monthly_amount_minor':2500000}

    # A reply to the address question can also supply payment day and deposit.
    data=payload(first['terms'])
    second=apply_turn(dict(template='rental',terms={},
        property_address='г. Екатеринбург, ул. Ленина, д. 10, кв. 5',
        money_rubles={'deposit_minor':'0'},payment_day_input=15,
        question_field='payment_day',assistant_message='Какой день оплаты и размер залога?'),data)
    assert second['terms']['deposit_minor']==0
    assert second['terms']['payment_day']==15
    assert second['property_address'].endswith('кв. 5')
    assert second['assistant_message']==QUESTIONS['starts_at']


def test_all_conditions_in_one_reply_finish_interview_without_repeating_questions():
    from pathlib import Path
    terms=json.loads(Path('shared/examples/v0.2/rental.json').read_text())['terms']
    raw=dict(template='rental',terms=terms,
        property_address='г. Екатеринбург, ул. Ленина, д. 10, кв. 5',
        question_field='deposit_minor',assistant_message='Укажите залог и день оплаты.')
    result=apply_turn(raw,payload())
    assert result['terms']==terms and result['ready_for_generation']
    assert not result['missing_fields']
    assert result['assistant_message']=='Все обязательные условия собраны. Проверьте сводку и выберите участника сделки.'


def test_understood_parts_are_saved_while_one_ambiguous_value_is_clarified():
    raw=dict(template='rental',terms={},money_rubles={'deposit_minor':'0'},
        payment_day_input=15,response_kind='clarify',question_field='starts_at',
        assistant_message='Какой год начала аренды вы имеете в виду?')
    result=apply_turn(raw,payload({'subject':'Квартира'}))
    assert result['terms']=={'subject':'Квартира','deposit_minor':0,'payment_day':15}
    assert result['assistant_message']==raw['assistant_message']

def test_agent_can_name_any_object_and_backend_asks_next_condition():
    raw=turn(dict(subject='Машино-место',monthly_amount_minor=900000),rental_duration_months=6)
    raw['assistant_message']='Плату и срок учёл. Когда начинается аренда?'
    req=InterviewRequest(session_id='s',contract_id='c',message_id='m',template='rental',user_message='Сдаю машино-место на полгода по 9000 рублей')
    result=asyncio.run(chat_step(req,ai=GigaChatAi(Transport(raw))))
    assert result.terms==raw['terms'] and result.rental_duration_months==6
    assert result.assistant_message=='Укажите полный адрес объекта: населённый пункт, улицу, дом и квартиру, если она есть.'

@pytest.mark.parametrize('multiplier',['0.5','1','1.5','2'])
def test_agent_supplies_relative_meaning_and_backend_multiplies(multiplier):
    result=apply_turn(turn(deposit_months=multiplier),payload(dict(monthly_amount_minor=2500000)))
    assert result['terms']['deposit_minor']==int(Decimal(multiplier)*2500000)

@pytest.mark.parametrize('start,end',[('2027-02-01T00:00:00Z','2027-08-01T00:00:00Z'),('2028-11-01T00:00:00Z','2029-05-01T00:00:00Z')])
def test_date_patch_preserves_terms_and_flags_invalid_handover(start,end):
    previous=dict(subject='Дом',monthly_amount_minor=1234500,deposit_minor=3000000,payment_day=15,late_policy_preset='none',starts_at='2027-01-01T00:00:00Z',ends_at_exclusive='2027-07-01T00:00:00Z',handover_deadline_at='2027-01-03T00:00:00Z')
    result=apply_turn(turn(dict(starts_at=start)),payload(previous,duration=6))
    assert result['terms']['starts_at']==start and result['terms']['ends_at_exclusive']==end
    assert result['terms']['deposit_minor']==3000000 and result['terms']['monthly_amount_minor']==1234500
    assert result['terms']['handover_deadline_at']==previous['handover_deadline_at']
    assert not result['ready_for_generation']
    assert any(c['path']=='/terms/handover_deadline_at' for c in result['conflicting_fields'])
    assert 'ключ' in result['assistant_message'].lower()

def test_ambiguity_blocks_readiness_without_overwriting_known_amount():
    raw=turn(template='sale',amount_kind='unknown',conflicting_fields=[dict(path='/terms/amount_minor',message='Сумма пока не согласована')])
    raw.update(question_field='amount_minor',assistant_message='Какую окончательную сумму согласуем?')
    result=apply_turn(raw,payload(dict(subject='Ноутбук',amount_minor=4500000),template='sale'))
    assert result['terms']['amount_minor']==4500000 and not result['ready_for_generation']

def test_price_basis_is_agent_semantics_not_word_search():
    raw=turn(template='service',amount_kind='unit_rate')
    raw.update(question_field='amount_minor',assistant_message='Какова полная стоимость всей работы?')
    result=apply_turn(raw,payload(template='service'))
    assert 'amount_minor' not in result['terms'] and not result['ready_for_generation']

def test_agent_repairs_a_question_about_an_already_known_field():
    bad=turn(dict(subject='Бокс'));bad['question_field']='subject';bad['assistant_message']='Что сдаёте?'
    good=turn(dict(subject='Бокс'))
    transport=Transport(bad,good)
    req=InterviewRequest(session_id='s',contract_id='c',message_id='m',template='rental',user_message='Сдаю бокс')
    result=asyncio.run(chat_step(req,ai=GigaChatAi(transport)))
    assert result.terms['subject']=='Бокс' and len(transport.calls)==1
    assert 'дат' in result.assistant_message or 'адрес' in result.assistant_message

def test_unknown_fields_are_rejected_not_added_to_dsl():
    with pytest.raises(ValueError):apply_turn(turn(dict(unlimited_debit=True)),payload())

def test_agent_can_clarify_existing_value_without_replacing_it_by_a_guess():
    raw=turn(template='sale',amount_kind='total')
    raw.update(question_field='amount_minor',assistant_message='Какую сумму выбираем: 30 или 40 тысяч?')
    result=apply_turn(raw,payload(dict(subject='Ноутбук',amount_minor=4500000),template='sale'))
    assert result['terms']['amount_minor']==4500000
    assert any(c['path']=='/terms/amount_minor' for c in result['conflicting_fields'])
    assert not result['ready_for_generation']

def test_metadata_in_terms_is_relocated_without_parsing_user_language():
    result=apply_turn(turn(dict(subject='Бокс',rental_duration_months=6)),payload())
    assert result['rental_duration_months']==6
    assert 'rental_duration_months' not in result['terms']


def test_two_phrasings_of_one_price_question_are_not_a_validation_error():
    raw=turn(template='sale',amount_kind='unknown')
    raw.update(question_field='amount_minor',assistant_message='30 или 40 тысяч? Какую сумму выбираем?')
    result=apply_turn(raw,payload(dict(subject='Ноутбук',amount_minor=4500000),template='sale'))
    assert not result['ready_for_generation']
    assert result['terms']['amount_minor']==4500000

@pytest.mark.parametrize('wrapper',[
    'Вот результат:\n{}',
    '```json\n{}\n```\nУсловия учтены.',
    '\ufeff{}',
])
def test_single_wrapped_json_keeps_semantic_values(wrapper):
    raw=turn(dict(deposit_minor=2500000))
    class WrappedTransport:
        async def complete(self,**kwargs):
            return wrapper.format(json.dumps(raw,ensure_ascii=False))
    result=asyncio.run(chat_step(InterviewRequest(session_id='s',contract_id='c',message_id='m',template='rental',user_message='залог одна месячная плата'),ai=GigaChatAi(WrappedTransport())))
    assert result.terms['deposit_minor']==2500000

@pytest.mark.parametrize('raw',['{"terms": {', '{} {}', '[{}]', 'Стандартная политика выбрана.'])
def test_invalid_or_ambiguous_json_is_not_silently_salvaged(raw):
    from ai_adapter.adapter import interview_json
    with pytest.raises(ValueError):interview_json(raw)


def test_plain_text_response_is_repaired_by_agent_before_accepting_terms():
    good=turn(dict(late_policy_preset='standard'))
    class RepairTransport:
        def __init__(self):self.calls=[]
        async def complete(self,**call):
            self.calls.append(call)
            return 'Стандартная политика выбрана.' if len(self.calls)==1 else json.dumps(good,ensure_ascii=False)
    transport=RepairTransport()
    result=asyncio.run(chat_step(InterviewRequest(session_id='s',contract_id='c',message_id='m',template='rental',user_message='стандартная'),ai=GigaChatAi(transport)))
    assert result.terms['late_policy_preset']=='standard'
    assert json.loads(transport.calls[1]['user'])['format_repair']['previous_raw_output']=='Стандартная политика выбрана.'


def test_address_is_preserved_separately_from_payment_terms_and_can_be_corrected():
    previous=dict(subject='Квартира',monthly_amount_minor=2500000)
    data=payload(previous)
    address='г. Екатеринбург, ул. Славянская, д. 12, кв. 34'
    data['draft']['property_address']=address
    unchanged=apply_turn(turn(dict(deposit_minor=0)),data)
    assert unchanged['property_address']==address
    assert unchanged['terms']=={**previous,'deposit_minor':0}
    corrected=apply_turn(turn(property_address=address.replace('д. 12','д. 14')),data)
    assert corrected['property_address'].endswith('д. 14, кв. 34')
    assert corrected['terms']==previous
    uncertain=apply_turn({**turn(clear_property_address=True),'question_field':'property_address'},data)
    assert uncertain['property_address'] is None
    assert uncertain['terms']==previous


def test_complete_payment_terms_without_address_ask_for_address_instead_of_review():
    from pathlib import Path
    terms=json.loads(Path('shared/examples/v0.2/rental.json').read_text())['terms']
    data=payload(terms)
    result=apply_turn(dict(template='rental',terms={},assistant_message='Готово'),data)
    assert result['property_address'] is None
    assert 'адрес' in result['assistant_message']
    assert result['terms']==terms


def test_address_reaches_interviewer_and_chat_result_without_changing_dsl():
    address='г. Екатеринбург, ул. Славянская, д. 12, кв. 34'
    transport=Transport(turn(property_address=address))
    req=InterviewRequest(session_id='s',contract_id='c',message_id='m',template='rental',user_message=address)
    result=asyncio.run(chat_step(req,ai=GigaChatAi(transport)))
    assert result.property_address==address
    assert 'property_address' not in result.terms
    assert 'Нельзя менять официальное название по догадке' in transport.calls[0]['system']


def test_explaining_late_policy_does_not_select_it_or_change_collected_terms():
    terms=dict(subject='Квартира',monthly_amount_minor=2500000,starts_at='2027-02-01T00:00:00Z',ends_at_exclusive='2027-08-01T00:00:00Z',payment_day=10,handover_deadline_at='2027-02-03T23:59:00Z')
    explanation='Без пени или стандартные правила: 3 дня без пени, затем 0,1% в день, максимум 10%. Какой вариант выбираете?'
    transport=Transport(dict(template='rental',terms={},response_kind='explain',question_field='late_policy_preset',assistant_message=explanation))
    req=InterviewRequest(session_id='s',contract_id='c',message_id='m',template='rental',terms=terms,user_message='не выбрал, расскажи какие есть')
    result=asyncio.run(chat_step(req,ai=GigaChatAi(transport)))
    assert result.terms==terms
    assert result.assistant_message==explanation
    assert not result.ready_for_generation
    assert '/terms/late_policy_preset' in result.missing_fields



def test_handover_help_uses_exact_roles_and_never_invalidates_agreed_deadline():
 data=payload(dict(subject='Квартира',handover_deadline_at='2027-02-01T18:00:00Z'))
 result=apply_turn(dict(template='rental',terms={},assistant_message='Неправильный текст модели',explanation_topic='handover',question_field='handover_deadline_at'),data)
 assert result['terms']==data['draft']['terms']
 assert not result['conflicting_fields']
 assert 'Подтверждение делает арендатор' in result['assistant_message']
 assert 'оплата первого месяца поступит арендодателю' in result['assistant_message']
 assert 'резерв вернётся арендатору' in result['assistant_message']


@pytest.mark.parametrize('text',['начало аренды - 10 марта 2027г','Начало аренды — 10 марта 2027 г.'])
def test_structured_date_edit_preserves_finances_and_recalculates_dependent_dates(text):
    previous=dict(subject='Квартира',monthly_amount_minor=2500000,deposit_minor=0,payment_day=10,
        starts_at='2027-01-10T00:00:00Z',ends_at_exclusive='2027-07-10T00:00:00Z',handover_deadline_at='2027-01-11T18:00:00Z')
    patch=dict(template='rental',terms={},local_dates={'starts_at':{'value':'2027-03-10T00:00:00'}},question_field='property_address',assistant_message='Укажите адрес квартиры.')
    class StructuredTransport:
        async def complete_structured(self,**kwargs):
            self.call=kwargs
            return json.dumps(patch,ensure_ascii=False)
        async def complete(self,**kwargs):
            raise AssertionError('The provider supports structured interview output')
    transport=StructuredTransport()
    request=InterviewRequest(session_id='s',contract_id='c',message_id='m',template='rental',terms=previous,rental_duration_months=6,user_message=text)
    result=asyncio.run(chat_step(request,ai=GigaChatAi(transport)))
    assert result.terms['starts_at']=='2027-03-10T00:00:00Z'
    assert result.terms['ends_at_exclusive']=='2027-09-10T00:00:00Z'
    assert result.terms['monthly_amount_minor']==2500000 and result.terms['deposit_minor']==0
    assert result.terms['handover_deadline_at']==previous['handover_deadline_at']
    assert not result.ready_for_generation
    assert any(c.path=='/terms/handover_deadline_at' for c in result.conflicting_fields)
    assert 'ключ' in result.assistant_message.lower()
    assert transport.call['schema']['properties']['template']['const']=='rental'
    assert json.loads(transport.call['user'])['history'][-1]['content']==text


def test_pickup_is_not_confirmation_deadline_even_if_agent_mislabels_it():
    p=payload(template='sale');p['user_message']='Самовывоз 15 февраля 2028. Это не срок подтверждения получения. Срок для подтверждения ещё не согласован'
    raw=dict(template='sale',terms={'subject':'Телефон'},money_rubles={'amount_minor':'7000'},amount_kind='total',local_dates={'confirmation_deadline_at':{'value':'2028-02-15T00:00:00'}},assistant_message='Условия собраны')
    result=apply_turn(raw,p)
    assert result['terms']=={'subject':'Телефон','amount_minor':700000}
    assert not result['ready_for_generation']
    assert 'самовывоза' in result['assistant_message']


def test_invalid_source_date_cannot_be_silently_normalized_by_agent():
    p=payload({'subject':'Телефон','amount_minor':700000},template='sale');p['user_message']='30 февраля 2028, 20:00 по Екатеринбургу'
    raw=dict(template='sale',terms={},local_dates={'confirmation_deadline_at':{'value':'2028-03-01T20:00:00','timezone':'Asia/Yekaterinburg'}},assistant_message='Условия собраны')
    result=apply_turn(raw,p)
    assert 'confirmation_deadline_at' not in result['terms']
    assert result['terms']['amount_minor']==700000
    assert 'не существует' in result['assistant_message']


def test_conflicting_deadline_preserves_clear_service_terms():
    p=payload(template='service');p['user_message']='Цена 7000 руб, критерии: рабочий сайт. Срок 15 или 20 февраля, пока не договорились'
    raw=dict(template='service',terms={'subject':'Сайт','acceptance_criteria':['Рабочий сайт']},money_rubles={'amount_minor':'7000'},amount_kind='total',local_dates={'acceptance_deadline_at':{'value':'не согласовано'}},conflicting_fields=[{'path':'/terms/acceptance_deadline_at','message':'Два срока'}],assistant_message='Какой срок согласован?')
    result=apply_turn(raw,p)
    assert result['terms']['amount_minor']==700000
    assert result['terms']['acceptance_criteria']==['Рабочий сайт']
    assert not result['ready_for_generation']

@pytest.mark.parametrize('text,expected', [('30 февраля 2028',True),('29 февраля 2028',False),('29 февраля 2027',True),('2028-02-30',True),('31.04.2028',True),('31 июля 2028',False)])
def test_calendar_source_validation(text,expected):
    from shared.source_date_guards import invalid_calendar_date
    assert invalid_calendar_date(text)==expected


def test_cancelled_old_deadline_never_erases_other_conditions_or_calls_model():
    from shared.models.ai import DraftState,ChatMessage
    class ForbiddenTransport:
        async def complete(self,**kwargs):raise AssertionError('No interpretation needed for standalone cancellation')
    draft=DraftState(session_id='cancel',contract_id='cancel',template='sale',terms={'subject':'Телефон','amount_minor':700000,'confirmation_deadline_at':'2028-02-15T00:00:00Z'})
    result=asyncio.run(GigaChatAi(ForbiddenTransport()).interview([ChatMessage(role='user',content='Старый дедлайн отменили')],draft))
    assert result.terms=={'subject':'Телефон','amount_minor':700000}
    assert not result.ready_for_generation
    assert result.assistant_message.count('?')==1
    assert result._active_question['field']=='confirmation_deadline_at'


def test_invalid_period_keeps_handover_until_period_is_resolved():
    previous = dict(starts_at='2027-01-01T00:00:00Z', ends_at_exclusive='2027-07-01T00:00:00Z',
                    handover_deadline_at='2027-01-03T00:00:00Z')
    result = apply_turn(turn(dict(ends_at_exclusive='2026-12-01T00:00:00Z')), payload(previous))
    assert result['terms']['handover_deadline_at'] == previous['handover_deadline_at']
    assert result['conflicting_fields'] and not result['ready_for_generation']


def test_valid_period_change_keeps_compatible_handover():
    previous = dict(starts_at='2027-01-01T00:00:00Z', ends_at_exclusive='2027-07-01T00:00:00Z',
                    handover_deadline_at='2027-01-03T00:00:00Z')
    result = apply_turn(turn(dict(starts_at='2027-01-02T00:00:00Z')), payload(previous))
    assert result['terms']['handover_deadline_at'] == previous['handover_deadline_at']
