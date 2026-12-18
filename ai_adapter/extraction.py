"""Read-only extraction from a backend-authorized conversation snapshot."""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
import asyncio
import json
from pathlib import Path

from shared.models.ai import validate_terms
from shared.models.extraction import Evidence, ExtractionRequest, ExtractionResult, ListingEvidence
from .adapter import Transport
from .retrieval import KnowledgeBase, VERSION, MAX_CHUNKS, tokens


class InvalidExtractionResponse(ValueError):
    """The model result cannot be used as extraction candidates."""


class ExtractionRefused(InvalidExtractionResponse):
    """The provider declined the content; do not retry or invent a result."""


@dataclass(frozen=True)
class Scenario:
    id: str
    version: int
    template: str
    tags: frozenset[str]
    interview_chunk: str


class ChatContractExtractor:
    def __init__(self, transport: Transport, *, review_drafts: bool = False, timeout_seconds: float = 30.0):
        self._transport = transport
        self._knowledge = KnowledgeBase(review_drafts=review_drafts)
        self._timeout = timeout_seconds
        directory = Path(__file__).parent
        self._prompt = (directory / 'prompts/extraction.system.md').read_text(encoding='utf-8')
        catalog = json.loads((directory / 'knowledge/scenario-catalog.json').read_text(encoding='utf-8'))
        if catalog['corpus_version'] != VERSION:
            raise ValueError('scenario catalog and runtime corpus are out of sync')
        accepted_statuses = {'published', 'reviewed', 'draft'} if review_drafts else {'published'}
        self._scenarios = [
            Scenario(entry['id'], entry['version'], entry['base_template'],
                     frozenset(tokens(' '.join(entry['tags']))),
                     entry['chunk_ids']['interview'])
            for entry in catalog['scenarios']
            if entry['status'] in accepted_statuses
            and entry['dsl_version'] == '0.2'
            and entry['execution_support'] in ('supported', 'requires_clarification')
        ]

    def _reference(self, request: ExtractionRequest) -> tuple[Scenario | None, dict]:
        ctx = request.trusted_context
        listing = request.sources.listing
        parts = [m.text for m in request.sources.messages]
        if listing:
            parts.extend((listing.title, listing.description))
        query_tokens = tokens(' '.join(parts))
        ranked = [
            (len(query_tokens & scenario.tags), scenario)
            for scenario in self._scenarios if scenario.template == ctx.template
        ]
        matches = [(score, scenario) for score, scenario in ranked if score]
        selected = min(matches, key=lambda hit: (-hit[0], hit[1].id))[1] if matches else None
        chunks = self._knowledge.retrieve(
            'interview', ctx.template,
            signals=['evidence', 'source_max_seq', *(['refresh_preview'] if request.mode == 'refresh_preview' else [])],
        )
        if selected:
            chunks = chunks[:MAX_CHUNKS - 1] + [
                self._knowledge.scenario_chunk('interview', ctx.template, selected.interview_chunk),
            ]
        reference = {
            'corpus_version': VERSION,
            'scenario_id': selected.id if selected else None,
            'scenario_version': selected.version if selected else None,
            'chunk_ids': [c['id'] for c in chunks],
            'chunks': chunks,
        }
        return selected, reference

    async def extract(self, request: ExtractionRequest) -> ExtractionResult:
        scenario, reference = self._reference(request)
        payload = request.model_dump(mode='json')
        payload['rag_context'] = reference
        # Keep the frozen DTO intact; this guide explains money units and ordering.
        payload['source_guide'] = {
            'amount_minor_unit':'integer kopecks, 100 kopecks = 1 RUB',
            'listing_price':'asking price only, never a mutual agreement by itself',
            'messages':'read in ascending seq; sender_id identifies each participant',
            'final_price':'last unambiguous offer accepted by the other participant; cite both messages',
            'short_offer_example':{'offer':'за 3 к давай','acceptance_by_other_sender':'давай','agreed_amount_minor':300000},
            'unknowns':'leave missing and ask one question; do not copy amounts from examples or RAG',
        }
        schema = ExtractionResult.model_json_schema()
        system = self._prompt + '\n\nJSON Schema:\n' + json.dumps(schema, ensure_ascii=False)
        feedback = ''
        async with asyncio.timeout(self._timeout):
            for attempt in range(2):
                structured = getattr(self._transport, 'complete_structured', None)
                user = json.dumps(payload, ensure_ascii=False)
                retry_system = system if not attempt else system + '\nПредыдущий ответ не прошёл проверку формата или источников. Верни только полный JSON по схеме, без Markdown. Скопируй ID, seq, revision и source_hash точно из входных данных; не выдумывай согласие.' + feedback
                raw = await structured(role='extraction', system=retry_system, user=user, schema=schema) if structured else await self._transport.complete(role='extraction', system=retry_system, user=user)
                clean = raw.strip()
                if not clean.startswith(("{", "```")) and "разговоры на чувствительные темы могут быть ограничены" in clean.lower():
                    raise ExtractionRefused("Provider declined extraction")
                if clean.startswith('```json\n') and clean.endswith('```'):
                    clean = clean[8:-3].strip()
                elif clean.startswith('```\n') and clean.endswith('```'):
                    clean = clean[4:-3].strip()
                result = None
                try:
                    result = ExtractionResult.model_validate_json(clean)
                    validate_extraction(request, result, scenario=scenario)
                    return result
                except ValueError:
                    feedback = '\nПроверь обязательные поля, допустимые типы и точные ссылки на исходники.'
                    if result is not None:
                        message_authors={m.id:m.sender_id for m in request.sources.messages}
                        bad_agreements=[key for key,field in result.fields.items() if field.status=='agreed' and {message_authors[e.id] for e in field.evidence if e.source=='message' and e.id in message_authors}!={request.trusted_context.owner_id,request.trusted_context.counterparty_id}]
                        if bad_agreements:
                            feedback='\nПроверка отклонила agreed у полей: '+', '.join(k for k in bad_agreements if k in request.trusted_context.allowed_fields)+'. Для КАЖДОГО такого поля нужны две цитаты: конкретное предложение и его принятие другим участником. Если этих доказательств нет, верни proposed или listing_only; согласие не выдумывай.'
                    if attempt:
                        # Never log model text or validation inputs containing private quotes.
                        raise InvalidExtractionResponse('Invalid extraction response or source evidence') from None
        raise InvalidExtractionResponse('Extraction did not return a result')


