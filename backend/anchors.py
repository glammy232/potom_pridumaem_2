"""Server orchestration anchors. Agents repair drafts; Backend guards meaning and money."""
import asyncio
import json
from pydantic import ValidationError
from shared.models import (
    AiAdapter, AiInterviewResult, AiComposeResult, ChatMessage, DraftState, InterviewRequest, InterviewResult,
    GenerationRequest, GenerationResult, CritiqueResult, ConflictingField, RepairContext, ValidationDiagnostic, build_snapshot, canonical_hash,
)
from .ai_adapter import FixtureAi
from .domain.verifier import verify_contract


def decode(raw):
    if isinstance(raw, str):
        return json.loads(raw)
    return raw.model_dump(mode='json') if hasattr(raw, 'model_dump') else raw


def diagnostics(error: ValueError) -> list[ValidationDiagnostic]:
    error = getattr(error, "validation_error", error)
    if isinstance(error, ValidationError):
        return [ValidationDiagnostic(code='SCHEMA_INVALID', path='/' + '/'.join(str(part).replace('~', '~0').replace('/', '~1') for part in item['loc']), message=item['msg'][:2000]) for item in error.errors()]
    return [ValidationDiagnostic(code='SCHEMA_INVALID', path='/', message=str(error)[:2000])]


def limited_raw(raw):
    if raw is None:
        return None
    try:
        return (raw if isinstance(raw, str) else json.dumps(decode(raw), ensure_ascii=False))[:4000]
    except (ValueError, TypeError):
        return None


async def chat_step(request: InterviewRequest, *, ai: AiAdapter | None = None, interview_context: dict | None = None) -> InterviewResult:
    ai = ai or FixtureAi()
    history = [*request.history, ChatMessage(role='user', content=request.user_message)]
    draft = DraftState(property_address=request.property_address, rental_duration_months=request.rental_duration_months, session_id=request.session_id, contract_id=request.contract_id, template=request.template, terms=request.terms, conflicting_fields=request.conflicting_fields, execution_context=request.execution_context, creator_role=request.creator_role)
    draft._interview_context=interview_context
    raw = await ai.interview(history, draft)
    result = AiInterviewResult.model_validate(decode(raw))
    if result.template != request.template:
        raise ValueError('AI attempted to change template')
    output=InterviewResult(session_id=request.session_id, **result.model_dump())
    output._active_question=getattr(raw,'_active_question',None)
    return output


async def generate_and_verify(request: GenerationRequest, *, ai: AiAdapter | None = None) -> GenerationResult:
    ai = ai or FixtureAi()
    trace = dict(model=getattr(ai, 'model_name', 'external-adapter'), mode=request.mode,
        prompt_version='fixture-v1' if isinstance(ai, FixtureAi) else getattr(ai, 'prompt_version', None),
        llm_calls=0 if isinstance(ai, FixtureAi) else None, adapter_calls=0, input_tokens=None, output_tokens=None, repair_history=[])
    repair = None
    max_attempts = request.max_repair_attempts if request.mode == 'multi_agent' else 0
    for attempt in range(max_attempts + 1):
        # Never attach a preceding draft's report to a new invalid draft.
        raw = None; draft = None; contract = None; verification = None
        critique = CritiqueResult(status='not_run')
        errors = []
        stage = 'compose'
        try:
            trace['adapter_calls'] += 1
            raw = await ai.compose(request.deal_spec.model_copy(deep=True), repair=repair)
            draft = AiComposeResult.model_validate(decode(raw))
            if draft.status == 'failed':
                return GenerationResult(status='failed', explanation='AI compose unavailable', attempts=attempt, trace=trace)
            stage = 'terms_match'
            if draft.template != request.deal_spec.template:
                errors.append(ValidationDiagnostic(code='TERMS_MISMATCH', path='/template', message='Restore the agreed template; changing it requires user consent.'))
            for field in sorted(set(draft.terms) | set(request.deal_spec.terms)):
                if canonical_hash(draft.terms.get(field)) != canonical_hash(request.deal_spec.terms.get(field)):
                    errors.append(ValidationDiagnostic(code='TERMS_MISMATCH', path='/terms/' + field, message='Restore the value from the confirmed DealSpec. Do not invent a replacement.'))
            if not errors:
                stage = 'snapshot_validation'
                contract = build_snapshot(template=draft.template, terms=draft.terms, contract_id=request.contract_id, session_id=request.session_id,
                    version=request.version, parties=request.parties, context=request.execution_context, property_address=request.property_address)
                stage = 'verification'
                verification = await asyncio.to_thread(verify_contract, contract)
                if request.mode == 'multi_agent':
                    stage = 'critique'
                    trace['adapter_calls'] += 1
                    raw_critique = await ai.critique(request.deal_spec.model_copy(deep=True), contract.model_copy(deep=True), verification.model_copy(deep=True))
                    critique = CritiqueResult.model_validate(decode(raw_critique))
                if any(i.status == 'open' and i.requires_user_clarification for i in critique.issues):
                    known = {f'/terms/{name}' for name in request.deal_spec.terms}
                    conflicts = {}
                    for issue in critique.issues:
                        if issue.status == 'open' and issue.requires_user_clarification and issue.path in known:
                            conflicts[issue.path] = ConflictingField(path=issue.path, message=issue.message)
                    return GenerationResult(status='needs_clarification', explanation='Clarify substantive conditions with the user before approval.', conflicting_fields=list(conflicts.values()), attempts=attempt, trace=trace, critique=critique)
                blocking = any(i.severity == 'blocking' and i.status == 'open' for i in critique.issues)
                if verification.valid and not blocking:
                    return GenerationResult(status='verified', contract=contract, verification=verification, critique=critique, explanation=draft.explanation, attempts=attempt, trace=trace)
                # Rewriting a contract to evade the analysis budget is not an allowed repair.
                if any(e.code == 'ANALYSIS_LIMIT' for e in verification.errors):
                    return GenerationResult(status='rejected', contract=contract, verification=verification, critique=critique, explanation='Analysis budget exceeded; automatic semantic changes are forbidden.', attempts=attempt, trace=trace)
        except (ValueError, ValidationError) as error:
            errors = diagnostics(error)
            if stage == "compose" and raw is None:
                raw = getattr(error, "raw_output", None)
        except Exception:
            return GenerationResult(status='failed', explanation='AI adapter unavailable', attempts=attempt, trace=trace)

        trace['repair_history'].append(dict(attempt=attempt, stage=stage, validation_errors=[e.model_dump() for e in errors],
            verification_valid=verification.valid if verification is not None else None,
            verification_codes=[e.code for e in verification.errors] if verification is not None else [],
            critique_status=critique.status, critique_issues=[issue.model_dump() for issue in critique.issues]))
        if attempt == max_attempts:
            return GenerationResult(status='rejected', contract=contract, verification=verification, critique=critique,
                validation_errors=errors, explanation='Draft failed after the allowed repair budget.', attempts=attempt, trace=trace)
        repair = RepairContext(attempt=attempt + 1, previous_draft=draft,
            previous_raw_output=limited_raw(raw) if draft is None else None,
            validation_errors=errors, verification=verification, critique=critique if critique.status != 'not_run' else None)
