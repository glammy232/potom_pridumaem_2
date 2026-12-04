"""Pure deterministic transition function shared by execution and verification."""
from __future__ import annotations
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from typing import Literal
from functools import lru_cache

from shared.models.contracts import ContractSnapshot, canonical_hash, dt, stamp
from shared.models.verification import EngineEvent, StateSnapshot

DAY = 86400
TERMINAL = {'completed', 'cancelled', 'defaulted'}

class DomainError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code

@dataclass
class State:
    now: int
    payer: int
    payee: int
    external_total: int
    lifecycle: str = 'active'
    reserves: dict[str, int] = field(default_factory=dict)
    payments: list[str] = field(default_factory=list)
    fulfilled: bool = False
    dispute_deadline: int | None = None
    dispute_used: bool = False
    dispute_opened_at: int | None = None
    resolution: tuple[str, str] | None = None
    cancel_by: str | None = None

@dataclass
class Movement:
    type: str
    amount_minor: int
    from_account: str
    to_account: str
    reserve_id: str | None
    payment_id: str | None
    virtual_time: str

@dataclass
class Transition:
    state: State
    operations: list[Movement]


@lru_cache(maxsize=16384)
def seconds(value: str) -> int:
    return int(dt(value).timestamp())

@lru_cache(maxsize=16384)
def time_string(value: int) -> str:
    return stamp(datetime.fromtimestamp(value, timezone.utc))

def deadline(c: ContractSnapshot) -> int:
    terms = c.dsl.terms
    return seconds(terms.handover_deadline_at if c.dsl.template == 'rental' else terms.confirmation_deadline_at if c.dsl.template == 'sale' else terms.acceptance_deadline_at)