def _listing_quotes(listing) -> tuple[str, ...]:
    parts = (listing.title, listing.description, listing.city or '')
    if listing.amount_minor is None:
        return parts
    rubles = Decimal(listing.amount_minor) / 100
    amount = f'{rubles:,.2f}'.replace(',', ' ')
    return (*parts, str(listing.amount_minor), amount, amount.replace('.', ','), amount.removesuffix('.00'))


def validate_extraction(request: ExtractionRequest, result: ExtractionResult, *, scenario: Scenario | None = None) -> None:
    ctx, sources = request.trusted_context, request.sources
    expected_scenario = (scenario.id, scenario.version) if scenario else (None, None)
    if (result.template, result.source_hash) != (ctx.template, sources.source_hash):
        raise ValueError('result template or source hash differs from request')
    if (result.scenario_id, result.scenario_version) != expected_scenario:
        raise ValueError('result scenario differs from trusted retrieval')
    allowed = set(ctx.allowed_fields)
    if set(result.fields) != allowed:
        raise ValueError('one record is required for every allowed field')
    messages = {message.id: message for message in sources.messages}

    def check_evidence(items: Iterable[Evidence]) -> set[str]:
        authors: set[str] = set()
        for evidence in items:
            if not evidence.quote.strip():
                raise ValueError('empty quote')
            if isinstance(evidence, ListingEvidence):
                listing = sources.listing
                if (not listing or (evidence.id, evidence.revision) != (listing.id, listing.revision)
                        or not any(evidence.quote in text for text in _listing_quotes(listing))):
                    raise ValueError('unknown listing evidence')
            else:
                message = messages.get(evidence.id)
                if not message or message.seq != evidence.seq or evidence.quote not in message.text:
                    raise ValueError('unknown message evidence')
                authors.add(message.sender_id)
        return authors

    unresolved = set()
    for key, field in result.fields.items():
        authors = check_evidence(field.evidence)
        for alternative in field.alternatives:
            validate_terms(ctx.template, {key: alternative.value}, partial=True)
            check_evidence(alternative.evidence)
        if field.value is not None:
            validate_terms(ctx.template, {key: field.value}, partial=True)
        if field.status == 'agreed' and (not sources.complete or authors != {ctx.owner_id, ctx.counterparty_id}):
            raise ValueError('agreement requires a complete snapshot and evidence from both parties')
        if field.status == 'listing_only':
            if authors:
                raise ValueError('listing_only may cite only the listing')
            if (key in ('amount_minor', 'monthly_amount_minor') and sources.listing.amount_minor is not None
                    and field.value != sources.listing.amount_minor):
                raise ValueError('listing price candidate differs from the captured price')
        if field.status == 'proposed' and not authors:
            raise ValueError('proposed requires a conversation message')
        if field.status == 'conflict' or (field.status != 'agreed' and key not in request.current_draft.terms):
            unresolved.add(key)
    for condition in result.unsupported_conditions:
        check_evidence(condition.evidence)
    question = result.next_question
    if (question is None and unresolved) or (question is not None and question.field not in unresolved):
        raise ValueError('next_question must target one unresolved field')
