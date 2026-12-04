"""Boundary checks at the accepted AI patch boundary, independent of provider wording."""
import pytest
from ai_adapter.interview import apply_turn
from shared.models import DraftState, ConflictingField
from backend.interview import recovery_reply, RECOVERY_EXAMPLES


def patch(terms=None,**extra):
    return dict(template='rental',terms=terms or {},assistant_message='Уточните условие.',question_field='property_address',**extra)


def context(terms=None,**extra):
    return dict(draft=dict(template='rental',terms=terms or {},rental_duration_months=6,**extra),execution_context=dict(timezone='UTC'))


def test_missing_price_kind_only_preserves_unrelated_previously_agreed_price():
    previous={'subject':'Ноутбук','amount_minor':4500000}
    data={'draft':{'template':'sale','terms':previous}}
    value={'template':'sale','terms':{},'question_field':'confirmation_deadline_at','assistant_message':'Укажите срок'}
    assert apply_turn(value,data)['terms']==previous
    with pytest.raises(ValueError,match='amount_kind'):
        apply_turn({**value,'money_rubles':{'amount_minor':'7000'}},data)


def test_unrelated_reply_cannot_reinterpret_known_kopecks_as_rubles():
    data=context({'subject':'Квартира','monthly_amount_minor':2500000})
    data['user_message']='Ключи получим 10 марта'
    bad=patch(money_rubles={'monthly_amount_minor':'2500000'})
    with pytest.raises(ValueError,match='money_evidence'):
        apply_turn(bad,data,require_money_evidence=True)
    bad['money_evidence']={'monthly_amount_minor':'2500000'}
    with pytest.raises(ValueError,match='money_evidence'):
        apply_turn(bad,data,require_money_evidence=True)
    same=apply_turn(patch(money_rubles={'monthly_amount_minor':'25000'}),data,require_money_evidence=True)
    assert same['terms']['monthly_amount_minor']==2500000
    data['user_message']='Меняем плату на 30 тысяч рублей'
    corrected=apply_turn(patch(money_rubles={'monthly_amount_minor':'30000'},money_evidence={'monthly_amount_minor':'30 тысяч рублей'}),data,require_money_evidence=True)
    assert corrected['terms']['monthly_amount_minor']==3000000


@pytest.mark.parametrize('months',[0,-1,13,100,True,1.5,'6'])
def test_invalid_duration_cannot_fall_back_to_previous_six_months(months):
    with pytest.raises(ValueError):
        apply_turn(patch(rental_duration_months=months),context(dict(starts_at='2027-01-10T00:00:00Z')))


@pytest.mark.parametrize('field,value',[
    ('monthly_amount_minor',0),('monthly_amount_minor',-1),('monthly_amount_minor',1000000001),
    ('monthly_amount_minor',1.0),('monthly_amount_minor',True),('monthly_amount_minor','2500000'),
    ('deposit_minor',-1),('deposit_minor',1000000001),('deposit_minor',False),
    ('payment_day',0),('payment_day',32),('payment_day',1.5),('payment_day',True),
    ('starts_at','2027-02-29T00:00:00Z'),('starts_at','2027-02-31T00:00:00Z'),
    ('starts_at','2027-03-10'),('starts_at','2027-03-10T00:00:00+05:00'),
    ('starts_at','2027-03-10T00:00:00.001Z'),('late_policy_preset','automatic'),
])
def test_invalid_scalar_patch_never_replaces_agreed_value(field,value):
    with pytest.raises(ValueError):apply_turn(patch({field:value}),context())


@pytest.mark.parametrize('start,months,end',[
    ('2027-01-31T00:00:00Z',1,'2027-02-28T00:00:00Z'),
    ('2028-01-31T00:00:00Z',1,'2028-02-29T00:00:00Z'),
    ('2028-02-29T00:00:00Z',12,'2029-02-28T00:00:00Z'),
    ('2027-12-31T00:00:00Z',1,'2028-01-31T00:00:00Z'),
])
def test_calendar_anniversary_clamps_only_when_day_does_not_exist(start,months,end):
    result=apply_turn(patch(dict(starts_at=start),rental_duration_months=months),context())
    assert result['terms']['ends_at_exclusive']==end


