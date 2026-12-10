import pytest
from shared.models import AnalysisLimits
from backend.domain import engine
from backend.domain.verifier import verify_contract


@pytest.mark.parametrize("template", ["sale", "service", "rental"])
def test_good_template_satisfies_verifier_properties(template, make_contract):
    contract = make_contract(template)
    result = verify_contract(contract)

    assert result.valid is True, result.model_dump()
    assert result.errors == []
    assert result.dsl_sha256
    assert result.states_explored > 1
    assert result.transitions_explored > 0


def test_invalid_contract_dict_is_rejected_without_crash():
    broken_snapshot = {
        "contract_id": "bad-1",
        "session_id": "sess-1",
        "version": 1,
        "dsl": {"template": "sale", "terms": {}},
    }
    result = verify_contract(broken_snapshot)

    assert result.valid is False
    assert len(result.errors) >= 1
    assert result.errors[0].code in {"SCHEMA_INVALID", "INVALID_SCHEDULE", "INVALID_PARTIES"}


def test_analysis_limit_fails_closed(make_contract):
    contract = make_contract("sale")
    result = verify_contract(
        contract,
        limits=AnalysisLimits(states=1, transitions=1, elapsed_ms=5000),
    )
    assert result.valid is False
    assert result.errors[0].code == "ANALYSIS_LIMIT"


def test_trap_no_exit_from_active_state_detected(make_contract):
    contract = make_contract("sale")
    original_boundaries = engine.next_boundaries

    def trapped_boundaries(c, state):
        if state.lifecycle == "active":
            return []
        return original_boundaries(c, state)

    engine.next_boundaries = trapped_boundaries
    try:
        result = verify_contract(contract)
    finally:
        engine.next_boundaries = original_boundaries

    assert result.valid is False
    assert result.errors[0].code == "FUNDS_LOCKED"
    assert result.errors[0].counterexample is not None


def test_contract_error_money_leak_detected(make_contract):
    contract = make_contract("service")
    original_transition = engine.transition

    def leaky_transition(c, state, event):
        res = original_transition(c, state, event)
        if event.type == "service_accepted":
            res.state.payee += 10
        return res

    engine.transition = leaky_transition
    try:
        result = verify_contract(contract)
    finally:
        engine.transition = original_transition

    assert result.valid is False
    assert result.errors[0].code == "MONEY_NOT_CONSERVED"
    assert result.errors[0].counterexample is not None


def evaluate_deal_verdicts(cases: list[dict]) -> dict:
    total = len(cases)
    if total == 0:
        return {"total": 0, "correct": 0, "accuracy": 0.0}

    correct = 0
    details = []
    for item in cases:
        res = verify_contract(item["snapshot"])
        is_ok = res.valid is item["expected_valid"]
        if is_ok:
            correct += 1
        details.append({
            "id": item.get("id", "<no-id>"),
            "expected_valid": item["expected_valid"],
            "actual_valid": res.valid,
            "ok": is_ok,
            "error_codes": [e.code for e in res.errors],
        })

    return {
        "total": total,
        "correct": correct,
        "accuracy": correct / total,
        "details": details,
    }


def build_50_deal_cases(make_contract) -> list[dict]:
    cases = []
    templates = ["sale", "service", "rental"]

    # 40 валидных сделок с разными суммами (в копейках)
    for i in range(40):
        tpl = templates[i % len(templates)]
        amount = 100_000 + i * 50_000
        kwargs = {}
        if tpl == "rental":
            kwargs["monthly_amount_minor"] = amount
        else:
            kwargs["amount_minor"] = amount
        cases.append({
            "id": f"valid-{i+1:02d}-{tpl}",
            "snapshot": make_contract(tpl, **kwargs),
            "expected_valid": True,
        })

    # 10 заведомо некорректных сделок (битая схема/пустые terms)
    for j in range(10):
        tpl = templates[j % len(templates)]
        cases.append({
            "id": f"invalid-{j+1:02d}-{tpl}",
            "snapshot": {
                "contract_id": f"bad-{j+1:02d}",
                "session_id": f"sess-{j+1:02d}",
                "version": 1,
                "dsl": {"template": tpl, "terms": {}},
            },
            "expected_valid": False,
        })

    assert len(cases) == 50
    return cases


@pytest.mark.parametrize("idx", range(50))
def test_deal_from_50_set(idx, make_contract):
    cases = build_50_deal_cases(make_contract)
    item = cases[idx]
    res = verify_contract(item["snapshot"])
    assert res.valid is item["expected_valid"], f"Failed on {item['id']}: {res.model_dump()}"


def test_50_deals_verdict_share_threshold(make_contract, capsys):
    cases = build_50_deal_cases(make_contract)
    report = evaluate_deal_verdicts(cases)
    print(f"\nVerdict report: {report['correct']}/{report['total']} ({report['accuracy']:.1%})")
    assert report["total"] == 50
    assert report["accuracy"] >= 0.90
