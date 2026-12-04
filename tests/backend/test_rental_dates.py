import pytest
from backend.rental_dates import ground_rental_dates
from backend.interview import present_interview
from shared.models import ChatMessage


def run(texts, terms=None, previous=None, zone='UTC'):
    history=[ChatMessage(role=role,content=text) for role,text in texts]
    result=ground_rental_dates(dict(template='rental',terms=terms or {},conflicting_fields=[],missing_fields=[],ready_for_generation=False,assistant_message='Вопрос'),history,previous or {},zone)
    return present_interview(result)


@pytest.mark.parametrize('period',['на 6 месяцев','на шесть месяцев','на полгода'])
def test_duration_never_implies_today_or_hallucinated_end(period):
    value=run([('user','Сдаю квартиру '+period)],dict(subject='Квартира',starts_at='2026-12-01T00:00:00Z',ends_at_exclusive='2027-06-01T00:00:00Z',handover_deadline_at='2026-12-03T00:00:00Z'))
    assert 'starts_at' not in value['terms'] and 'ends_at_exclusive' not in value['terms']
    assert 'handover_deadline_at' not in value['terms']
    assert 'С какой даты' in value['assistant_message']
    assert not value['ready_for_generation']


def test_without_dates_asks_start_then_end_or_duration():
    value=run([('user','Хочу сдать квартиру')],dict(starts_at='2026-12-01T00:00:00Z'))
    assert 'С какой даты' in value['assistant_message']
    value=run([('user','Хочу сдать квартиру'),('assistant',value['assistant_message']),('user','1 января 2027, 00:00 UTC')],dict(starts_at='2027-01-01T00:00:00Z',ends_at_exclusive='2027-07-01T00:00:00Z'))
    assert value['terms']['starts_at']=='2027-01-01T00:00:00Z'
    assert 'ends_at_exclusive' not in value['terms']
    assert 'срок в месяцах' in value['assistant_message']


def test_duration_then_start_derives_end_instead_of_trusting_ai():
    value=run([('user','Сдаю на 6 месяцев'),('assistant','С какой даты начинается аренда?'),('user','1 января 2027, 00:00 UTC')],dict(starts_at='2027-01-01T00:00:00Z',ends_at_exclusive='2027-12-01T00:00:00Z'))
    assert value['terms']['ends_at_exclusive']=='2027-07-01T00:00:00Z'
    assert 'срок в месяцах' not in value['assistant_message']


def test_start_then_duration_and_later_answer_preserve_dates():
    start='2027-01-01T00:00:00Z'
    history=[('user','Начало 1 января 2027 00:00 UTC'),('assistant','До какой даты длится аренда?'),('user','На 6 месяцев')]
    result=run(history,dict(starts_at=start),dict(starts_at=start))
    assert result['terms']['ends_at_exclusive']=='2027-07-01T00:00:00Z'
    value=run([*history,('assistant','Какой залог?'),('user','Без залога')],{**result['terms'],'deposit_minor':0},result['terms'])
    assert value['terms']['starts_at']==start and value['terms']['ends_at_exclusive']=='2027-07-01T00:00:00Z'


def test_start_and_duration_same_message_calendar_timezone_and_year_rollover():
    value=run([('user','С 1 декабря 2026 на 6 месяцев, Екатеринбург')],dict(starts_at='2026-11-30T19:00:00Z'),zone='Asia/Yekaterinburg')
    assert value['terms']['ends_at_exclusive']=='2027-05-31T19:00:00Z'


def test_non_calendar_start_is_not_silently_rounded():
    value=run([('user','С 15 января 2027 на 6 месяцев')],dict(starts_at='2027-01-15T00:00:00Z'))
    assert value['terms']['starts_at']=='2027-01-15T00:00:00Z'
    assert value['terms']['ends_at_exclusive']=='2027-07-15T00:00:00Z'
    assert not value['conflicting_fields']


def test_explicit_end_conflicting_with_duration_needs_clarification():
    value=run([('user','С 1 января 2027 на 6 месяцев до 1 марта 2027')],dict(starts_at='2027-01-01T00:00:00Z',ends_at_exclusive='2027-03-01T00:00:00Z'))
    assert value['terms']['ends_at_exclusive']=='2027-03-01T00:00:00Z'
    assert value['conflicting_fields'][0]['path']=='/terms/ends_at_exclusive'


