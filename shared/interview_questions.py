"""Canonical fallback questions when a valid AI patch has an invalid next question."""
QUESTIONS = {
 'property_address':'Укажите полный адрес объекта: населённый пункт, улицу, дом и квартиру, если она есть.',
 'subject': 'Что именно передаётся или выполняется по сделке?',
 'amount_minor': 'Какова полная стоимость сделки в рублях?',
 'monthly_amount_minor': 'Какова ежемесячная плата в рублях?',
 'deposit_minor': 'Какой размер залога в рублях? Если залог не нужен, укажите 0.',
 'confirmation_deadline_at': 'До какой даты и времени покупатель должен подтвердить получение? Укажите часовой пояс.',
 'acceptance_deadline_at': 'До какой даты и времени заказчик должен подтвердить приёмку? Укажите часовой пояс.',
 'acceptance_criteria': 'По каким конкретным критериям заказчик примет результат?',
 'starts_at': 'С какой даты начинается аренда? Укажите год и часовой пояс.',
 'ends_at_exclusive': 'До какой даты длится аренда? Можно вместо даты указать срок в месяцах.',
 'payment_day': 'Какого числа каждого месяца вносить платёж? Выберите день с 1 по 31.',
 'handover_deadline_at': 'До какого времени арендатор должен подтвердить получение ключей? Подтвердить можно сразу в день начала аренды — тогда оплата первого месяца уйдёт арендодателю.',
 'late_policy_preset': 'Какие правила просрочки выбираете: без пени или стандартные — 3 дня без пени, затем 0,1% в день с пределом 10% платежа?',
}


def question_for(field: str, template: str, speaker_role: str | None = None) -> str:
    """Use the authorized speaker, never infer a role from dialogue text."""
    if speaker_role is None:return QUESTIONS[field]
    if field=='subject':
        return {
            ('rental','payer'):'Что вы хотите арендовать?',
            ('rental','payee'):'Что вы сдаёте в аренду?',
            ('sale','payer'):'Что вы покупаете?',
            ('sale','payee'):'Что вы продаёте?',
            ('service','payer'):'Какую работу вы заказываете?',
            ('service','payee'):'Какую работу вы выполните?',
        }[template,speaker_role]
    if field=='confirmation_deadline_at':
        actor='вы должны' if speaker_role=='payer' else 'покупатель должен'
        return f'До какой даты и времени {actor} подтвердить получение товара? Укажите часовой пояс.'
    if field=='acceptance_deadline_at':
        actor='вы должны' if speaker_role=='payer' else 'заказчик должен'
        return f'До какой даты и времени {actor} принять работу? Укажите часовой пояс.'
    if field=='handover_deadline_at':
        actor='вы должны' if speaker_role=='payer' else 'арендатор должен'
        return f'До какого времени {actor} подтвердить получение ключей? Подтвердить можно сразу в день начала аренды — тогда оплата первого месяца уйдёт арендодателю.'
    if field=='acceptance_criteria':
        return 'По каким конкретным критериям вы примете работу?' if speaker_role=='payer' else 'По каким конкретным критериям заказчик примет вашу работу?'
    if field=='payment_day':
        return 'Какого числа каждого месяца вы будете вносить платёж?' if speaker_role=='payer' else 'Какого числа каждого месяца арендатор должен вносить платёж?'
    return QUESTIONS[field]
