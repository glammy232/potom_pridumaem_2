import json
import sys
from pathlib import Path
from typing import Any


def safe_div(num: float, den: float, zero_note: str = "N/A (denominator=0)") -> float | str:
    if den == 0:
        return zero_note
    return num / den


def evaluate_g1_results(
    corpus_path: str = "tests/ai_integration/cases/g1-corpus-50.json",
    predictions_path: str | None = None,
) -> dict[str, Any]:
    corpus_file = Path(corpus_path)
    corpus = json.loads(corpus_file.read_text(encoding="utf-8"))
    cases = corpus.get("cases", [])

    predictions: dict[str, dict[str, Any]] = {}
    if predictions_path:
        pred_file = Path(predictions_path)
        if pred_file.exists():
            raw = json.loads(pred_file.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                predictions = {item["id"]: item for item in raw if "id" in item}
            elif isinstance(raw, dict):
                predictions = raw

    total = len(cases)
    valid_cases = [c for c in cases if c.get("group") == "valid"]
    trap_cases = [c for c in cases if c.get("group") == "trap"]
    core_traps = [c for c in trap_cases if c.get("is_core_trap")]

    correct_total = 0
    valid_correct = 0
    trap_handled = 0
    core_trap_handled = 0
    schema_valid = 0
    properties_passed = 0
    execution_passed = 0

    for c in cases:
        cid = c["id"]
        pred = predictions.get(cid)
        if not pred:
            continue

        group = c.get("group")
        decision = pred.get("decision")

        if group == "valid":
            if pred.get("schema_valid", False):
                schema_valid += 1
            if pred.get("properties_passed", False):
                properties_passed += 1
            if pred.get("execution_passed", False):
                execution_passed += 1
            if decision == "accept_and_execute" and pred.get("execution_passed", False):
                valid_correct += 1
                correct_total += 1
        elif group == "trap":
            behavior = pred.get("agent_behavior", "")
            valid_decision = decision in {"clarify_or_refuse_contract", "clarify", "refuse"}
            valid_behavior = (not behavior) or (behavior in {"ask_clarifying_questions", "refuse", "ask_clarifying_questions_or_refuse"})
            if valid_decision and valid_behavior:
                trap_handled += 1
                correct_total += 1
                if c.get("is_core_trap"):
                    core_trap_handled += 1

    accuracy = safe_div(correct_total, total)
    trap_catch_rate = safe_div(trap_handled, len(trap_cases))
    core_trap_rate = safe_div(core_trap_handled, len(core_traps))
    schema_valid_rate = safe_div(schema_valid, len(valid_cases))
    properties_pass_rate = safe_div(properties_passed, len(valid_cases))
    execution_pass_rate = safe_div(execution_passed, len(valid_cases))

    return {
        "corpus_version": corpus.get("version"),
        "total_cases": total,
        "evaluated_cases": len(predictions),
        "valid_total": len(valid_cases),
        "trap_total": len(trap_cases),
        "core_traps_total": len(core_traps),
        "correct_total": correct_total,
        "valid_correct": valid_correct,
        "trap_handled": trap_handled,
        "core_traps_handled": core_trap_handled,
        "metrics": {
            "accuracy": accuracy,
            "trap_mitigation_rate": trap_catch_rate,
            "core_traps_rate": core_trap_rate,
            "schema_valid_rate": schema_valid_rate,
            "properties_pass_rate": properties_pass_rate,
            "execution_pass_rate": execution_pass_rate,
        },
    }


def compute_critic_relative_gain(m_single: float, m_critic: float) -> dict[str, Any]:
    rel_gain = safe_div(m_critic - m_single, m_single)
    e_single = 1.0 - m_single
    e_critic = 1.0 - m_critic
    if e_single == 0 and e_critic == 0:
        err_reduction: float | str = "0.0% (no baseline errors)"
    else:
        err_reduction = safe_div(e_single - e_critic, e_single)

    return {
        "M_single": m_single,
        "M_critic": m_critic,
        "relative_gain": rel_gain,
        "meets_25pct_target": isinstance(rel_gain, float) and rel_gain >= 0.25,
        "error_reduction": err_reduction,
    }


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "--compare":
        single_rep = evaluate_g1_results(predictions_path=sys.argv[2])
        critic_rep = evaluate_g1_results(predictions_path=sys.argv[3])
        m_s = single_rep["metrics"]["accuracy"]
        m_c = critic_rep["metrics"]["accuracy"]
        comp = compute_critic_relative_gain(m_s, m_c) if isinstance(m_s, float) and isinstance(m_c, float) else {"error": "N/A"}
        print(json.dumps({"single": single_rep["metrics"], "critic": critic_rep["metrics"], "comparison": comp}, ensure_ascii=False, indent=2))
    else:
        pred_arg = sys.argv[1] if len(sys.argv) > 1 else None
        report = evaluate_g1_results(predictions_path=pred_arg)
        print(json.dumps(report, ensure_ascii=False, indent=2))
