"""Private draft refresh: capture -> validate extraction -> preview -> explicit apply.

No production fixture/fallback invents conditions. Plug in app.state.chat_extractor
(an async callable receiving ExtractionInput) when the AI contract is implemented.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from decimal import Decimal
import asyncio
import json
from uuid import uuid4
import sqlalchemy as sa
from pydantic import ValidationError
from shared.models.contracts import TERMS
from shared.models.ai import validate_terms, missing
from .storage import DRAFT_REFRESH
from .draft_refresh_models import ExtractionInput, ExtractionResult
from .marketplace_storage import MarketplaceStorage, StorageError

MAX_SOURCE_MESSAGES = 1000
MAX_SOURCE_BYTES = 120_000
PREVIEW_TTL = timedelta(minutes=15)

def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()

def stamp(value):
    return aware(value).astimezone(timezone.utc).isoformat() if isinstance(value, datetime) else value

def aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value

class DraftRefresh:
    def __init__(self, store, service):
        self.store, self.service = store, service
        self.mp = MarketplaceStorage(store)
        self.context, self.previews = DRAFT_REFRESH['context'], DRAFT_REFRESH['preview']

    def deal(self, db, deal_id, owner):
        d = self.store.get(db, 'deal:' + deal_id)
        if not d or d.get('deleted_at') or d.get('creator_id') != owner or not d.get('marketplace_conversation_id'):
            raise StorageError('DRAFT_NOT_FOUND')
        cid = d['marketplace_conversation_id']
        if not self.mp._actor_is_member(db, self.mp.t['conversation_members'], cid, owner):
            raise StorageError('DRAFT_NOT_FOUND')
        return d

    @staticmethod
    def editable(d):
        return not (d.get('sent_at') or d.get('contract') or d.get('approvals') or d.get('simulation_id')) and d.get('status') in ('draft', 'interviewing', 'rejected')

    def check_editable(self, d):
        if not self.editable(d):
            raise StorageError('DRAFT_NOT_EDITABLE', 'Отправленный или составленный договор требует новой версии.')
        if d.get('busy_until', 0) > datetime.now(timezone.utc).timestamp():
            raise StorageError('BUSY')

    @staticmethod
    def seal(cid, listing, messages, complete):
        content = dict(conversation_id=cid, listing=listing, messages=messages, complete=complete,
                       source_max_seq=max((m['seq'] for m in messages), default=0))
        return {**content, 'source_hash': digest(content)}

    def snapshot(self, db, d):
        cid = d['marketplace_conversation_id']
        conv = db.execute(sa.select(self.mp.t['conversations']).where(self.mp.t['conversations'].c.id == cid)).mappings().one()
        listing = None
        if conv['listing_id']:
            row = db.execute(sa.select(self.mp.t['listings']).where(self.mp.t['listings'].c.id == conv['listing_id'])).mappings().one()
            listing = {k: row[k] for k in ('id', 'revision', 'template', 'title', 'description', 'amount_minor', 'pricing_mode', 'city_id', 'service_mode', 'status')}
        t = self.mp.t['conversation_messages']
        rows = db.execute(sa.select(t).where(t.c.conversation_id == cid, t.c.kind == 'text').order_by(t.c.seq.desc()).limit(MAX_SOURCE_MESSAGES + 1)).mappings().all()
        complete = len(rows) <= MAX_SOURCE_MESSAGES
        messages = [dict(id=m['id'], seq=m['seq'], sender_id=m['sender_id'], sent_at=stamp(m['created_at']), text=m['text']) for m in reversed(rows[:MAX_SOURCE_MESSAGES])]
        if len(json.dumps(dict(listing=listing, messages=messages), ensure_ascii=False).encode()) > MAX_SOURCE_BYTES:
            complete = False
        return self.seal(cid, listing, messages, complete)

    def legacy_snapshot(self, d, source, *, complete=False):
        messages = [dict(id=m['id'], seq=m['seq'], sender_id=m['sender_id'],
                         sent_at=stamp(datetime.fromisoformat((m.get('created_at') or m.get('sent_at')).replace('Z', '+00:00'))), text=m['text'])
                    for m in source.get('messages', []) if m.get('kind', 'text') == 'text']
        return self.seal(d['marketplace_conversation_id'], source.get('listing'), messages, complete)

    def state(self, db, d):
        row = db.execute(sa.select(self.context).where(self.context.c.deal_id == d['deal_id'])).mappings().one_or_none()
        if row:
            return dict(row)
        # Bootstrap from the old frozen sources, NEVER from latest chat on first GET.
        t = self.mp.t['assistant_sessions']
        session = db.execute(sa.select(t).where(t.c.id == d['session_id'], t.c.owner_id == d['creator_id'])).mappings().one_or_none()
        source = session['source_snapshot'] if session else {}
        baseline = self.legacy_snapshot(d, source)
        row = dict(deal_id=d['deal_id'], owner_id=d['creator_id'], conversation_id=d['marketplace_conversation_id'], baseline=baseline, analyzed=None, applied=None, dismissed=None)
        db.execute(self.context.insert().values(**row))
        return row

    @staticmethod
    def watermark_matches(watermark, snapshot):
        return bool(watermark and watermark['source_hash'] == snapshot['source_hash'])

    def status(self, db, d, extractor_available):
        state = self.state(db, d); current = self.snapshot(db, d)
        checked = state['analyzed'] or state['baseline']
        # Compare actual source content; completeness is bookkeeping, not a new message.
        changed = digest([checked.get('listing'), checked.get('messages')]) != digest([current['listing'], current['messages']])
        new_messages = current['source_max_seq'] > checked['source_max_seq']
        listing_changed = checked.get('listing') != current['listing']
        dismissed = self.watermark_matches(state['dismissed'], current)
        latest_preview = db.execute(sa.select(self.previews).where(self.previews.c.deal_id == d['deal_id'], self.previews.c.status == 'completed').order_by(self.previews.c.created_at.desc()).limit(1)).mappings().one_or_none()
        pending = db.execute(sa.select(self.previews.c.id).where(self.previews.c.deal_id == d['deal_id'], self.previews.c.status == 'pending', self.previews.c.expires_at > datetime.now(timezone.utc)).limit(1)).scalar_one_or_none()
        return dict(draft_revision=d.get('draft_revision', 1), has_new_messages=new_messages,
                    latest_preview=self.view(latest_preview) if latest_preview and latest_preview['base_revision'] == d.get('draft_revision', 1) and aware(latest_preview['expires_at']) > datetime.now(timezone.utc) else None,
                    task_status='pending' if pending else 'idle',
                    listing_changed=listing_changed, has_updates=changed and not dismissed,
                    analyzed_source_max_seq=checked['source_max_seq'], latest_source_max_seq=current['source_max_seq'],
                    applied_source_max_seq=(state['applied'] or state['baseline'])['source_max_seq'],
                    notification_key=current['source_hash'], source_complete=current['complete'],
                    can_refresh=self.editable(d) and current['complete'] and extractor_available,
                    extractor_available=extractor_available,
                    field_provenance=deepcopy(d.get('field_provenance', {})))

    def input(self, d, snapshot, request_id):
        manual = [k for k in d['terms'] if d.get('field_provenance', {}).get(k, {}).get('origin', 'manual') == 'manual']
        return ExtractionInput(request_id=request_id, mode='refresh_preview', session_id=d['session_id'], draft_id=d['deal_id'], draft_revision=d.get('draft_revision', 1),
            trusted_context=dict(owner_id=d['creator_id'], counterparty_id=d['marketplace_counterparty_id'], creator_role=d['creator_role'], template=d['template'], timezone=d['timezone'], captured_at=datetime.now(timezone.utc).isoformat(), allowed_fields=list(TERMS[d['template']].model_fields)),
            sources=snapshot, current_draft=dict(terms=deepcopy(d['terms']), manual_fields=manual, field_provenance=deepcopy(d.get('field_provenance', {}))))

    def validate(self, result, d, snapshot):
        result = ExtractionResult.model_validate(result)
        if result.source_hash != snapshot['source_hash'] or result.template != d['template']:
            raise ValueError('Extraction source/template mismatch')
        allowed = TERMS[d['template']].model_fields
        messages = {m['id']: m for m in snapshot['messages']}; listing = snapshot['listing']
        for field, candidate in result.fields.items():
            if field not in allowed:
                raise ValueError('Unsupported field')
            if candidate.value is not None:
                validate_terms(d['template'], {field: candidate.value}, partial=True)
            speakers = set()
            for evidence in candidate.evidence:
                if evidence.source == 'message':
                    m = messages.get(evidence.id)
                    if not m or evidence.revision is not None or (evidence.seq is not None and evidence.seq != m['seq']) or evidence.quote not in m['text']:
                        raise ValueError('Invalid message evidence')
                    speakers.add(m['sender_id'])
                else:
                    if not listing or evidence.id != listing['id'] or evidence.revision != listing['revision']:
                        raise ValueError('Invalid listing evidence')
                    # Quotes must be literal user-facing listing strings, not invented JSON keys.
                    quotes = [str(listing.get(k) or '') for k in ('title', 'description', 'city_id', 'amount_minor')]
                    if listing.get('amount_minor') is not None:
                        rubles = f"{Decimal(listing['amount_minor']) / 100:,.2f}".replace(',', ' ')
                        quotes.extend((rubles, rubles.replace('.', ','), rubles.removesuffix('.00')))
                    if not any(evidence.quote in text for text in quotes):
                        raise ValueError('Invalid listing quote')
            if candidate.status != 'missing' and not candidate.evidence:
                raise ValueError('Known fields require evidence')
            if candidate.status == 'agreed' and speakers != {d['creator_id'], d['marketplace_counterparty_id']}:
                raise ValueError('Agreement requires both participants')
            if candidate.status == 'listing_only' and any(e.source != 'listing' for e in candidate.evidence):
                raise ValueError('Listing-only field has message evidence')
        if result.next_question and result.next_question.field not in allowed:
            raise ValueError('Unknown next question field')
        return result

    def changes(self, d, result):
        changes = []
        for field, candidate in result.fields.items():
            if candidate.status == 'missing' or (field in d['terms'] and d['terms'][field] == candidate.value and candidate.status != 'conflict'):
                continue
            origin = d.get('field_provenance', {}).get(field, {}).get('origin', 'manual' if field in d['terms'] else None)
            changes.append(dict(field=field, previous_value=d['terms'].get(field), candidate_value=candidate.value,
                candidate_status=candidate.status, evidence=[e.model_dump(mode='json') for e in candidate.evidence],
                current_origin=origin, alternatives=candidate.alternatives, requires_confirmation=True,
                selectable=candidate.status == 'agreed'))
        return changes

    @staticmethod
    def view(row):
        return dict(preview_id=row['id'], base_draft_revision=row['base_revision'], status=row['status'],
                    source_hash=row['snapshot']['source_hash'], source_max_seq=row['snapshot']['source_max_seq'],
                    source_complete=row['snapshot']['complete'], changes=row['changes'] or [], result=row['result'],
                    expires_at=stamp(row['expires_at']))

    async def preview(self, owner, deal_id, expected_revision, key, extractor):
        if not key or len(key) > 128:
            raise StorageError('IDEMPOTENCY_KEY_REQUIRED')
        request_hash = digest(dict(expected_revision=expected_revision))
        with self.store.transaction() as db:
            d = self.deal(db, deal_id, owner)
            existing = db.execute(sa.select(self.previews).where(self.previews.c.deal_id == deal_id, self.previews.c.idempotency_key == key)).mappings().one_or_none()
            if existing:
                if existing['request_hash'] != request_hash:
                    raise StorageError('IDEMPOTENCY_CONFLICT')
                if existing['status'] == 'pending':
                    if aware(existing['expires_at']) < datetime.now(timezone.utc): raise StorageError('PREVIEW_EXPIRED')
                    raise StorageError('BUSY')
                if existing['status'] == 'failed': raise StorageError('EXTRACTION_FAILED', 'Разбор не выполнен. Повторите с новым ключом запроса.')
                return self.view(existing)
            self.check_editable(d)
            if d.get('draft_revision', 1) != expected_revision: raise StorageError('REVISION_CONFLICT')
            if extractor is None: raise StorageError('EXTRACTOR_UNAVAILABLE', 'Структурированный разбор ещё не подключён.')
            self.state(db, d); snapshot = self.snapshot(db, d)
            if not snapshot['complete']: raise StorageError('SOURCE_INCOMPLETE', 'Для анализа требуется полная переписка в допустимом размере.')
            now = datetime.now(timezone.utc)
            row = dict(id=str(uuid4()), deal_id=deal_id, idempotency_key=key, request_hash=request_hash,
                       base_revision=expected_revision, status='pending', snapshot=snapshot, result=None, changes=None, apply_result=None,
                       created_at=now, expires_at=now+PREVIEW_TTL)
            db.execute(self.previews.insert().values(**row))
            self.store.put(db, 'refresh-runtime:'+row['id'], 'draft_refresh_runtime', dict(owner_id=owner, metadata=deepcopy(getattr(extractor, 'metadata', {}))))
            payload = self.input(d, snapshot, row['id'])
        try:
            raw = await asyncio.wait_for(extractor(payload), timeout=60)
            result = self.validate(raw, d, snapshot); changes = self.changes(d, result)
        except Exception as error:
            with self.store.transaction() as db:
                db.execute(self.previews.update().where(self.previews.c.id == row['id']).values(status='failed'))
            from ai_adapter.extraction import ExtractionRefused
            if isinstance(error,ExtractionRefused):
                raise StorageError('EXTRACTION_REFUSED','Провайдер AI отказался разбирать содержание объявления или переписки. Проверьте содержание источников. Черновик сохранён.') from error
            raise StorageError('EXTRACTION_FAILED', 'Агент не вернул проверяемый результат. Черновик сохранён.') from error
        with self.store.transaction() as db:
            current = self.deal(db, deal_id, owner)
            blocked = None
            try:
                self.check_editable(current)
            except StorageError as error:
                blocked = error
            if blocked or current.get('draft_revision', 1) != expected_revision:
                db.execute(self.previews.update().where(self.previews.c.id == row['id']).values(status='failed'))
                # Commit failed preview without applying model data.
                conflict = True
            else:
                conflict = False
                row.update(status='completed', result=result.model_dump(mode='json'), changes=changes)
                db.execute(self.previews.update().where(self.previews.c.id == row['id']).values(status='completed', result=row['result'], changes=changes))
                state = self.state(db, current)
                prior = state['analyzed']
                revision_of = lambda snap: (snap.get('listing') or {}).get('revision', 0)
                if not prior or (prior['source_max_seq'] <= snapshot['source_max_seq'] and revision_of(prior) <= revision_of(snapshot)):
                    db.execute(self.context.update().where(self.context.c.deal_id == deal_id).values(analyzed=snapshot))
        if conflict: raise blocked or StorageError('REVISION_CONFLICT')
        return self.view(row)

    def apply(self, db, owner, deal_id, body, key):
        if not key or len(key) > 128: raise StorageError('IDEMPOTENCY_KEY_REQUIRED')
        d = self.deal(db, deal_id, owner)
        row = db.execute(sa.select(self.previews).where(self.previews.c.id == body.preview_id, self.previews.c.deal_id == deal_id)).mappings().one_or_none()
        if not row: raise StorageError('PREVIEW_NOT_FOUND')
        fields = body.selected_fields
        if len(fields) != len(set(fields)): raise StorageError('INVALID_SELECTION')
        fingerprint = digest(dict(preview_id=body.preview_id, fields=sorted(fields), revision=body.expected_revision))
        cached = self.store.get(db, f'refresh-apply:{owner}:{deal_id}:{key}')
        if cached:
            if cached['fingerprint'] != fingerprint: raise StorageError('IDEMPOTENCY_CONFLICT')
            return cached['response']
        if row['status'] == 'applied': raise StorageError('PREVIEW_ALREADY_APPLIED')
        self.check_editable(d)
        if row['status'] != 'completed': raise StorageError('PREVIEW_NOT_READY')
        if aware(row['expires_at']) < datetime.now(timezone.utc): raise StorageError('PREVIEW_EXPIRED')
        if body.expected_revision != row['base_revision'] or body.expected_revision != d.get('draft_revision', 1): raise StorageError('REVISION_CONFLICT')
        choices = {c['field']: c for c in row['changes']}
        if any(f not in choices or not choices[f]['selectable'] for f in fields): raise StorageError('INVALID_SELECTION')
        candidate = deepcopy(d['terms'])
        for field in fields: candidate[field] = choices[field]['candidate_value']
        try:
            validate_terms(d['template'], candidate, partial=True)
            if not missing(d['template'], candidate): validate_terms(d['template'], candidate)
            # Validate rental ordering even when another required field is still missing.
            if d['template'] == 'rental' and all(k in candidate for k in ('starts_at', 'handover_deadline_at', 'ends_at_exclusive')):
                dt = lambda k: datetime.fromisoformat(candidate[k].replace('Z', '+00:00'))
                if not dt('starts_at') < dt('handover_deadline_at') < dt('ends_at_exclusive'): raise ValueError('Invalid rental order')
        except (ValueError, ValidationError, TypeError) as error:
            raise StorageError('INVALID_TERMS', 'Выбранные изменения несовместимы. Уточните условия.') from error
        if fields:
            d['terms'] = candidate
            d['initial_extraction_failed'] = False
            provenance = deepcopy(d.get('field_provenance', {}))
            for field in fields:
                provenance[field] = dict(origin='chat_extraction', extraction_id=row['id'], source_hash=row['snapshot']['source_hash'], evidence=choices[field]['evidence'])
            d['field_provenance'] = provenance
            remaining = [c for c in d.get('conflicting_fields', []) if c.get('path', '').removeprefix('/terms/') not in fields]
            for change in row['changes']:
                if change['candidate_status'] == 'conflict' and change['field'] not in fields and not any(c['path'] == '/terms/'+change['field'] for c in remaining):
                    remaining.append(dict(path='/terms/'+change['field'], message='В переписке есть противоречивые условия.'))
            d.update(missing_fields=[path for path in missing(d['template'], candidate) if path not in {c['path'] for c in remaining}], conflicting_fields=remaining,
                     ready_for_generation=not missing(d['template'], candidate) and not remaining and not row['result']['unsupported_conditions'], active_question=None)
            # Context-dependent UI/prompt state must not survive changed terms.
            for key_to_clear in ('active_question_version', 'active_question_message_count', 'interview_recovery'):
                d.pop(key_to_clear, None)
            from shared.interview_questions import question_for
            unresolved=[c['path'].removeprefix('/terms/') for c in remaining]+[path.removeprefix('/terms/') for path in d['missing_fields']]
            next_field=next(iter(unresolved),None)
            question=question_for(next_field,d['template'],d['creator_role']) if next_field else None
            d['active_question']=dict(field=next_field,choices=None,local_date=None) if next_field else None
            # The previous assistant question may refer to a field just filled by refresh.
            # Keep the new visible question and the context for the next answer in sync.
            message='Выбранные изменения из переписки применены.'
            if question:message+=' '+question
            elif d['ready_for_generation']:message+=' Проверьте условия перед подготовкой договора.'
            elif row['result']['unsupported_conditions']:
                from .interview import unsupported_question
                message+=' '+unsupported_question(row['result']['unsupported_conditions'])
            d.setdefault('messages',[]).append(dict(role='assistant',content=message))
            d['active_question_version']=d['version']
            d['active_question_message_count']=len(d['messages'])
            self.service.save(db, d, terms_origin='chat_extraction')
        db.execute(self.previews.update().where(self.previews.c.id == row['id']).values(status='applied'))
        state = self.state(db, d)
        # No selected fields means only acknowledge analysis, not a new applied snapshot.
        if fields: db.execute(self.context.update().where(self.context.c.deal_id == deal_id).values(applied=row['snapshot']))
        response = dict(terms=d['terms'], draft_revision=d.get('draft_revision', 1), field_provenance=d.get('field_provenance', {}), applied_fields=fields,
                        context=self.status(db, d, True))
        db.execute(self.previews.update().where(self.previews.c.id == row['id']).values(apply_result=response))
        self.store.put(db, f'refresh-apply:{owner}:{deal_id}:{key}', 'draft_refresh_idempotency', dict(fingerprint=fingerprint, response=response))
        return response

    def dismiss(self, db, owner, deal_id, notification_key, key):
        if not key or len(key) > 128: raise StorageError('IDEMPOTENCY_KEY_REQUIRED')
        d = self.deal(db, deal_id, owner)
        cached = self.store.get(db, f'refresh-dismiss:{owner}:{deal_id}:{key}')
        if cached:
            if cached['notification_key'] != notification_key: raise StorageError('IDEMPOTENCY_CONFLICT')
            return cached
        self.check_editable(d); self.state(db, d); snapshot = self.snapshot(db, d)
        if snapshot['source_hash'] != notification_key: raise StorageError('REVISION_CONFLICT')
        db.execute(self.context.update().where(self.context.c.deal_id == deal_id).values(dismissed=snapshot))
        result = dict(notification_key=notification_key, dismissed=True)
        self.store.put(db, f'refresh-dismiss:{owner}:{deal_id}:{key}', 'draft_refresh_idempotency', result)
        return result