def test_explicit_start_edit_overrides_stale_model_and_invalidates_old_handover():
    previous=dict(subject='Квартира',monthly_amount_minor=2500000,deposit_minor=3000000,payment_day=15,late_policy_preset='standard',starts_at='2027-01-01T00:00:00Z',ends_at_exclusive='2027-07-01T00:00:00Z',handover_deadline_at='2027-01-03T00:00:00Z')
    result=run([('user','Аренда на 6 месяцев'),('assistant','Все условия собраны'),('user','начало аренды 1 февраля 2027')],previous,previous)
    assert result['terms']['starts_at']=='2027-02-01T00:00:00Z'
    assert result['terms']['ends_at_exclusive']=='2027-08-01T00:00:00Z'
    assert result['terms']['deposit_minor']==3000000
    assert 'handover_deadline_at' not in result['terms']
    assert not result['ready_for_generation']
    assert 'подтвердить получение ключей' in result['assistant_message']


def test_start_edit_cannot_silently_move_handover_with_it():
    previous=dict(starts_at='2027-01-01T00:00:00Z',ends_at_exclusive='2027-07-01T00:00:00Z',handover_deadline_at='2027-01-03T00:00:00Z')
    guessed={**previous,'starts_at':'2027-02-01T00:00:00Z','handover_deadline_at':'2027-02-03T00:00:00Z'}
    result=run([('user','Аренда на 6 месяцев'),('assistant','Все условия собраны'),('user','начало аренды 1 февраля 2027')],guessed,previous)
    assert 'handover_deadline_at' not in result['terms']
    assert result['terms']['starts_at']=='2027-02-01T00:00:00Z'


@pytest.mark.parametrize('month',range(1,13))
@pytest.mark.parametrize('duration',[1,3,6,12])
@pytest.mark.parametrize('zone',['UTC','Asia/Yekaterinburg','Europe/Berlin'])
@pytest.mark.parametrize('format',['named','numeric','iso'])
def test_start_edit_matrix_uses_explicit_date_and_preserves_agreed_fields(month,duration,zone,format):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    names=['января','февраля','марта','апреля','мая','июня','июля','августа','сентября','октября','ноября','декабря']
    text={'named':f'1 {names[month-1]} 2028','numeric':f'01.{month:02d}.2028','iso':f'2028-{month:02d}-01'}[format]
    previous=dict(subject='Дом',monthly_amount_minor=1234500,deposit_minor=2469000,payment_day=19,late_policy_preset='none',starts_at='2027-01-01T00:00:00Z',ends_at_exclusive='2028-01-01T00:00:00Z',handover_deadline_at='2027-01-02T00:00:00Z')
    candidate={**previous,'subject':'Придуманный объект','deposit_minor':0,'monthly_amount_minor':99999,'payment_day':1,'late_policy_preset':'standard'}
    result=run([('user',f'На {duration} месяцев'),('assistant','Все условия собраны'),('user','Начало аренды '+text)],candidate,previous,zone)
    stamp=lambda d:d.astimezone(ZoneInfo('UTC')).isoformat().replace('+00:00','Z')
    start=datetime(2028,month,1,tzinfo=ZoneInfo(zone))
    end_month=2028*12+month-1+duration
    end=datetime(end_month//12,end_month%12+1,1,tzinfo=ZoneInfo(zone))
    assert result['terms']['starts_at']==stamp(start)
    assert result['terms']['ends_at_exclusive']==stamp(end)
    for key in ('subject','monthly_amount_minor','deposit_minor','payment_day','late_policy_preset'):
        assert result['terms'][key]==previous[key]
    assert 'handover_deadline_at' not in result['terms'] and not result['ready_for_generation']


def test_impossible_explicit_start_is_a_conflict_not_silent_success():
    previous=dict(starts_at='2027-01-01T00:00:00Z',ends_at_exclusive='2027-07-01T00:00:00Z')
    result=run([('user','На 6 месяцев'),('assistant','Все условия собраны'),('user','Начало аренды 31 февраля 2027')],previous,previous)
    assert not result['ready_for_generation']
    assert any(c['path']=='/terms/starts_at' for c in result['conflicting_fields'])
