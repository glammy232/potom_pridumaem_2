"""Application layer: permissions, version/hash gates and atomic shared-wallet execution."""
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import select
from shared.models import ContractSnapshot, EngineEvent, SignatureRequest, canonical_hash
from .storage import Store, User, Wallet, Ledger
from .domain import engine


def now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')

def uid():
    return str(uuid4())

def fail(code, message):
    raise engine.DomainError(code, message)

class Service:
    def __init__(self, store: Store, initial_time: str = '2026-12-01T00:00:00Z'):
        self.store = store
        self.initial_time = initial_time

    def clock(self, db):
        return self.store.get(db, 'clock') or {'virtual_time': self.initial_time}

    def deal(self, db, deal_id, user_id, *, owner=False):
        d = self.store.get(db, 'deal:' + deal_id)
        if not d or d.get('deleted_at') or user_id not in (d['creator_id'], d.get('recipient_id')):
            fail('NOT_FOUND', 'Договор не найден')
        if owner and user_id != d['creator_id']:
            fail('FORBIDDEN', 'Действие доступно создателю договора')
        return d

    def can_delete(self, db, d):
        if d.get('simulation_id') or len({a['party_id'] for a in d.get('approvals', [])}) >= 2:
            return False
        return not any(old.get('deal_id') == d['deal_id'] and len({a['party_id'] for a in old.get('approvals', [])}) >= 2 for old in self.store.all(db, 'version'))

    def save(self, db, d, *, terms_origin='manual'):
        if d.get('deal_id'):
            previous = self.store.get(db, 'deal:' + d['deal_id']) or {}
            before, after = previous.get('terms', {}), d.get('terms', {})
            changed = [key for key in set(before) | set(after) if (key in before) != (key in after) or before.get(key) != after.get(key)]
            if terms_origin in ('chat_extraction','interview','listing'):
                # Agreement can upgrade a listing-only value without changing its text.
                supplied = d.get('field_provenance', {})
                changed = list(set(changed) | {k for k in after if supplied.get(k, {}).get('origin') == 'chat_extraction'
                    and supplied.get(k) != previous.get('field_provenance', {}).get(k)})
            metadata_changed = any(previous.get(k) != d.get(k) for k in ('property_address', 'rental_duration_months', 'timezone', 'version'))
            d['draft_revision'] = previous.get('draft_revision', 1) + (1 if previous and (changed or metadata_changed) else 0)
            provenance = deepcopy(previous.get('field_provenance', {}))
            for field in changed:
                provenance[field] = dict(origin=terms_origin, revision=d['draft_revision'])
                if terms_origin in ('chat_extraction','interview','listing'):
                    provenance[field].update(deepcopy(d.get('field_provenance', {}).get(field, {})))
                    provenance[field]['revision'] = d['draft_revision']
            if previous.get('property_address')!=d.get('property_address'):
                provenance['property_address']=dict(origin=terms_origin,revision=d['draft_revision'])
            d['field_provenance'] = provenance
            if not previous or changed or metadata_changed or 'draft_revision' not in previous:
                self.store.put(db, f"draft-revision:{d['deal_id']}:{d['draft_revision']}", 'draft_revision', dict(
                    deal_id=d['deal_id'], owner_id=d['creator_id'], draft_revision=d['draft_revision'],
                    terms=deepcopy(after), field_provenance=deepcopy(provenance), timezone=d['timezone'],
                    contract_version=d['version'], property_address=d.get('property_address'),
                    rental_duration_months=d.get('rental_duration_months'), created_at=now()))
        d['updated_at'] = now()
        self.store.put(db, 'deal:' + d['deal_id'], 'deal', d)
        if d.get('status') == 'completed' and d.get('template') == 'sale' and d.get('marketplace_conversation_id'):
            from .marketplace_storage import MarketplaceStorage
            import sqlalchemy as sa
            t = MarketplaceStorage(self.store).t
            listing_id = db.execute(sa.select(t['conversations'].c.listing_id).where(t['conversations'].c.id == d['marketplace_conversation_id'])).scalar_one_or_none()
            if listing_id:
                db.execute(sa.update(t['listings']).where(t['listings'].c.id == listing_id, t['listings'].c.status == 'published').values(status='archived', revision=t['listings'].c.revision+1))


    def version(self, d, version):
        if d['version'] != version:
            fail('VERSION_CONFLICT', 'Версия договора изменилась')

    def signature_gate(self, db, d, body: SignatureRequest):
        if d.get('offer_closed'):fail('OFFER_CLOSED','Предложение отозвано или отклонено, подписать его нельзя')
        self.version(d, body.expected_version)
        report = d.get('verification')
        if not report or not report['valid'] or not d.get('contract'):
            fail('NOT_VERIFIED', 'Нужна программная проверка окончательной версии договора')
        clock = datetime.fromisoformat(self.clock(db)['virtual_time'])
        start = datetime.fromisoformat(d['contract']['execution_context']['initial_time'])
        if (d['template'] == 'rental' and clock > start) or (d['template'] != 'rental' and clock != start):
            fail('START_TIME_CONFLICT', 'Время эмулятора изменилось после проверки договора. До подписи нужно заново согласовать старт и проверить новую версию')
        if body.dsl_sha256 != report['dsl_sha256'] or canonical_hash(d['contract']) != body.dsl_sha256:
            fail('HASH_CONFLICT', 'Подтверждение относится к другому договору')

    def sign(self, db, d, user_id, body):
        self.signature_gate(db, d, body)
        if d.get('simulation_id'):
            fail('ALREADY_STARTED', 'Исполнение уже началось')
        if user_id == d.get('recipient_id') and not d.get('sent_at'):
            fail('NOT_SENT', 'Договор ещё не отправлен')
        if user_id == d.get('recipient_id') and not d['approvals'] and user_id != d['creator_id']:
            fail('APPROVAL_ORDER', 'Сначала подписывает инициатор')
        if not any(a['party_id'] == user_id for a in d['approvals']):
            full_name=(self.store.get(db,'profile:'+user_id) or {}).get('full_name','')
            if not full_name: fail('PROFILE_NAME_REQUIRED','Заполните фамилию и имя в профиле перед подписью договора')
            d['approvals'].append(dict(party_id=user_id, version=d['version'], dsl_sha256=body.dsl_sha256, approved_at=now(), full_name=full_name))
        if user_id == d['creator_id']:
            d['sent_at'] = d.get('sent_at') or now()
        d['status'] = 'ready' if len(d['approvals']) == 2 else 'awaiting_approval'
        self.save(db, d)
        return d

    def run_state(self, db, run):
        c = ContractSnapshot.model_validate(run['contract'])
        s = engine.State(**deepcopy(run['state']))
        # One shared wallet per account. Stored run balances are historical snapshots only.
        s.payer = db.get(Wallet, c.party('payer').party_id).available_minor
        s.payee = db.get(Wallet, c.party('payee').party_id).available_minor
        s.external_total = s.payer + s.payee + sum(s.reserves.values())
        return c, s

    def save_transition(self, db, run, c, result, event_id):
        s = result.state
        error = engine.invariant_error(c, s)
        if error:
            fail(*error)
        for role in ('payer', 'payee'):
            if not 0 <= getattr(s, role) <= 9223372036854775807:
                fail('INVALID_AMOUNT', 'Баланс выходит за диапазон BIGINT')
            db.get(Wallet, c.party(role).party_id).available_minor = getattr(s, role)
        for sequence,movement in enumerate(result.operations):
            for role in ('payer', 'payee'):
                party = c.party(role)
                available_delta = (movement.amount_minor if movement.to_account == party.wallet_id else 0) - (movement.amount_minor if movement.from_account == party.wallet_id else 0)
                reserved_delta = 0
                if role == 'payer' and movement.reserve_id:
                    reserved_delta = movement.amount_minor if movement.type == 'freeze' else -movement.amount_minor if movement.type in ('release', 'refund') else 0
                if available_delta or reserved_delta or (role == 'payer' and movement.type == 'allocate'):
                    db.add(Ledger(user_id=party.party_id, deal_id=c.contract_id, event_id=event_id, type=movement.type, amount_minor=movement.amount_minor, available_delta=available_delta, reserved_delta=reserved_delta, virtual_time=movement.virtual_time, detail={**asdict(movement),'revision':run['revision']+1,'sequence':sequence}))
        previous=run['state']
        kind='started' if run['revision']==-1 else 'result_confirmed' if s.fulfilled and not previous.get('fulfilled') else s.lifecycle if s.lifecycle!=previous.get('lifecycle') else 'dispute_resolution_proposed' if list(s.resolution or [])!=list(previous.get('resolution') or []) and s.resolution is not None else 'payment_overdue' if s.payments.count('overdue')>previous.get('payments',[]).count('overdue') else None
        if kind:
            self.store.put(db,f"run-history:{run['simulation_id']}:{run['revision']+1}",'run_history',dict(simulation_id=run['simulation_id'],revision=run['revision']+1,event_id=event_id,type=kind,virtual_time=engine.time_string(s.now)))
        run['state'] = asdict(s); run['revision'] += 1
        self.store.put(db, 'run:' + run['simulation_id'], 'run', run)
        d = self.store.get(db, 'deal:' + c.contract_id)
        d['status'] = s.lifecycle
        self.save(db, d)

    def accept_and_start(self, db, d, user_id, body):
        if user_id != d.get('recipient_id'):
            fail('FORBIDDEN', 'Подписать и начать сделку может только получатель договора')
        self.sign(db, d, user_id, body)
        self.start(db, d, user_id, body, second_signature=True)
        return self.store.get(db, 'deal:' + d['deal_id'])

    def start(self, db, d, user_id, body, *, second_signature=False):
        self.signature_gate(db, d, body)
        if len(d['approvals']) != 2 or len({a['party_id'] for a in d['approvals']}) != 2:
            fail('APPROVALS_REQUIRED', 'Нужны две разные подписи на одну версию')
        if any(a['version'] != d['version'] or a['dsl_sha256'] != body.dsl_sha256 for a in d['approvals']):
            fail('APPROVALS_REQUIRED', 'Подписи устарели')
        if d.get('simulation_id'):
            fail('SIMULATION_EXISTS', 'Исполнение уже существует')
        c = ContractSnapshot.model_validate(d['contract'])
        if c.party('payer').party_id != user_id and not (second_signature and user_id==d.get('recipient_id')):
            fail('PAYER_START_REQUIRED', 'Запустить договор и зарезервировать деньги может только плательщик')
        clock = self.clock(db)['virtual_time']
        if d['template'] == 'rental':
            if engine.seconds(clock) > engine.seconds(c.execution_context.initial_time):
                fail('START_TIME_PASSED', 'Дата начала уже прошла по виртуальным часам. Нужна новая версия договора с согласованной датой')
        elif clock != c.execution_context.initial_time:
            fail('START_TIME_CONFLICT', 'Виртуальное время отличается от согласованного старта; нужна новая проверенная версия')
        payer = db.get(Wallet, c.party('payer').party_id)
        payee = db.get(Wallet, c.party('payee').party_id)
        required=c.payments[0].amount_minor+(c.dsl.terms.deposit_minor if c.dsl.template=='rental' else 0)
        if payer.available_minor<required:
            rubles=f'{required/100:,.2f}'.replace(',', ' ')
            fail('INSUFFICIENT_FUNDS', f'Для запуска нужно {rubles} ₽ в кошельке плательщика. Пополните его и повторите подписание; вторая подпись пока не сохранена.' if second_signature else f'Для запуска нужно {rubles} ₽ в кошельке плательщика. Пополните кошелёк.')
        result = engine.initial_state(c, payer.available_minor, payee.available_minor, activation_time=clock)
        run = dict(simulation_id=uid(), deal_id=d['deal_id'], contract=d['contract'], revision=-1, state=asdict(result.state))
        d['simulation_id'] = run['simulation_id']; self.save(db, d)
        self.save_transition(db, run, c, result, 'start:' + run['simulation_id'])
        return self.run_view(db, run)

    def run_view(self, db, run):
        c, s = self.run_state(db, run)
        allowed = []
        confirm = {'sale': 'delivery_confirmed', 'service': 'service_accepted', 'rental': 'apartment_handover_confirmed'}[c.dsl.template]
        for role in ('payer', 'payee'):
            for kind in (confirm, 'advance_time', 'dispute_opened', 'dispute_resolution_approved'):
                try:
                    engine.transition(c, s, EngineEvent(type=kind, actor_role=role, virtual_time=engine.time_string(s.now)))
                    allowed.append(dict(type=kind, actor_role=role))
                except engine.DomainError:
                    pass
            if s.lifecycle == 'disputed':
                allowed.append(dict(type='dispute_resolution_proposed', actor_role=role))
        if c.dsl.template == 'rental' and s.lifecycle == 'active':
            if min(s.payer, engine.advance_capacity(c, s)) > 0:
                allowed.append(dict(type='advance_reserved', actor_role='payer'))
            if engine.withdrawable_advance(c, s) > 0:
                allowed.append(dict(type='advance_withdrawn', actor_role='payer'))
        rows=db.scalars(select(Ledger).where(Ledger.deal_id==c.contract_id).order_by(Ledger.virtual_time.desc(),Ledger.created_at.desc(),Ledger.id.desc()))
        operations={}
        for row in rows:
            movement={**row.detail,'event_id':row.event_id}
            key=canonical_hash(movement)
            operations.setdefault(key,dict(id=key,**movement))
        history=sorted((h for h in self.store.all(db,'run_history') if h['simulation_id']==run['simulation_id']),key=lambda h:h['revision'])
        snapshot = engine.state_snapshot(c, s).model_dump(mode='json')
        remaining_advance = s.reserves.get('advance', 0)
        for i, payment in enumerate(snapshot['payments']):
            cover = min(remaining_advance, c.payments[i].amount_minor) if payment['status'] in ('pending', 'overdue') else 0
            payment['advance_covered_minor'] = cover
            remaining_advance -= cover
        return dict(payer_party_id=c.party('payer').party_id, advance_capacity_minor=engine.advance_capacity(c, s), withdrawable_advance_minor=engine.withdrawable_advance(c, s), history=history,operations=list(operations.values()),simulation_id=run['simulation_id'], deal_id=run['deal_id'], revision=run['revision'], state=snapshot, allowed_events=allowed)

    def public_run(self, response, user_id):
        # Also sanitize historical idempotency responses created before privacy filtering.
        value = deepcopy(response)
        state = value['state']
        state['wallets'] = [w for w in state['wallets'] if w['party_id'] == user_id]
        state.pop('external_total_minor', None)
        state.pop('state_id', None)
        payer_id = value.pop('payer_party_id', None) or next((r['owner_party_id'] for r in state['reserves']), None)
        if payer_id is None and len(response['state']['wallets']) == 2:
            payer_id = response['state']['wallets'][0]['party_id']
        value['viewer_party_id'] = user_id
        # Fresh views always carry payer_party_id; legacy replies can recover it from reserves.
        value['viewer_role'] = 'payer' if payer_id == user_id else 'payee'
        if payer_id != user_id:
            # Availability of a funding action must not reveal the payer's wallet either.
            value['allowed_events'] = [e for e in value.get('allowed_events', [])
                                       if e['type'] not in ('advance_reserved', 'advance_withdrawn')]
            value.pop('advance_capacity_minor', None)
            value.pop('withdrawable_advance_minor', None)
        return value

    def advance_all(self, db, target, event_id):
        current = self.clock(db)['virtual_time']
        if engine.seconds(target) < engine.seconds(current):
            fail('TIME_REVERSED', 'Виртуальное время нельзя вернуть назад')
        # All contracts share a single demo clock. Process inter-contract deadlines in order.
        while True:
            active = [r for r in self.store.all(db, 'run') if r['state']['lifecycle'] not in engine.TERMINAL]
            boundaries = []
            for r in active:
                c, s = self.run_state(db, r)
                for at in engine.next_boundaries(c, s):
                    if at <= engine.seconds(target):
                        priority = 0 if s.lifecycle == 'disputed' else 1 if not s.fulfilled and at == engine.deadline(c) else 2
                        boundaries.append((at, priority, r['simulation_id'], r))
            if not boundaries:
                break
            at, _, _, run = min(boundaries, key=lambda x: x[:3])
            c, s = self.run_state(db, run)
            result = engine.transition(c, s, EngineEvent(type='advance_time', actor_role='payer', virtual_time=engine.time_string(at)))
            self.save_transition(db, run, c, result, event_id)
        for run in self.store.all(db, 'run'):
            if run['state']['lifecycle'] in engine.TERMINAL:
                continue
            c, s = self.run_state(db, run)
            result = engine.transition(c, s, EngineEvent(type='advance_time', actor_role='payer', virtual_time=target))
            if result.state != s:
                self.save_transition(db, run, c, result, event_id)
        self.store.put(db, 'clock', 'context', dict(virtual_time=target))

    def event(self, db, run, user_id, body):
        original = self.store.get(db, f'event:{run["simulation_id"]}:{body.event_id}')
        body_hash = canonical_hash(dict(user_id=user_id, **body.model_dump()))
        if original:
            if original['body_hash'] != body_hash:
                fail('IDEMPOTENCY_CONFLICT', 'event_id уже использован с другим содержимым')
            return original['response']
        if run['revision'] != body.expected_revision:
            fail('REVISION_CONFLICT', 'Состояние исполнения изменилось')
        c, s = self.run_state(db, run)
        role = next((p.role for p in c.parties if p.party_id == user_id), None)
        if role is None:
            fail('FORBIDDEN', 'Нет доступа к исполнению')
        if body.type == 'advance_time':
            self.advance_all(db, body.virtual_time, body.event_id)
            run = self.store.get(db, 'run:' + run['simulation_id'])
        else:
            if body.virtual_time != self.clock(db)['virtual_time']:
                fail('TIME_CONFLICT', 'Сначала явно продвиньте общее виртуальное время')
            result = engine.transition(c, s, EngineEvent(type=body.type, actor_role=role, virtual_time=body.virtual_time, payload=body.payload))
            self.save_transition(db, run, c, result, body.event_id)
        response = self.run_view(db, run)
        self.store.put(db, f'event:{run["simulation_id"]}:{body.event_id}', 'event', dict(body_hash=body_hash, response=response))
        return response

    def finance(self, db, user_id):
        clock = self.clock(db)['virtual_time']
        reserved = 0; incoming_reserved = 0; upcoming = []; reserves = []
        for d in self.store.all(db, 'deal'):
            if user_id not in (d['creator_id'], d.get('recipient_id')) or not d.get('contract') or len(d['approvals']) != 2:
                continue
            c = ContractSnapshot.model_validate(d['contract'])
            payer = c.party('payer').party_id == user_id
            run = self.store.get(db, 'run:' + d['simulation_id']) if d.get('simulation_id') else None
            s = engine.State(**run['state']) if run else None
            if s:
                for key, amount in s.reserves.items():
                    if payer:
                        reserved += amount
                        reserves.append(dict(deal_id=d['deal_id'], reserve_id=key, kind=engine.reserve_kind(key), amount_minor=amount))
                    elif engine.reserve_kind(key) == 'payment':
                        incoming_reserved += amount
            if d['status'] not in ('active', 'ready', 'disputed'):
                continue
            advance = s.reserves.get('advance', 0) if s else 0
            for i, p in enumerate(c.payments):
                if s and s.payments[i] in ('paid', 'cancelled'):
                    continue
                amount = p.amount_minor
                if not s and i == 0 and c.dsl.template == 'rental' and payer:
                    amount += c.dsl.terms.deposit_minor
                cover = s.reserves.get(p.payment_id, 0) if s else 0
                allocated = min(advance, max(0, p.amount_minor - cover))
                cover += allocated
                advance -= allocated
                conditional = c.dsl.template != 'rental' or bool(s and not s.fulfilled and i == 0)
                due = engine.time_string(engine.deadline(c)) if conditional else p.due_at
                fee = engine.penalty(c, s, i) if s and s.payments[i] == 'overdue' else 0
                upcoming.append(dict(id=f'{d["deal_id"]}:{p.payment_id}', deal_id=d['deal_id'], payment_id=p.payment_id, title=d['title'], amount_minor=amount + fee, reserved_minor=cover, advance_covered_minor=allocated,
                    direction='outgoing' if payer else 'incoming', due_at=due, conditional=conditional, blocked=d['status'] == 'disputed', status=s.payments[i] if s else 'not_started'))
        upcoming.sort(key=lambda e: (e['blocked'], e['due_at'], e['id']))
        available = db.get(Wallet, user_id).available_minor
        horizon = engine.seconds(clock) + 7 * engine.DAY
        needing = [e for e in upcoming if e['direction'] == 'outgoing' and not e['blocked'] and engine.seconds(e['due_at']) <= horizon]
        required = sum(max(0, e['amount_minor'] - e['reserved_minor']) for e in needing)
        balance = available; fund_by = None
        for e in needing:
            balance -= max(0, e['amount_minor'] - e['reserved_minor'])
            if balance < 0 and fund_by is None:
                fund_by = e['due_at']
        return dict(as_of=clock, currency='RUB', available_minor=available, reserved_minor=reserved, incoming_reserved_minor=incoming_reserved, reserves=reserves, events=upcoming,
            funding=dict(horizon_days=7, required_minor=required, shortfall_minor=max(0, required - available), fund_by=fund_by), demo=True)
