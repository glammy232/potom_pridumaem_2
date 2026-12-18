"""Translate internal DB snapshots to the shared AI contract without trusting client data."""
import os
import logging
from hashlib import sha256
from pathlib import Path
from shared.models.extraction import ExtractionRequest
from ai_adapter.retrieval import VERSION
from ai_adapter import ChatContractExtractor
from ai_adapter.extraction import InvalidExtractionResponse, validate_extraction
from .local_chat_facts import recover_facts,reconcile_price,guard_money_candidates

class BackendChatExtractor:
    def __init__(self, transport):
        # Draft scenarios stay unpublished; no production review override.
        self.extractor = ChatContractExtractor(transport)
        prompt = Path(__file__).parents[1] / 'ai_adapter/prompts/extraction.system.md'
        transport_model=getattr(transport,'model',None)
        self.metadata = dict(model_version=transport_model if isinstance(transport_model,str) else os.getenv('GIGACHAT_INTERVIEW_MODEL') or os.getenv('GIGACHAT_MODEL', 'unknown'),
            prompt_version=sha256(prompt.read_bytes()).hexdigest(), corpus_version=VERSION,
            schema_version='chat-contract-extraction.v1', scenarios='published_only', recovery_policy='explicit-facts-v1')

    async def __call__(self, payload):
        source = payload.sources.model_dump(mode='json')
        listing = source['listing']
        if listing:
            source['listing'] = dict(id=listing['id'], revision=listing['revision'], template=listing['template'],
                title=listing['title'], description=listing.get('description') or '', amount_minor=listing.get('amount_minor'),
                currency='RUB', city=listing.get('city_id'), pricing_mode=listing.get('pricing_mode') or 'fixed')
        current = payload.current_draft
        terms = current['terms']
        provenance = current.get('field_provenance', {})
        request = ExtractionRequest.model_validate({**payload.model_dump(mode='json'), 'sources':source,
            'current_draft':dict(terms=terms, manual_fields=current['manual_fields'],
                field_revisions={k: provenance.get(k, {}).get('revision', 0) for k in terms})})
        method='model'
        try:
            result = await self.extractor.extract(request)
            result,reconciled = reconcile_price(request,result)
            if reconciled:
                scenario,_ = self.extractor._reference(request)
                validate_extraction(request,result,scenario=scenario)
                method='model_with_explicit_facts'
        except (InvalidExtractionResponse, TimeoutError) as error:
            # This is local fact extraction, not another attempt to evade a provider filter.
            # Original sources stay intact; every transferred fact still passes validation.
            scenario,_ = self.extractor._reference(request)
            result = recover_facts(request,scenario_id=scenario.id if scenario else None,scenario_version=scenario.version if scenario else None)
            validate_extraction(request,result,scenario=scenario)
            method='explicit_facts'
            logging.getLogger(__name__).info('Chat extraction recovered request=%s reason=%s method=explicit_facts',request.request_id,type(error).__name__)
        from shared.source_date_guards import invalid_calendar_date, denies_confirmation_deadline
        from shared.models.extraction import NextQuestion
        fields=dict(result.fields)
        blocked=set()
        for key,candidate in fields.items():
            if key.endswith('_at') or key=='ends_at_exclusive':
                quotes=' '.join(e.quote for e in candidate.evidence)
                if invalid_calendar_date(quotes):blocked.add(key)
                if key=='confirmation_deadline_at' and (denies_confirmation_deadline(quotes) or any(denies_confirmation_deadline(m.text) for m in request.sources.messages[-2:])):blocked.add(key)
        if blocked:
            for key in blocked:
                fields[key]=fields[key].model_copy(update={'value':None,'status':'missing','evidence':[],'alternatives':[]})
            key=sorted(blocked)[0]
            result=result.model_copy(update={'fields':fields,'next_question':NextQuestion(field=key,text='Уточните отдельный действительный срок: до какой даты и времени нужно подтвердить выполнение?')})
            scenario,_=self.extractor._reference(request)
            validate_extraction(request,result,scenario=scenario)
        result,money_blocked=guard_money_candidates(request,result)
        if money_blocked:
            scenario,_=self.extractor._reference(request)
            validate_extraction(request,result,scenario=scenario)
        return {**result.model_dump(mode='json'),'extraction_method':method}