def penalty(c: ContractSnapshot, s: State, index: int) -> int:
    if c.dsl.template != 'rental' or c.dsl.terms.late_policy_preset == 'none' :
        return 0
    cutoff = s.dispute_opened_at if s.lifecycle == 'disputed' and s.dispute_opened_at is not None else s.now
    days = max(0, (cutoff - seconds(c.payments[index].due_at)) // DAY - 3)
    amount = c.payments[index].amount_minor
    return min(amount * 10 * days // 10000, amount // 10)

def reserve_kind(key: str) -> str:
    return key if key in ('deposit', 'advance') else 'payment'


def advance_capacity(c: ContractSnapshot, s: State) -> int:
    if c.dsl.template != 'rental' or s.lifecycle != 'active':
        return 0
    return max(0, sum(p.amount_minor for i, p in enumerate(c.payments)
                      if s.payments[i] in ('pending', 'overdue')) - s.reserves.get('advance', 0))


def withdrawable_advance(c: ContractSnapshot, s: State) -> int:
    if c.dsl.template != 'rental' or s.lifecycle != 'active':
        return 0
    debt = sum(p.amount_minor for i, p in enumerate(c.payments) if s.payments[i] == 'overdue')
    return max(0, s.reserves.get('advance', 0) - debt)


def state_snapshot(c: ContractSnapshot, s: State) -> StateSnapshot:
    return StateSnapshot(state_id=canonical_hash(asdict(s)), lifecycle=s.lifecycle, virtual_time=time_string(s.now),
        wallets=[dict(party_id=c.party(role).party_id, available_minor=getattr(s, role)) for role in ('payer', 'payee')],
        reserves=[dict(reserve_id=key, kind=reserve_kind(key), payment_id=key if reserve_kind(key) == 'payment' else None, owner_party_id=c.party('payer').party_id, beneficiary_party_id=c.party('payee').party_id, amount_minor=value) for key, value in sorted(s.reserves.items())],
        payments=[dict(payment_id=p.payment_id, status=s.payments[i], outstanding_minor=p.amount_minor if s.payments[i] == 'overdue' else 0, accrued_penalty_minor=penalty(c, s, i) if s.payments[i] == 'overdue' else 0) for i, p in enumerate(c.payments)],
        fulfilled=s.fulfilled, dispute_deadline_at=time_string(s.dispute_deadline) if s.dispute_deadline is not None else None,
        dispute_used=s.dispute_used, dispute_opened_at=time_string(s.dispute_opened_at) if s.dispute_opened_at is not None else None, resolution=s.resolution, cancel_requested_by=s.cancel_by, external_total_minor=s.external_total)

def restore(c: ContractSnapshot, snapshot: StateSnapshot) -> State:
    wallets = {w.party_id: w.available_minor for w in snapshot.wallets}
    return State(now=seconds(snapshot.virtual_time), payer=wallets[c.party('payer').party_id], payee=wallets[c.party('payee').party_id], external_total=snapshot.external_total_minor,
        lifecycle=snapshot.lifecycle, reserves={r.reserve_id: r.amount_minor for r in snapshot.reserves}, payments=[p.status for p in snapshot.payments], fulfilled=snapshot.fulfilled,
        dispute_deadline=seconds(snapshot.dispute_deadline_at) if snapshot.dispute_deadline_at else None, dispute_used=snapshot.dispute_used, dispute_opened_at=seconds(snapshot.dispute_opened_at) if snapshot.dispute_opened_at else None, resolution=snapshot.resolution, cancel_by=snapshot.cancel_requested_by)


def initial_state(c: ContractSnapshot, payer: int, payee: int = 0, *, activation_time: str | None = None) -> Transition:
    if min(payer, payee) < 0:
        raise DomainError('INVALID_BALANCE', 'Negative wallet')
    activated = seconds(activation_time or c.execution_context.initial_time)
    agreed = seconds(c.execution_context.initial_time)
    if activated != agreed and (c.dsl.template != 'rental' or activated > agreed):
        raise DomainError('START_TIME_CONFLICT', 'Only rental activation before the agreed start is supported')
    amount = c.payments[0].amount_minor
    deposit = c.dsl.terms.deposit_minor if c.dsl.template == 'rental' else 0
    if payer < amount + deposit:
        raise DomainError('INSUFFICIENT_FUNDS', 'Not enough available funds for full start reserve')
    s = State(activated, payer - amount - deposit, payee, payer + payee, payments=['pending'] * len(c.payments))
    first = c.payments[0].payment_id
    s.reserves[first] = amount; s.payments[0] = 'reserved'
    operations = [Movement('freeze', amount, c.party('payer').wallet_id, f'escrow:{c.contract_id}:{first}', first, first, time_string(s.now))]
    if deposit:
        s.reserves['deposit'] = deposit
        operations.append(Movement('freeze', deposit, c.party('payer').wallet_id, f'escrow:{c.contract_id}:deposit', 'deposit', None, time_string(s.now)))
    return Transition(s, operations)


def next_boundaries(c: ContractSnapshot, s: State) -> list[int]:
    if s.lifecycle in TERMINAL:
        return []
    if s.lifecycle == 'disputed':
        return [s.dispute_deadline] if s.dispute_deadline is not None else []
    result = []
    if not s.fulfilled:
        result.append(deadline(c))
    if c.dsl.template == 'rental':
        result.append(seconds(c.dsl.terms.ends_at_exclusive))
        for i, p in enumerate(c.payments):
            if s.payments[i] == 'pending':
                result.append(seconds(p.due_at))
            elif s.payments[i] == 'overdue':
                result.append(seconds(p.due_at) + 14 * DAY)
    return [t for t in result if t > s.now]


def transition(c: ContractSnapshot, source: State, event: EngineEvent) -> Transition:
    s = replace(source, reserves=source.reserves.copy(), payments=source.payments.copy())
    ops: list[Movement] = []
    target = seconds(event.virtual_time)
    if source.lifecycle in TERMINAL:
        raise DomainError('TERMINAL_STATE', 'Contract is already terminal')
    if target < s.now:
        raise DomainError('TIME_REVERSED', 'Virtual time must move forwards')
    expected_payload = {
        'funds_added': {'amount_minor'}, 'advance_reserved': {'amount_minor'}, 'advance_withdrawn': {'amount_minor'}, 'dispute_resolution_proposed': {'recipient_role'},
        'advance_time': set(), 'delivery_confirmed': set(), 'service_accepted': set(),
        'apartment_handover_confirmed': set(), 'dispute_opened': set(),
        'dispute_resolution_approved': set(), 'cancel_requested': set(), 'cancel_approved': set(),
    }[event.type]
    if set(event.payload) != expected_payload:
        raise DomainError('INVALID_PAYLOAD', 'Event payload does not match event type')

    def movement(kind, amount, from_account, to_account, reserve=None, payment=None):
        if amount:
            ops.append(Movement(kind, amount, from_account, to_account, reserve, payment, time_string(s.now)))

    def release(key, recipient='payee', kind='release'):
        amount = s.reserves.pop(key, 0)
        setattr(s, recipient, getattr(s, recipient) + amount)
        movement(kind, amount, f'escrow:{c.contract_id}:{key}', c.party(recipient).wallet_id, key, key if reserve_kind(key) == 'payment' else None)

    def finish(lifecycle, recipient='payer'):
        for key in sorted(list(s.reserves)):
            release(key, 'payer' if key == 'advance' else recipient, 'refund' if recipient == 'payer' or key == 'advance' else 'release')
        s.payments = [status if status == 'paid' or (lifecycle == 'defaulted' and status == 'overdue') else 'cancelled' for status in s.payments]
        s.lifecycle = lifecycle

    def reserve_payment(p, fee=0):
        advance = min(s.reserves.get('advance', 0), p.amount_minor)
        if s.payer < p.amount_minor - advance + fee:
            return False
        if advance:
            s.reserves['advance'] -= advance
            if not s.reserves['advance']:
                del s.reserves['advance']
            movement('allocate', advance, f'escrow:{c.contract_id}:advance',
                     f'escrow:{c.contract_id}:{p.payment_id}', p.payment_id, p.payment_id)
        remainder = p.amount_minor - advance
        s.payer -= remainder + fee
        s.reserves[p.payment_id] = p.amount_minor
        movement('freeze', remainder, c.party('payer').wallet_id,
                 f'escrow:{c.contract_id}:{p.payment_id}', p.payment_id, p.payment_id)
        release(p.payment_id)
        s.payee += fee
        movement('penalty', fee, c.party('payer').wallet_id, c.party('payee').wallet_id, payment=p.payment_id)
        return True

    def settle_debt():
        if s.lifecycle != 'active':
            return
        for i, p in enumerate(c.payments):
            if s.payments[i] != 'overdue':
                continue
            fee = penalty(c, s, i)
            if reserve_payment(p, fee):
                s.payments[i] = 'paid'

    # Process ALL mandatory boundaries, in priority order, before a same-time user command.
    while s.lifecycle not in TERMINAL:
        boundaries = next_boundaries(c, s)
        if not boundaries or min(boundaries) > target:
            break
        s.now = min(boundaries)
        if s.lifecycle == 'disputed':
            finish('cancelled'); break
        if not s.fulfilled and s.now >= deadline(c):
            finish('cancelled'); break
        if c.dsl.template == 'rental':
            default = any(status == 'overdue' and s.now >= seconds(c.payments[i].due_at) + 14 * DAY for i, status in enumerate(s.payments))
            end = s.now >= seconds(c.dsl.terms.ends_at_exclusive)
            if default or end:
                debt = any(status == 'overdue' for status in s.payments)
                finish('defaulted' if debt else 'completed'); break
            for i, p in enumerate(c.payments):
                if s.payments[i] == 'pending' and s.now >= seconds(p.due_at):
                    if not s.fulfilled:
                        raise DomainError('INVALID_SCHEDULE', 'Recurring payment before handover')
                    if reserve_payment(p):
                        s.payments[i] = 'paid'
                    else:
                        s.payments[i] = 'overdue'
    if s.lifecycle in TERMINAL:
        # User command is suppressed by the mandatory timeout; caller persists this transition.
        return Transition(s, ops)
    s.now = target
    actor, kind = event.actor_role, event.type
    if kind == 'advance_time':
        settle_debt()
        return Transition(s, ops)
    if kind in ('advance_reserved', 'advance_withdrawn'):
        if actor != 'payer' or c.dsl.template != 'rental' or s.lifecycle != 'active':
            raise DomainError('EVENT_NOT_ALLOWED', 'Авансом управляет только арендатор в активной аренде')
        amount = event.payload['amount_minor']
        if type(amount) is not int or not 1 <= amount <= 1_000_000_000:
            raise DomainError('INVALID_AMOUNT', 'Укажите положительную сумму в целых копейках')
        if kind == 'advance_reserved':
            if amount > advance_capacity(c, s):
                raise DomainError('INVALID_AMOUNT', 'Аванс превышает оставшуюся сумму платежей')
            if amount > s.payer:
                raise DomainError('INSUFFICIENT_FUNDS', 'Недостаточно доступных денег в общем кошельке')
            s.payer -= amount
            s.reserves['advance'] = s.reserves.get('advance', 0) + amount
            movement('freeze', amount, c.party('payer').wallet_id, f'escrow:{c.contract_id}:advance', 'advance')
            settle_debt()
        else:
            if amount > withdrawable_advance(c, s):
                raise DomainError('INVALID_AMOUNT', 'Можно вернуть только свободный аванс, без залога и суммы просрочки')
            s.reserves['advance'] -= amount
            if not s.reserves['advance']:
                del s.reserves['advance']
            s.payer += amount
            movement('refund', amount, f'escrow:{c.contract_id}:advance', c.party('payer').wallet_id, 'advance')
    elif kind == 'funds_added':
        amount = event.payload['amount_minor']
        if type(amount) is not int or not 1 <= amount <= 1_000_000_000:
            raise DomainError('INVALID_AMOUNT', 'Top-up must be positive integer kopecks')
        setattr(s, actor, getattr(s, actor) + amount); s.external_total += amount
        movement('top_up', amount, 'demo-funding', c.party(actor).wallet_id)
        settle_debt()
    elif kind in ('delivery_confirmed', 'service_accepted', 'apartment_handover_confirmed'):
        expected = {'sale': 'delivery_confirmed', 'service': 'service_accepted', 'rental': 'apartment_handover_confirmed'}[c.dsl.template]
        if kind != expected or actor != 'payer' or s.fulfilled or s.lifecycle != 'active':
            raise DomainError('EVENT_NOT_ALLOWED', 'Only payer may confirm the expected result once')
        if c.dsl.template == 'rental' and s.now < seconds(c.dsl.terms.starts_at):
            raise DomainError('EVENT_NOT_ALLOWED', 'Rental handover cannot be confirmed before the agreed start')
        release(c.payments[0].payment_id); s.payments[0] = 'paid'; s.fulfilled = True
        if c.dsl.template != 'rental':
            s.lifecycle = 'completed'
    elif kind == 'dispute_opened':
        if s.lifecycle != 'active' or s.dispute_used or not sum(amount for key, amount in s.reserves.items() if key != 'advance'):
            raise DomainError('EVENT_NOT_ALLOWED', 'Dispute requires an existing reserve, once per contract')
        # Optional future funding never becomes part of the disputed collateral.
        release('advance', 'payer', 'refund')
        s.lifecycle = 'disputed'; s.dispute_used = True; s.dispute_opened_at = s.now; s.dispute_deadline = s.now + 7 * DAY
    elif kind == 'dispute_resolution_proposed':
        recipient = event.payload['recipient_role']
        if s.lifecycle != 'disputed' or recipient not in ('payer', 'payee'):
            raise DomainError('EVENT_NOT_ALLOWED', 'No dispute or unknown recipient')
        s.resolution = (actor, recipient)
    elif kind == 'dispute_resolution_approved':
        if s.lifecycle != 'disputed' or not s.resolution or s.resolution[0] == actor:
            raise DomainError('EVENT_NOT_ALLOWED', 'Other party must approve the proposed resolution')
        finish('completed', s.resolution[1])
    elif kind == 'cancel_requested':
        if s.fulfilled:
            raise DomainError('EVENT_NOT_ALLOWED', 'Cancellation only before fulfillment')
        s.cancel_by = actor
    elif kind == 'cancel_approved':
        if s.fulfilled or s.cancel_by is None or s.cancel_by == actor:
            raise DomainError('EVENT_NOT_ALLOWED', 'Other party must approve cancellation before fulfillment')
        finish('cancelled')
    return Transition(s, ops)


def invariant_error(c: ContractSnapshot, s: State) -> tuple[str, str] | None:
    if min(s.payer, s.payee, *s.reserves.values()) < 0:
        return 'NEGATIVE_BALANCE', 'Negative money balance'
    if s.payer + s.payee + sum(s.reserves.values()) != s.external_total:
        return 'MONEY_NOT_CONSERVED', 'Available plus escrow must equal initial money plus explicit top-ups'
    if s.lifecycle in TERMINAL and s.reserves:
        return 'FUNDS_LOCKED', 'Terminal state retains escrow'
    if s.reserves.get('advance', 0) and (c.dsl.template != 'rental' or s.lifecycle != 'active'):
        return 'INVALID_ADVANCE', 'Optional advance only belongs to active rental'
    if s.reserves.get('advance', 0) > sum(p.amount_minor for i, p in enumerate(c.payments) if s.payments[i] in ('pending', 'overdue')):
        return 'INVALID_ADVANCE', 'Advance exceeds unpaid rental obligations'
    for i, p in enumerate(c.payments):
        if s.payments[i] == 'paid' and p.payment_id in s.reserves:
            return 'DOUBLE_SPEND', 'Already-paid payment still has a reserve'
    return None
