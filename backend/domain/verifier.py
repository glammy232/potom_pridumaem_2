"""Bounded BFS verifier with replayable traces, SCC checks and mandatory-time liveness.

Scope: fixed DSL 0.2 template registry; a finite funding model (no arbitrary code).
See docs/verifier-model.md before interpreting valid as a guarantee.
"""
from collections import deque
from bisect import bisect_right
from functools import lru_cache
from dataclasses import asdict
from time import perf_counter
from pydantic import ValidationError

from shared.models import ContractSnapshot, VerificationResult, VerificationIssue, Counterexample, CounterexampleStep, AnalysisLimits, EngineEvent, canonical_hash
from . import engine


def verify_contract(snapshot: ContractSnapshot | dict, *, limits: AnalysisLimits | None = None) -> VerificationResult:
    start = perf_counter()
    limits = limits or AnalysisLimits()
    contract_id, version = (snapshot.contract_id, snapshot.version) if isinstance(snapshot, ContractSnapshot) else (snapshot.get('contract_id', 'invalid'), snapshot.get('version', 1))
    digest = None
    states = {}; parents = {}; edges = {}; timer_edges = {}; count_edges = 0

    def report(error=None):
        return VerificationResult(valid=error is None, contract_id=contract_id, version=version, dsl_sha256=digest,
            errors=[error] if error else [], states_explored=len(states), transitions_explored=count_edges,
            elapsed_ms=int((perf_counter() - start) * 1000), limits=limits)

    try:
        c = ContractSnapshot.model_validate(snapshot.model_dump() if isinstance(snapshot, ContractSnapshot) else snapshot)
    except (ValueError, ValidationError, KeyError) as e:
        return report(VerificationIssue(code='INVALID_SCHEDULE' if 'INVALID_SCHEDULE' in str(e) else 'INVALID_PARTIES' if 'INVALID_PARTIES' in str(e) else 'SCHEMA_INVALID', path='/', message=str(e)[:3000]))
    digest = canonical_hash(c)
    total = sum(p.amount_minor for p in c.payments)
    deposit = c.dsl.terms.deposit_minor if c.dsl.template == 'rental' else 0
    initial_cost = c.payments[0].amount_minor + deposit
    budget = total + deposit + total // 10
    horizon = max([engine.deadline(c)] + [engine.seconds(p.due_at) + 14 * engine.DAY for p in c.payments]) + 8 * engine.DAY
    if c.dsl.template == 'rental':
        horizon = max(horizon, engine.seconds(c.dsl.terms.ends_at_exclusive) + 8 * engine.DAY)

    # Finite funding regions are defined by outstanding-payment/fee thresholds.
    # Exact balances remain in representatives/traces; model_scope states the abstraction limits.
    @lru_cache(maxsize=4096)
    def thresholds(statuses):
        values = {0}; cumulative = 0
        for i, status in enumerate(statuses):
            if status not in ('pending', 'overdue'):
                continue
            amount = c.payments[i].amount_minor
            cumulative += amount
            values.add(cumulative)
            if c.dsl.template == 'rental' and c.dsl.terms.late_policy_preset == 'standard':
                for day in range(4, 14):
                    values.add(cumulative + min(amount * 10 * (day - 3) // 10000, amount // 10))
        return sorted(values)

    def key(s):
        if s.lifecycle in engine.TERMINAL:
            return ('terminal', s.lifecycle)
        funding_region = bisect_right(thresholds(tuple(s.payments)), s.payer)
        return (s.now, funding_region, s.lifecycle, tuple(sorted(s.reserves.items())), tuple(s.payments), s.fulfilled, s.dispute_deadline, s.dispute_used, s.dispute_opened_at, s.resolution, s.cancel_by if not s.fulfilled else None)

    def expired():
        return len(states) > limits.states or count_edges > limits.transitions or (perf_counter() - start) * 1000 >= limits.elapsed_ms

    def counterexample(node, event=None, child=None):
        steps = []
        if event is not None:
            steps.append(CounterexampleStep(event=event, state=engine.state_snapshot(c, child)))
        while parents[node] is not None:
            prev, edge = parents[node]
            steps.append(CounterexampleStep(event=edge, state=engine.state_snapshot(c, states[node])))
            node = prev
        steps.reverse()
        return Counterexample(initial_state=engine.state_snapshot(c, states[node]), steps=steps)

    def fail(code, message, node, event=None, child=None):
        return report(VerificationIssue(code=code, path='/execution', message=message, counterexample=counterexample(node, event, child)))

    queue = deque()
    for funds in sorted({initial_cost, budget}):
        state = engine.initial_state(c, funds).state
        k = key(state)
        if k not in states:
            states[k] = state; parents[k] = None; queue.append(k)
    confirm = {'sale': 'delivery_confirmed', 'service': 'service_accepted', 'rental': 'apartment_handover_confirmed'}[c.dsl.template]
    while queue:
        if expired():
            return report(VerificationIssue(code='ANALYSIS_LIMIT', path='/analysis', message='BFS budget exceeded; launch forbidden'))
        node = queue.popleft(); s = states[node]
        error = engine.invariant_error(c, s)
        if error:
            return fail(*error, node)
        if s.lifecycle in engine.TERMINAL:
            edges[node] = set(); continue
        events = []
        at = engine.time_string(s.now)
        def add(kind, role, payload=None):
            events.append(EngineEvent.model_construct(type=kind, actor_role=role, virtual_time=at, payload=payload or {}))
        if s.lifecycle == 'active' and not s.fulfilled:
            add(confirm, 'payer')
        # Optional rental funding shares the same engine and mandatory timeout exits.
        # Bound representatives to full remaining funding / full free withdrawal.
        if c.dsl.template == 'rental' and s.lifecycle == 'active':
            amount = min(s.payer, engine.advance_capacity(c, s))
            if amount > 0:
                add('advance_reserved', 'payer', {'amount_minor': min(amount, 1_000_000_000)})
            free = engine.withdrawable_advance(c, s)
            if free > 0:
                add('advance_withdrawn', 'payer', {'amount_minor': min(free, 1_000_000_000)})
        for role in ('payer', 'payee'):
            if not s.fulfilled:
                if s.cancel_by != role:
                    add('cancel_requested', role)
                if s.cancel_by is not None and s.cancel_by != role:
                    add('cancel_approved', role)
            if role == 'payer' and s.lifecycle == 'active' and not s.dispute_used and s.reserves:
                add('dispute_opened', role)
            if s.lifecycle == 'disputed':
                for recipient in ('payer', 'payee'):
                    if s.resolution != (role, recipient):
                        add('dispute_resolution_proposed', role, {'recipient_role': recipient})
                if s.resolution and s.resolution[0] != role:
                    add('dispute_resolution_approved', role)
        boundaries = engine.next_boundaries(c, s)
        times = {horizon}
        if boundaries:
            nxt = min(boundaries)
            times.update({nxt, max(s.now, nxt - 1)})
        # Paid-day boundaries expose all penalty thresholds up to mandatory default.
        for i, status in enumerate(s.payments):
            if status == 'overdue':
                due = engine.seconds(c.payments[i].due_at)
                day = (s.now - due) // engine.DAY + 1
                if day <= 14:
                    times.add(due + day * engine.DAY)
                need = c.payments[i].amount_minor + engine.penalty(c, s, i)
                for target in {max(0, need - 1), need, budget}:
                    amount = target - s.payer
                    if 0 < amount <= 1_000_000_000:
                        events.append(EngineEvent(type='funds_added', actor_role='payer', virtual_time=engine.time_string(s.now), payload={'amount_minor': amount}))
        for at in sorted(t for t in times if t > s.now):
            events.append(EngineEvent.model_construct(type='advance_time', actor_role='payer', virtual_time=engine.time_string(at), payload={} ))
        edges[node] = set()
        for event in events:
            if expired():
                return report(VerificationIssue(code='ANALYSIS_LIMIT', path='/analysis', message='BFS budget exceeded; launch forbidden'))
            try:
                result = engine.transition(c, s, event)
            except engine.DomainError:
                continue
            count_edges += 1
            child = result.state
            error = engine.invariant_error(c, child)
            if error:
                return fail(*error, node, event, child)
            if child.now >= horizon and child.lifecycle not in engine.TERMINAL:
                return fail('FUNDS_LOCKED', 'Mandatory timers did not terminate the contract by its maximum supported horizon', node, event, child)
            # Every individual payment can leave its reserve only once on one transition.
            released = [o.reserve_id for o in result.operations if o.type in ('release', 'refund') and o.reserve_id]
            if len(released) != len(set(released)):
                return fail('DOUBLE_SPEND', 'A reserve was paid twice in one transition', node, event, child)
            target = key(child)
            if target not in states:
                states[target] = child; parents[target] = (node, event); queue.append(target)
            edges[node].add(target)
            if event.type == 'advance_time':
                timer_edges.setdefault(node, set()).add(target)

    # Every reachable state needs a terminal exit; this is separate from financial invariants.
    reverse = {k: set() for k in states}
    for source, targets in edges.items():
        for target in targets:
            reverse[target].add(source)
    terminal = {k for k, s in states.items() if s.lifecycle in engine.TERMINAL and not s.reserves}
    reachable = set(terminal); todo = deque(terminal)
    while todo:
        if expired():
            return report(VerificationIssue(code='ANALYSIS_LIMIT', path='/analysis', message='Liveness analysis budget exceeded'))
        node = todo.popleft()
        for previous in reverse[node] - reachable:
            reachable.add(previous); todo.append(previous)
    for node, state in states.items():
        if node not in reachable:
            return fail('FUNDS_LOCKED', 'Reachable state has no terminal release/refund path', node)

    # Iterative Kosaraju: user waiting/proposal cycles are permitted only with an exit.
    # Mandatory-time cycles with outstanding reserves are never permitted.
    visited = set(); order = []
    for root in states:
        if root in visited:
            continue
        stack = [(root, False)]
        while stack:
            if expired():
                return report(VerificationIssue(code='ANALYSIS_LIMIT', path='/analysis', message='SCC analysis budget exceeded'))
            node, leaving = stack.pop()
            if leaving:
                order.append(node); continue
            if node in visited:
                continue
            visited.add(node); stack.append((node, True))
            stack.extend((child, False) for child in edges.get(node, ()) if child not in visited)
    visited.clear()
    for root in reversed(order):
        if expired():
            return report(VerificationIssue(code='ANALYSIS_LIMIT', path='/analysis', message='SCC analysis budget exceeded'))
        if root in visited:
            continue
        component = set(); todo = [root]
        while todo:
            node = todo.pop()
            if node in visited:
                continue
            visited.add(node); component.add(node); todo.extend(reverse[node] - visited)
        cyclic = len(component) > 1 or root in edges.get(root, ())
        outgoing = any(child not in component for node in component for child in edges.get(node, ()))
        if cyclic and not outgoing and any(states[node].reserves for node in component):
            return fail('FUNDS_LOCKED', 'Closed strongly connected component retains reserves', root)
        for node in component:
            if node in timer_edges.get(node, ()) and states[node].reserves:
                return fail('FUNDS_LOCKED', 'Mandatory time makes no progress while holding reserves', node)
    if expired():
        return report(VerificationIssue(code='ANALYSIS_LIMIT', path='/analysis', message='Analysis budget exceeded'))
    return report()


def replay_counterexample(snapshot: ContractSnapshot, trace: Counterexample) -> bool:
    state = engine.restore(snapshot, trace.initial_state)
    if engine.state_snapshot(snapshot, state) != trace.initial_state:
        return False
    for step in trace.steps:
        state = engine.transition(snapshot, state, step.event).state
        if engine.state_snapshot(snapshot, state) != step.state:
            return False
    return True