@pytest.mark.parametrize('invalid',[{}, {'path':'/terms/starts_at'}, {'message':'Неясно'}, {'path':'wrong','message':'Неясно'}])
def test_malformed_conflict_is_a_validation_failure_not_a_transport_failure(invalid):
    with pytest.raises(ValueError):apply_turn(patch(conflicting_fields=[invalid]),context())


def test_explicit_clearing_does_not_restore_old_total_price():
    value=dict(template='sale',terms={},amount_kind='unknown',cleared_fields=['amount_minor'],question_field='amount_minor',assistant_message='Какую полную сумму согласуем?')
    result=apply_turn(value,dict(draft=dict(template='sale',terms=dict(subject='Ноутбук',amount_minor=4500000))))
    assert result['terms']==dict(subject='Ноутбук')
    assert '/terms/amount_minor' in result['missing_fields']


@pytest.mark.parametrize('key',list(RECOVERY_EXAMPLES))
def test_recovery_example_is_optional_and_never_accepted_as_a_fact(key):
    template='service' if key in ('acceptance_deadline_at','acceptance_criteria') else 'sale' if key in ('amount_minor','confirmation_deadline_at') else 'rental'
    conflicts=[] if key=='property_address' else [ConflictingField(path='/terms/'+key,message='Нужно уточнить')]
    draft=DraftState(session_id='s',contract_id='c',template=template,terms={},conflicting_fields=conflicts)
    before=draft.model_dump()
    result=recovery_reply(draft)
    assert result['terms']=={} and not result['ready_for_generation']
    assert 'своими словами' in result['assistant_message'] and 'Это только пример' in result['assistant_message']
    assert draft.model_dump()==before


def test_service_unavailability_does_not_blame_user_format():
    draft=DraftState(session_id='s',contract_id='c',template='rental',terms={'subject':'Квартира'})
    result=recovery_reply(draft,unavailable=True)
    assert result['terms']==draft.terms and 'недоступен' in result['assistant_message']
    assert 'например' not in result['assistant_message']


@pytest.mark.parametrize('metadata',[
    dict(clear_duration=True,rental_duration_months=3),
    dict(clear_property_address=True,property_address='г. Екатеринбург, ул. Ленина, д. 10'),
    dict(deposit_months=1,terms={'deposit_minor':0}),
])
def test_contradictory_metadata_must_be_repaired_not_silently_preferred(metadata):
    value=patch();value.update(metadata)
    with pytest.raises(ValueError):apply_turn(value,context({'monthly_amount_minor':2500000}))


@pytest.mark.parametrize('rubles,minor',[('0.01',1),('30000.50',3000050),('10000000',1000000000)])
def test_money_is_converted_by_decimal_arithmetic_not_model_math(rubles,minor):
    result=apply_turn(patch(money_rubles={'monthly_amount_minor':rubles}),context())
    assert result['terms']['monthly_amount_minor']==minor


@pytest.mark.parametrize('rubles',['0.001','-1','0','10000000.01','NaN','Infinity'])
def test_invalid_rubles_cannot_be_rounded_or_clamped(rubles):
    with pytest.raises(ValueError):apply_turn(patch(money_rubles={'monthly_amount_minor':rubles}),context())


def test_local_date_uses_calendar_zone_and_duration_stays_in_that_zone():
    data=context();data['execution_context']['timezone']='Asia/Yekaterinburg'
    result=apply_turn(patch(local_dates={'starts_at':{'value':'2027-03-10T00:00:00'}}),data)
    assert result['terms']['starts_at']=='2027-03-09T19:00:00Z'
    assert result['terms']['ends_at_exclusive']=='2027-09-09T19:00:00Z'


@pytest.mark.parametrize('date',['2027-02-29','2027-02-31','2027-03-28T02:30:00','2027-10-31T02:30:00'])
def test_nonexistent_or_ambiguous_calendar_times_need_clarification(date):
    with pytest.raises(ValueError):
        apply_turn(patch(local_dates={'starts_at':{'value':date,'timezone':'Europe/Berlin'}}),context())


@pytest.mark.parametrize('day',[0,32])
def test_raw_payment_day_is_not_corrected_to_a_neighbour(day):
    with pytest.raises(ValueError):apply_turn(patch(payment_day_input=day),context())
