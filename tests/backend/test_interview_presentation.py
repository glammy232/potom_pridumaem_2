from backend.interview import present_interview


def test_partial_reply_asks_only_first_missing_question_without_promising_readiness():
    original={'ready_for_generation':False,'missing_fields':['/terms/deposit_minor','/terms/starts_at'], 'conflicting_fields':[], 'assistant_message':'Всё готово!', 'terms':{'subject':'Квартира'}}
    value=present_interview(original)
    assert value['assistant_message'].count('?')==1
    assert 'залог' in value['assistant_message']
    assert 'готово' not in value['assistant_message']
    assert value['terms']==original['terms'] and original['assistant_message']=='Всё готово!'


def test_conflict_blocks_ready_and_is_resolved_before_missing_fields():
    value=present_interview({'ready_for_generation':False,'missing_fields':['/terms/confirmation_deadline_at'], 'conflicting_fields':[{'path':'/terms/amount_minor','message':'Цена 40 или 45 тысяч? Какой срок?'}]})
    assert value['assistant_message'].count('?')==1
    assert '40 или 45' in value['assistant_message']
    assert 'стоимость' in value['assistant_message']


def test_invented_old_year_cannot_make_multi_year_rental_ready():
    value=present_interview({'template':'rental','terms':{'starts_at':'2023-09-01T00:00:00Z','ends_at_exclusive':'2027-03-01T00:00:00Z'},'ready_for_generation':True,'missing_fields':[],'conflicting_fields':[]})
    assert not value['ready_for_generation']
    assert value['conflicting_fields'][0]['path']=='/terms/starts_at'
    assert value['assistant_message'].count('?')==1


def test_time_context_checks_expired_confirmation_without_changing_terms():
    from backend.interview import apply_time_context
    value={'template':'sale','terms':{'subject':'Ноутбук','amount_minor':10000,'confirmation_deadline_at':'2026-12-01T00:00:00Z'},'missing_fields':[],'conflicting_fields':[],'ready_for_generation':True,'assistant_message':'Готово'}
    result=apply_time_context(value,'2026-12-01T00:00:00Z')
    assert not result['ready_for_generation']
    assert result['terms']==value['terms']
    assert result['conflicting_fields'][0]['path']=='/terms/confirmation_deadline_at'
    assert result['assistant_message'].count('?')==1


def test_unit_rate_never_becomes_total_without_explicit_total_answer():
    from backend.interview import apply_unit_price_guard
    value={'template':'service','terms':{'subject':'Укладка керамогранита','amount_minor':70000000},'ready_for_generation':False,'conflicting_fields':[],'missing_fields':[],'assistant_message':'Готово'}
    value,pending=apply_unit_price_guard(value,'Уложу керамогранит, 7000 рублей за квадратный метр',False)
    assert pending and 'amount_minor' not in value['terms']
    assert '/terms/amount_minor' in value['missing_fields']
    value,pending=apply_unit_price_guard(value,'Площадь 100 м²',pending)
    assert pending
    _,pending=apply_unit_price_guard(value,'Итоговая стоимость 700000 рублей',pending)
    assert not pending


def test_apartment_is_not_a_unit_rate_and_rental_clears_stale_rate_flag():
    from backend.interview import apply_unit_price_guard
    for template in ('rental','sale','service'):
        value={'template':template,'terms':{},'conflicting_fields':[],'missing_fields':[],'ready_for_generation':False}
        result,pending=apply_unit_price_guard(value,'один платеж за квартиру',template=='rental')
        assert not pending
    for text in ('7000 рублей за квадратный метр','7000 руб за кв. м','7000 руб/м²','500 руб за час'):
        value={'template':'service','terms':{'amount_minor':700000},'conflicting_fields':[],'missing_fields':[],'ready_for_generation':False}
        result,pending=apply_unit_price_guard(value,text,False)
        assert pending and 'amount_minor' not in result['terms']
