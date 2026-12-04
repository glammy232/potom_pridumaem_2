from shared.models import ChatMessage
from backend.interview_facts import ground_interview_facts


def ground(text,terms,previous=None,prior=None):
    messages=[ChatMessage(role=role,content=content) for role,content in (prior or [])]
    messages.append(ChatMessage(role='user',content=text))
    return ground_interview_facts(dict(template='rental',terms=terms,conflicting_fields=[],missing_fields=[],ready_for_generation=False),messages,previous or {})


def test_description_supplies_apartment_but_not_payment_day():
    result=ground('Хочу сдать квартиру на 6 месяцев с ежемесячной оплатой 25 тысяч рублей. Нужен залог и автоматические платежи.',dict(monthly_amount_minor=2500000,payment_day=1))
    assert result['terms']['subject'].casefold()=='квартиру'
    assert result['terms']['monthly_amount_minor']==2500000
    assert 'payment_day' not in result['terms']
    assert 'deposit_minor' not in result['terms']


def test_reply_does_not_erase_previously_collected_fields():
    result=ground('Без залога',dict(deposit_minor=0),dict(subject='Квартира на Ленина',monthly_amount_minor=2500000))
    assert result['terms']==dict(subject='Квартира на Ленина',monthly_amount_minor=2500000,deposit_minor=0)


def test_explicit_payment_day_and_bare_reply_are_preserved():
    assert ground('Оплата 5-го числа',dict(payment_day=5))['terms']['payment_day']==5
    assert ground('Каждого 7 числа',dict(payment_day=7))['terms']['payment_day']==7
    assert ground('8',dict(payment_day=8),prior=[('assistant','Какого числа каждого месяца вносить платёж?')])['terms']['payment_day']==8


def test_no_object_is_fabricated_when_user_does_not_name_it():
    assert 'subject' not in ground('Хочу арендовать на 6 месяцев',{})['terms']


def test_one_rent_payment_as_deposit_is_monthly_amount_not_zero():
    result=ground('один платеж за квартиру',dict(deposit_minor=0),dict(monthly_amount_minor=2500000),prior=[('assistant','Какой размер залога в рублях? Если залог не нужен, укажите 0.')])
    assert result['terms']['deposit_minor']==2500000


def test_two_monthly_payments_as_deposit_and_later_cancellation():
    history=[('user','Плата 25000 рублей в месяц'),('assistant','Какой размер залога?'),('user','Два месячных платежа'),('assistant','Когда передача?')]
    assert ground('Первого января',{},dict(monthly_amount_minor=2500000),prior=history)['terms']['deposit_minor']==5000000
    assert ground('Без залога',dict(deposit_minor=0),dict(monthly_amount_minor=2500000),prior=history)['terms']['deposit_minor']==0


def test_payment_answer_outside_deposit_context_does_not_set_deposit():
    result=ground('Один платеж за квартиру',{},dict(monthly_amount_minor=2500000),prior=[('assistant','Как вы хотите платить?')])
    assert 'deposit_minor' not in result['terms']
