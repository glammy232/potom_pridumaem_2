"""Runnable API v1. Fixture AI is explicit; all money and verification are deterministic."""
from __future__ import annotations
import asyncio
import json
import logging
from contextlib import asynccontextmanager, AsyncExitStack
from dataclasses import asdict
from hashlib import sha256
import os
import secrets
import time
from uuid import uuid4
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import select, delete, or_, and_
from sqlalchemy.exc import IntegrityError

from shared.models import *
from shared.models.api import ChangePasswordRequest, ProfileNameRequest, RegistrationCredentials
from .contract_edits import EditTermsRequest,edited_values,edit_error_message
from .storage import Store, User, AuthSession, Wallet, Ledger
from .service import Service, uid, now, fail
from .domain import engine
from .anchors import chat_step, generate_and_verify
from .interview import apply_time_context, time_conflicts, recovery_reply, build_deal_interview_context
from . import home_review
from .ai_adapter import FixtureAi


def create_app(database_url: str | None = None, *, ai=None, initial_time='2026-12-01T00:00:00Z'):
    store = Store(database_url or os.getenv('DATABASE_URL', 'sqlite:///./backend-dev.sqlite3'))
    service = Service(store, initial_time)
    adapter = ai or FixtureAi()
    password_hasher = PasswordHasher()
    # Equalize nonexistent-user login work without storing or exposing this random password.
    dummy_hash = password_hasher.hash(secrets.token_urlsafe(24))
    origins = os.getenv('FRONTEND_ORIGINS', 'http://127.0.0.1:5173,http://localhost:5173').split(',')
    secure_cookie = os.getenv('COOKIE_SECURE', 'false').lower() == 'true'
    requests_by_ip = defaultdict(deque)

    @asynccontextmanager
    async def lifespan(app):
        nonlocal adapter
        store.initialize()
        try:
            async with AsyncExitStack() as stack:
                if ai is None:
                    provider = os.getenv('AI_PROVIDER', 'fixture').strip().lower()
                    if provider == 'gigachat':
                        from ai_adapter import GigaChatAi, open_gigachat
                        transport = await stack.enter_async_context(open_gigachat())
                        app.state.home_review_transport = transport
                        interview_provider = os.getenv("INTERVIEW_PROVIDER", "gigachat").strip().lower()
                        extraction_provider=os.getenv('EXTRACTION_PROVIDER',interview_provider).strip().lower()
                        if extraction_provider not in ('gigachat','deepseek'):
                            raise RuntimeError('EXTRACTION_PROVIDER must be gigachat or deepseek')
                        deepseek_transport=None
                        interview_transport = None
                        if 'deepseek' in (interview_provider,extraction_provider):
                            from ai_adapter.deepseek import open_deepseek
                            deepseek_transport = await stack.enter_async_context(open_deepseek())
                        if interview_provider == "deepseek":
                            interview_transport=deepseek_transport
                        elif interview_provider != "gigachat":
                            raise RuntimeError("INTERVIEW_PROVIDER must be gigachat or deepseek")
                        adapter = GigaChatAi(transport, interview_transport=interview_transport, model_name=os.getenv('GIGACHAT_MODEL', 'GigaChat-2'))
                        from .chat_extraction_adapter import BackendChatExtractor
                        app.state.chat_extractor = BackendChatExtractor(deepseek_transport if extraction_provider=='deepseek' else transport)
                    elif provider == 'deepseek':
                        from ai_adapter import GigaChatAi
                        from ai_adapter.deepseek import open_deepseek
                        transport=await stack.enter_async_context(open_deepseek())
                        adapter=GigaChatAi(transport,interview_transport=transport,model_name=transport.model)
                        adapter.runtime_provider='deepseek'
                        app.state.home_review_transport=transport
                        from .chat_extraction_adapter import BackendChatExtractor
                        app.state.chat_extractor=BackendChatExtractor(transport)
                    elif provider != 'fixture':
                        raise RuntimeError('AI_PROVIDER must be fixture, gigachat or deepseek')
                app.state.ai = adapter
                yield
        finally:
            store.engine.dispose()

    app = FastAPI(title='Programmable Payments', version='0.2.0', lifespan=lifespan)
    app.state.store = store; app.state.service = service
    app.state.home_review_enabled = os.getenv('HOME_PROPOSAL_REVIEW','0') == '1'
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True, allow_methods=['GET', 'POST'], allow_headers=['Content-Type', 'Idempotency-Key'])

    @app.middleware('http')
    async def context(request: Request, call_next):
        request.state.request_id = str(uuid4())
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            origin = request.headers.get('origin')
            if origin and origin not in origins:
                return JSONResponse(dict(error=dict(code='ORIGIN_REJECTED', message='Origin not allowed', details=[]), request_id=request.state.request_id), status_code=403)
            # Browser requests carrying cookies must supply an allowed Origin (CSRF protection).
            if request.cookies.get('session') and not origin:
                return JSONResponse(dict(error=dict(code='CSRF_ORIGIN_REQUIRED', message='Origin required for cookie-authenticated writes', details=[]), request_id=request.state.request_id), status_code=403)
        response = await call_next(request)
        response.headers['X-Request-ID'] = request.state.request_id
        response.headers['Cache-Control'] = 'no-store'
        return response

    def data(request, value):
        return dict(data=value, request_id=request.state.request_id)

    @app.exception_handler(engine.DomainError)
    async def domain_error(request, error):
        status = 429 if error.code == 'RATE_LIMIT' else 404 if error.code == 'NOT_FOUND' else 401 if error.code == 'UNAUTHENTICATED' else 403 if error.code == 'FORBIDDEN' else 422 if error.code in ('INVALID_AMOUNT', 'INVALID_LOGIN', 'INVALID_PAYLOAD', 'SELF_INVITATION') else 409
        return JSONResponse(dict(error=dict(code=error.code, message=str(error), details=[]), request_id=request.state.request_id), status_code=status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        details = [dict(path='/' + '/'.join(map(str, e['loc'])), message=e['msg']) for e in error.errors()]
        return JSONResponse(dict(error=dict(code='INVALID_REQUEST', message='Проверьте поля запроса', details=details), request_id=request.state.request_id), status_code=422)

    @app.exception_handler(IntegrityError)
    async def integrity_error(request, error):
        return JSONResponse(dict(error=dict(code='CONFLICT', message='Конкурирующий запрос или занятый логин', details=[]), request_id=request.state.request_id), status_code=409)

    def session_user(db, request):
        token = request.cookies.get('session', '')
        session = db.get(AuthSession, sha256(token.encode()).hexdigest())
        if not session or session.expires_at <= int(time.time()):
            fail('UNAUTHENTICATED', 'Войдите в аккаунт')
        return db.get(User, session.user_id)

    def throttle(request, category, limit=20):
        key = (request.client.host if request.client else 'unknown', category)
        queue = requests_by_ip[key]; current = time.monotonic()
        while queue and queue[0] < current - 60:
            queue.popleft()
        if len(queue) >= limit:
            fail('RATE_LIMIT', 'Слишком много запросов. Попробуйте через минуту')
        queue.append(current)

    def issue_session(db, request, response, user):
        old = request.cookies.get('session')
        if old:
            db.execute(delete(AuthSession).where(AuthSession.token_hash == sha256(old.encode()).hexdigest()))
        token = secrets.token_urlsafe(32)
        db.add(AuthSession(token_hash=sha256(token.encode()).hexdigest(), user_id=user.id, expires_at=int(time.time()) + 12 * 3600))
        response.set_cookie('session', token, httponly=True, secure=secure_cookie, samesite='lax', path='/')

    def idem(db, request, user, body):
        key = request.headers.get('idempotency-key', '')
        if not 1 <= len(key) <= 128:
            fail('IDEMPOTENCY_REQUIRED', 'Нужен Idempotency-Key длиной 1–128 символов')
        record_key = 'idem:' + canonical_hash(dict(user=user.id, path=request.url.path, key=key))
        fingerprint = canonical_hash(body.model_dump(mode='json') if hasattr(body, 'model_dump') else body)
        existing = store.get(db, record_key)
        if existing and existing['fingerprint'] != fingerprint:
            fail('IDEMPOTENCY_CONFLICT', 'Ключ уже использован с другим запросом')
        return record_key, fingerprint, existing['response'] if existing else None

    def remember(db, key, fingerprint, value):
        store.put(db, key, 'idempotency', dict(fingerprint=fingerprint, response=value))
        return value

    def lease(d):
        if d.get('busy_until', 0) > time.time():
            fail('GENERATION_IN_PROGRESS', 'Предыдущий запрос ещё обрабатывается')
        d['busy_token'] = uid(); d['busy_until'] = time.time() + 70
        return d['busy_token']

    async def finish_home_review(deal_id,owner,token,initial_time,expected_binding):
        with store.transaction() as db:
            candidate=service.deal(db,deal_id,owner,owner=True)
            if candidate.get('busy_token')!=token:fail('VERSION_CONFLICT','Черновик изменился')
        state=await home_review.evaluate(candidate,initial_time,app)
        with store.transaction() as db:
            current=service.deal(db,deal_id,owner,owner=True)
            if current.get('busy_token')!=token:fail('VERSION_CONFLICT','Черновик изменился')
            if home_review.binding(current,service.clock(db)['virtual_time'])!=expected_binding:
                state=dict(status='stale',message='Во время проверки изменились условия. Черновик сохранён. Повторите отправку для новой проверки.')
            home_review.apply(current,state)
            current.pop('busy_token',None);current.pop('busy_until',None)
            service.save(db,current,terms_origin='interview')
            return current

    @app.get('/health')
    def health(request: Request):
        actual_provider='fixture' if isinstance(adapter,FixtureAi) else getattr(adapter,'runtime_provider','gigachat')
        model=getattr(adapter,'model_name','external-adapter')
        # Existing v5 treats this legacy identifier as a live-AI capability flag.
        # Preserve that wire contract; report the real provider/models explicitly.
        return data(request, dict(status='ok', ai_model=model, ai_interview_model=getattr(adapter,'interview_model',None) or os.getenv('GIGACHAT_INTERVIEW_MODEL') or model,
            ai_provider='fixture' if actual_provider=='fixture' else 'gigachat', ai_runtime_provider=actual_provider,
            ai_provider_legacy_compat=actual_provider=='deepseek', ai_compose_model=model,ai_critic_model=model,
            ai_extraction_model=getattr(getattr(app.state,'chat_extractor',None),'metadata',{}).get('model_version','fixture'),execution='virtual'))

    @app.post('/api/v1/auth/register', status_code=201)
    def register(body: RegistrationCredentials, request: Request, response: Response):
        throttle(request, 'auth', 30)
        hashed = password_hasher.hash(body.password.get_secret_value())
        with store.transaction() as db:
            if db.scalar(select(User).where(User.login == body.login)):
                fail('LOGIN_TAKEN', 'Логин уже занят')
            user = User(id=uid(), login=body.login, password_hash=hashed)
            db.add(user); db.flush(); db.add(Wallet(user_id=user.id, available_minor=0))
            if body.full_name: store.put(db, 'profile:'+user.id, 'profile', dict(full_name=body.full_name))
            issue_session(db, request, response, user)
            return data(request, dict(user_id=user.id, login=user.login, full_name=(store.get(db, 'profile:'+user.id) or {}).get('full_name','')))

    @app.post('/api/v1/auth/login')
    def login(body: Credentials, request: Request, response: Response):
        throttle(request, 'auth', 30)
        with store.transaction() as db:
            user = db.scalar(select(User).where(User.login == body.login))
            stored_hash = user.password_hash if user else dummy_hash
        try:
            password_hasher.verify(stored_hash, body.password.get_secret_value())
        except (VerifyMismatchError, InvalidHashError):
            fail('UNAUTHENTICATED', 'Неверный логин или пароль')
        if not user:
            fail('UNAUTHENTICATED', 'Неверный логин или пароль')
        with store.transaction() as db:
            issue_session(db, request, response, user)
            full_name=(store.get(db, 'profile:'+user.id) or {}).get('full_name','')
        return data(request, dict(user_id=user.id, login=user.login, full_name=full_name))

    @app.post('/api/v1/auth/logout')
    def logout(request: Request, response: Response):
        with store.transaction() as db:
            token = request.cookies.get('session', '')
            db.execute(delete(AuthSession).where(AuthSession.token_hash == sha256(token.encode()).hexdigest()))
        response.delete_cookie('session', path='/')
        return data(request, dict(logged_out=True))

    @app.get('/api/v1/me')
    def me(request: Request):
        with store.transaction() as db:
            user = session_user(db, request)
            return data(request, dict(user_id=user.id, login=user.login, full_name=(store.get(db, 'profile:'+user.id) or {}).get('full_name','')))

    @app.post('/api/v1/me/profile')
    def update_profile(body: ProfileNameRequest, request: Request):
        with store.transaction() as db:
            user=session_user(db,request)
            key,fingerprint,cached=idem(db,request,user,body)
            if cached is not None: return data(request,cached)
            store.put(db,'profile:'+user.id,'profile',dict(full_name=body.full_name))
            return data(request,remember(db,key,fingerprint,dict(full_name=body.full_name)))

    def verify_current_password(user, password):
        try:
            password_hasher.verify(user.password_hash, password.get_secret_value())
        except (VerifyMismatchError, InvalidHashError):
            fail('UNAUTHENTICATED', 'Неверный текущий пароль')

    @app.get('/api/v1/users/lookup')
    def lookup_user(login: str, request: Request):
        throttle(request, 'user_lookup', 60)
        normalized = login.strip().removeprefix('@').lower()
        with store.transaction() as db:
            current = session_user(db, request)
            target = db.scalar(select(User).where(User.login == normalized))
            if not target: fail('NOT_FOUND', 'Пользователь с таким логином не найден')
            if target.id == current.id: fail('SELF_INVITATION', 'Нельзя отправить договор самому себе')
            return data(request, dict(login=target.login))

    @app.post('/api/v1/me/login')
    def change_login(body: Credentials, request: Request):
        throttle(request, 'auth', 30)
        with store.transaction() as db:
            user = session_user(db, request)
            user_id, old_hash = user.id, user.password_hash
        verify_current_password(user, body.password)
        with store.transaction() as db:
            user = session_user(db, request)
            if user.id != user_id or user.password_hash != old_hash:
                fail('UNAUTHENTICATED', 'Учётные данные изменились; повторите вход')
            other = db.scalar(select(User).where(User.login == body.login))
            if other and other.id != user.id:
                fail('LOGIN_TAKEN', 'Логин уже занят')
            user.login = body.login
            # Display metadata follows the account; immutable signed snapshots retain their original logins.
            for deal in store.all(db, 'deal'):
                changed = False
                if deal['creator_id'] == user.id:
                    deal['creator_login'] = user.login; changed = True
                if deal.get('recipient_id') == user.id:
                    deal['recipient_login'] = user.login; changed = True
                if changed:
                    service.save(db, deal)
            return data(request, dict(user_id=user.id, login=user.login, full_name=(store.get(db, 'profile:'+user.id) or {}).get('full_name','')))

    @app.post('/api/v1/me/password')
    def change_password(body: ChangePasswordRequest, request: Request, response: Response):
        throttle(request, 'auth', 30)
        with store.transaction() as db:
            user = session_user(db, request)
            user_id, old_hash = user.id, user.password_hash
        verify_current_password(user, body.current_password)
        new_hash = password_hasher.hash(body.new_password.get_secret_value())
        with store.transaction() as db:
            user = session_user(db, request)
            if user.id != user_id or user.password_hash != old_hash:
                fail('UNAUTHENTICATED', 'Учётные данные изменились; повторите вход')
            user.password_hash = new_hash
            db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
            issue_session(db, request, response, user)
            return data(request, dict(changed=True))

    @app.get('/api/v1/context')
    def execution_context(request: Request):
        with store.transaction() as db:
            session_user(db, request)
            return data(request, dict(**service.clock(db), mode='shared-demo-portfolio', timezone='UTC'))

    @app.post('/api/v1/deals', status_code=201)
    def create_deal(body: CreateDeal, request: Request):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(body.timezone)
        except ZoneInfoNotFoundError:
            fail('INVALID_PAYLOAD', 'Неизвестная календарная зона')
        with store.transaction() as db:
            user = session_user(db, request); key, fingerprint, cached = idem(db, request, user, body)
            if cached is not None:
                return data(request, cached)
            d = dict(deal_id=uid(), session_id=uid(), creator_id=user.id, creator_login=user.login, recipient_id=None, recipient_login=None, creator_role=body.creator_role,
                template=body.template, title=body.title or {'sale':'Продажа', 'service':'Услуги', 'rental':'Аренда'}[body.template], description=body.description,
                timezone=body.timezone, status='interviewing', version=1, terms={}, messages=[], conflicting_fields=[], missing_fields=missing(body.template, {}), ready_for_generation=False,
                contract=None, verification=None, critique=None, approvals=[], sent_at=None, read_at=None, simulation_id=None, updated_at=now())
            home_review.initialize(d,app.state.home_review_enabled)
            service.save(db, d)
            return data(request, remember(db, key, fingerprint, d))

    def visible_deal(deal,viewer):
        if deal['creator_id']!=viewer:
            return {**deal,'messages':[],'description':'','active_question':None,'field_provenance':{},'extraction_candidates':None,'home_request_sources':[],'home_review':None}
        return deal

    @app.get('/api/v1/deals')
    def list_deals(request: Request, direction: str = 'all', status: str | None = None, limit: int = 20, cursor: str | None = None):
        if direction not in ('all', 'incoming', 'outgoing') or not 1 <= limit <= 100:
            fail('INVALID_PAYLOAD', 'Неверный фильтр или limit')
        with store.transaction() as db:
            user = session_user(db, request)
            items = [d for d in store.all(db, 'deal') if not d.get('deleted_at') and (d['creator_id'] == user.id or (d.get('recipient_id') == user.id and d.get('sent_at')))]
            unread = sum(d.get('recipient_id') == user.id and d.get('sent_at') is not None and not d.get('read_at') for d in items)
            if direction == 'incoming': items = [d for d in items if d.get('recipient_id') == user.id]
            if direction == 'outgoing': items = [d for d in items if d['creator_id'] == user.id]
            if status: items = [d for d in items if d['status'] == status]
            items.sort(key=lambda d: d['deal_id'])
            if cursor: items = [d for d in items if d['deal_id'] > cursor]
            selected = [{**visible_deal(d,user.id), 'can_delete':d['creator_id'] == user.id and service.can_delete(db, d)} for d in items[:limit]]
            return data(request, dict(items=selected, next_cursor=selected[-1]['deal_id'] if len(items) > limit else None, unread_count=unread))

    @app.get('/api/v1/deals/{deal_id}')
    def get_deal(deal_id: str, request: Request):
        with store.transaction() as db:
            user = session_user(db, request); d = service.deal(db, deal_id, user.id)
            if user.id == d.get('recipient_id') and not d.get('sent_at'):
                fail('NOT_FOUND', 'Договор не найден')
            d={**d,'profile_names':{pid:(store.get(db,'profile:'+pid) or {}).get('full_name','') for pid in (d['creator_id'],d.get('recipient_id')) if pid}}
            return data(request, {**visible_deal(d,user.id), 'execution_context':dict(virtual_time=service.clock(db)['virtual_time'], timezone=d['timezone']), 'can_delete':d['creator_id'] == user.id and service.can_delete(db, d)})

    @app.post('/api/v1/deals/{deal_id}/delete')
    def delete_draft(deal_id: str, body: DeleteDealRequest, request: Request):
        with store.transaction() as db:
            user = session_user(db, request); key, fingerprint, cached = idem(db, request, user, body)
            if cached is not None: return data(request, cached)
            d = service.deal(db, deal_id, user.id, owner=True)
            service.version(d, body.expected_version)
            if not service.can_delete(db, d): fail('SIGNED_CONTRACT', 'Договор с двумя подписями или запущенным исполнением удалить нельзя')
            if d.get('busy_until', 0) > time.time(): fail('BUSY', 'Дождитесь завершения обработки договора')
            d['deleted_at'] = now()
            service.save(db, d)
            return data(request, remember(db, key, fingerprint, dict(deleted=True, deal_id=deal_id)))


    @app.post('/api/v1/deals/{deal_id}/terms')
    async def edit_terms(deal_id:str,body:EditTermsRequest,request:Request):
        with store.transaction() as db:
            user=session_user(db,request);key,fingerprint,cached=idem(db,request,user,body)
            if cached is not None:return data(request,cached)
            d=service.deal(db,deal_id,user.id,owner=True);service.version(d,body.expected_version)
            if d.get('simulation_id') or len(d.get('approvals',[]))>=2:fail('ALREADY_STARTED','Исполняемый или подписанный обеими сторонами договор изменить нельзя')
            if d.get('offer_closed'):fail('OFFER_CLOSED','Предложение уже отозвано или отклонено')
            if d['updated_at']!=body.expected_updated_at:fail('REVISION_CONFLICT','Условия изменились. Обновите сводку перед сохранением')
            if d.get('busy_until',0)>time.time():fail('BUSY','Дождитесь завершения обработки')
            try:terms,address=edited_values(d,body,service.clock(db)['virtual_time'])
            except (ValueError,KeyError) as error:fail('INVALID_TERMS',edit_error_message(error))
            if terms==d['terms'] and address==d.get('property_address') and body.timezone==d['timezone'] and not d.get('conflicting_fields'):
                return data(request,remember(db,key,fingerprint,d))
            store.put(db,f'version:{deal_id}:{d["version"]}','version',d)
            changed={k for k in set(d['terms'])|set(terms) if d['terms'].get(k)!=terms.get(k)}
            resolved=set(body.terms)|set(body.local_dates)|({'ends_at_exclusive'} if body.rental_last_day is not None else set())
            conflicts=[c for c in d.get('conflicting_fields',[]) if c['path'].removeprefix('/terms/') not in resolved]
            d.update(terms=terms,timezone=body.timezone,property_address=address,version=d['version']+1,
                status='interviewing',approvals=[],contract=None,verification=None,critique=None,sent_at=None,read_at=None,
                conflicting_fields=conflicts,missing_fields=missing(d['template'],terms),ready_for_generation=not missing(d['template'],terms) and not conflicts,
                active_question=None,rental_duration_months=None)
            d.pop('active_question_version',None);d.pop('active_question_message_count',None);d.pop('interview_recovery',None)
            next_field=conflicts[0]['path'].removeprefix('/terms/') if conflicts else d['missing_fields'][0].removeprefix('/terms/') if d['missing_fields'] else 'property_address' if d['template']=='rental' and not address else None
            from shared.interview_questions import question_for
            message=question_for(next_field,d['template'],d.get('creator_role','payee')) if next_field else 'Условия обновлены. Проверьте новую версию перед подписанием.'
            d['messages'].append(dict(role='assistant',content=message))
            d['active_question']=dict(field=next_field,choices=None,local_date=None) if next_field else None
            d['active_question_version']=d['version'];d['active_question_message_count']=len(d['messages'])
            if home_review.required(d):
                home_review.append_source(d,uid(),'Я изменяю условия своего предложения: '+json.dumps(body.model_dump(mode='json',exclude={'expected_version','expected_updated_at'}),ensure_ascii=False))
            service.save(db,d,terms_origin='manual')
            if not (home_review.required(d) and d['ready_for_generation']):
                return data(request,remember(db,key,fingerprint,d))
            token=lease(d);d['busy_until']=time.time()+40
            initial=service.clock(db)['virtual_time'];bound=home_review.binding(d,initial)
            service.save(db,d)
        updated=await finish_home_review(deal_id,user.id,token,initial,bound)
        with store.transaction() as db:
            return data(request,remember(db,key,fingerprint,updated))

    @app.post('/api/v1/deals/{deal_id}/withdraw')
    @app.post('/api/v1/deals/{deal_id}/decline')
    def close_offer(deal_id:str,body:DeleteDealRequest,request:Request):
        with store.transaction() as db:
            user=session_user(db,request);key,fingerprint,cached=idem(db,request,user,body)
            if cached is not None:return data(request,visible_deal(cached,user.id))
            d=service.deal(db,deal_id,user.id);service.version(d,body.expected_version)
            withdrawing=request.url.path.endswith('/withdraw')
            expected=d['creator_id'] if withdrawing else d.get('recipient_id')
            if user.id!=expected:fail('FORBIDDEN','Это действие недоступно вашей стороне')
            if not d.get('sent_at'):fail('NOT_SENT','Предложение ещё не отправлено')
            if d.get('simulation_id') or len(d.get('approvals',[]))>=2:fail('ALREADY_STARTED','Договор уже запущен или подписан обеими сторонами')
            if d.get('offer_closed'):fail('OFFER_CLOSED','Предложение уже закрыто')
            if d.get('busy_until',0)>time.time():fail('BUSY','Дождитесь завершения обработки')
            d.update(offer_closed='withdrawn' if withdrawing else 'declined',offer_closed_at=now(),offer_closed_by=user.id,status='rejected')
            service.save(db,d)
            return data(request,remember(db,key,fingerprint,visible_deal(d,user.id)))

    @app.post('/api/v1/deals/{deal_id}/read')
    def mark_read(deal_id: str, request: Request):
        with store.transaction() as db:
            user = session_user(db, request); key, fingerprint, cached = idem(db, request, user, {})
            if cached is not None: return data(request, cached)
            d = service.deal(db, deal_id, user.id)
            if d.get('recipient_id') != user.id or not d.get('sent_at'): fail('FORBIDDEN', 'Нет входящего договора')
            d['read_at'] = d.get('read_at') or now(); service.save(db, d)
            return data(request, remember(db, key, fingerprint, dict(read_at=d['read_at'])))

    @app.post('/api/v1/deals/{deal_id}/messages')
    async def message(deal_id: str, body: MessageRequest, request: Request):
        with store.transaction() as db:
            user = session_user(db, request); key, fingerprint, cached = idem(db, request, user, body)
            if cached is not None: return data(request, cached)
            d = service.deal(db, deal_id, user.id, owner=True); service.version(d, body.expected_version)
            message_key = f'message:{deal_id}:{d["version"]}:{body.message_id}'
            earlier = store.get(db, message_key)
            if earlier:
                if earlier['text'] != body.text: fail('IDEMPOTENCY_CONFLICT', 'message_id уже использован')
                return data(request, earlier['response'])
            if d.get('contract') or d.get('simulation_id'): fail('REVISE_REQUIRED', 'Для изменения условий создайте новую версию')
            token = lease(d); service.save(db, d)
            req = InterviewRequest(property_address=d.get('property_address'), session_id=d['session_id'], contract_id=deal_id, message_id=body.message_id, template=d['template'], rental_duration_months=d.get('rental_duration_months'), user_message=body.text, history=d['messages'], terms=d['terms'], conflicting_fields=d.get('conflicting_fields', []), execution_context=ExecutionContext(initial_time=service.clock(db)['virtual_time'], timezone=d['timezone']), creator_role=d.get('creator_role','payee'))
            dialogue_context=build_deal_interview_context(d)
            next_question=dialogue_context.get('active_question')
        try:
            result = await asyncio.wait_for(chat_step(req, ai=adapter,interview_context=dialogue_context), 60)
            value = result.model_dump(mode='json')
            next_question=result._active_question
        except (ValueError, ValidationError) as error:
            validation = getattr(error, 'validation_error', error)
            locations = [(list(item['loc']), item['type']) for item in validation.errors(include_input=False)] if isinstance(validation, ValidationError) else []
            logging.getLogger(__name__).warning('AI interview validation failed request=%s type=%s fields=%s', request.state.request_id, type(error).__name__, locations)
            if isinstance(validation, json.JSONDecodeError):
                logging.getLogger(__name__).warning('AI interview JSON rejected reason=%s line=%s column=%s length=%s', validation.msg, validation.lineno, validation.colno, len(validation.doc))
            value = recovery_reply(DraftState.model_validate(req.model_dump(include={'property_address','rental_duration_months','creator_role','execution_context','session_id','contract_id','template','terms','conflicting_fields'})))
        except Exception as error:
            chain=[]
            cause=error
            for _ in range(5):
                chain.append(type(cause).__name__)
                cause=cause.__cause__ or cause.__context__
                if cause is None: break
            logging.getLogger(__name__).warning('AI interview transport failed: %s', ' -> '.join(chain))
            value = recovery_reply(DraftState.model_validate(req.model_dump(include={'property_address','rental_duration_months','creator_role','execution_context','session_id','contract_id','template','terms','conflicting_fields'})),unavailable=True)
        with store.transaction() as db:
            d = service.deal(db, deal_id, user.id, owner=True)
            if d.get('busy_token') != token or d['version'] != body.expected_version: fail('VERSION_CONFLICT', 'Условия изменились во время интервью')
            d.pop('busy_token', None); d.pop('busy_until', None)
            d['unit_price_pending'] = False
            if value['template']=='rental':
                from shared.rental_rules import period_problem, PERIOD
                selected=(next_question or {}).get('field')
                if period_problem(value['terms']) and (selected not in ('starts_at','ends_at_exclusive') or value.get('interview_recovery')):
                    next_question=dict(field=PERIOD,choices=None,local_date=None)
            value = apply_time_context(value, service.clock(db)['virtual_time'], active_question=next_question)
            if value['conflicting_fields'] and value['conflicting_fields'][0]['message'].startswith('Время эмулятора:'):
                next_question=dict(field=value['conflicting_fields'][0]['path'].removeprefix('/terms/'),choices=None,local_date=None)
            if value.get('interview_recovery'):value['ready_for_generation']=False
            d['interview_recovery']=value.get('interview_recovery')
            previous_terms=dict(d['terms'])
            d.update(terms=value['terms'], missing_fields=value['missing_fields'], conflicting_fields=value['conflicting_fields'], ready_for_generation=value['ready_for_generation'])
            d['messages'].extend([dict(role='user', content=body.text), dict(role='assistant', content=value['assistant_message'])])
            if home_review.required(d):
                if body.text!=d['description'] or len(d['messages'])>2:
                    home_review.append_source(d,body.message_id,body.text)
            d['active_question']=next_question
            d['active_question_version']=d['version']
            d['active_question_message_count']=len(d['messages'])
            d['property_address'] = value.get('property_address')
            d['rental_duration_months'] = value.get('rental_duration_months')
            provenance=dict(d.get('field_provenance',{}))
            for field in set(previous_terms)|set(d['terms']):
                if previous_terms.get(field)!=d['terms'].get(field):
                    provenance[field]=dict(origin='interview',evidence=[dict(source='interview',id=str(len(d['messages'])-2),quote=body.text)])
            d['field_provenance']=provenance
            service.save(db, d,terms_origin='interview')
            if not (home_review.required(d) and d['ready_for_generation']):
                store.put(db, message_key, 'message', dict(text=body.text, response=value))
                return data(request, remember(db, key, fingerprint, value))
            token=lease(d);d['busy_until']=time.time()+40
            initial=service.clock(db)['virtual_time'];bound=home_review.binding(d,initial)
            service.save(db,d)
        updated=await finish_home_review(deal_id,user.id,token,initial,bound)
        value.update(ready_for_generation=updated['ready_for_generation'],assistant_message=updated['messages'][-1]['content'])
        with store.transaction() as db:
            store.put(db,message_key,'message',dict(text=body.text,response=value))
            return data(request,remember(db,key,fingerprint,value))

    @app.post('/api/v1/deals/{deal_id}/prepare')
    async def prepare(deal_id: str, body: PrepareRequest, request: Request):
        throttle(request, 'prepare', 30)
        recipient_login = body.recipient_login.strip().lower()
        with store.transaction() as db:
            user = session_user(db, request); key, fingerprint, cached = idem(db, request, user, body)
            if cached is not None: return data(request, cached)
            d = service.deal(db, deal_id, user.id, owner=True); service.version(d, body.expected_version)
            if d.get('marketplace_counterparty_id'):
                bound = db.get(User,d['marketplace_counterparty_id'])
                if not bound or recipient_login != bound.login: fail('FORBIDDEN','Получатель закреплён за исходной перепиской')
            if d.get('sent_at') or d.get('simulation_id'): fail('REVISE_REQUIRED', 'Для смены условий или участника нужна новая версия')
            if not home_review.current(d,body.initial_time,body.confirmed_amounts):
                fail('HOME_REVIEW_REQUIRED','Условия требуют сверки с исходным запросом. Вернитесь в интервью и отправьте ответ или просьбу проверить условия.')
            issues = time_conflicts(d['template'], d['terms'], service.clock(db)['virtual_time'])
            if issues: fail('START_TIME_CONFLICT', issues[0]['message'])
            if not d['ready_for_generation'] or d.get('conflicting_fields'): fail('INCOMPLETE', 'Нужно заполнить существенные условия')
            monetary = {key for key in d['terms'] if key.endswith('_minor')}
            if body.confirmed_amounts is None or set(body.confirmed_amounts) != monetary:
                fail('MONEY_CONFIRMATION_REQUIRED', 'Введите и подтвердите все согласованные суммы в рублях. Ставка за единицу не заменяет полную стоимость')
            if not body.accept_escrow:
                fail('ESCROW_POLICY_REQUIRED', 'Подтвердите резервирование оплаты в escrow при запуске договора')
            candidate = {**d['terms'], **body.confirmed_amounts}
            try: DealSpec(template=d['template'], terms=candidate)
            except ValueError: fail('INVALID_AMOUNT', 'Проверьте суммы: стоимость положительная, залог неотрицательный, максимум 10 миллионов рублей')
            if d.get('contract') and candidate != d['terms']:
                fail('REVISE_REQUIRED', 'Для изменения суммы уже составленного договора создайте новую версию')
            d['terms'] = candidate
            address=(body.property_address or d.get('property_address') or '').strip()
            if d['template']=='rental':
                if len(address)<5: fail('ADDRESS_REQUIRED','Укажите полный адрес квартиры: город, улицу, дом и квартиру')
                if d.get('contract') and d['contract'].get('property_address')!=address:
                    fail('REVISE_REQUIRED','Для изменения адреса составьте новую версию договора')
                d['property_address']=address
            recipient = db.scalar(select(User).where(User.login == recipient_login))
            if not recipient: fail('NOT_FOUND', 'Пользователь с таким логином не найден')
            if recipient.id == user.id: fail('SELF_INVITATION', 'Укажите другого участника')
            initial_time = d['terms']['starts_at'] if d['template'] == 'rental' else body.initial_time
            if d.get('contract') and (d.get('recipient_id') != recipient.id or d['contract']['execution_context']['initial_time'] != initial_time):
                store.put(db, f'version:{deal_id}:{d["version"]}', 'version', d)
                d['version'] += 1; d['approvals'] = []; d['read_at'] = None
            if body.confirmed_amounts is not None:
                labels={'amount_minor':'Полная стоимость','monthly_amount_minor':'Плата за месяц','deposit_minor':'Отдельный залог'}
                summary='; '.join(f"{labels[key]}: {amount//100},{amount%100:02d} ₽" for key,amount in body.confirmed_amounts.items())
                d['messages'].append(dict(role='user', content='Подтверждаю суммы: '+summary+'. Резервирование оплаты в escrow при запуске согласовано.'))
            d['recipient_id'] = recipient.id; d['recipient_login'] = recipient.login
            token = lease(d); d['status'] = 'generating'; service.save(db, d)
            req = GenerationRequest(property_address=d.get('property_address') if d['template']=='rental' else None, session_id=d['session_id'], contract_id=deal_id, version=d['version'], deal_spec=DealSpec(template=d['template'], terms=d['terms']),
                parties=[Party(party_id=user.id, wallet_id='wallet:' + user.id, login=user.login, role=d.get('creator_role','payee')), Party(party_id=recipient.id, wallet_id='wallet:' + recipient.id, login=recipient.login, role='payer' if d.get('creator_role','payee') == 'payee' else 'payee')],
                execution_context=ExecutionContext(initial_time=initial_time, timezone=d['timezone']), mode=body.mode)
            home_binding=home_review.binding(d,initial_time) if home_review.required(d) else None
            try:
                build_snapshot(template=d['template'], terms=d['terms'], contract_id=deal_id, session_id=d['session_id'], version=d['version'], parties=req.parties, context=req.execution_context, property_address=req.property_address)
            except ValueError as error:
                reason = str(error)
                if 'full rental months' in reason: message = 'Срок аренды считается месяцами от даты начала. Уточните дату окончания или число месяцев в чате'
                elif '1–12 months' in reason: message = 'Срок аренды должен составлять от 1 до 12 месяцев. Уточните годы начала и окончания в чате'
                elif 'handover' in reason: message = 'Срок передачи должен быть раньше следующего платежа или окончания аренды. Уточните его в чате'
                elif 'precede deadline' in reason: message = 'Срок подтверждения уже наступил по времени эмулятора. Укажите более поздний срок в чате'
                else: message = 'Сроки договора несовместимы. Проверьте даты в чате'
                fail('INVALID_SCHEDULE', message)
        try:
            result = await asyncio.wait_for(generate_and_verify(req, ai=adapter), 60)
        except TimeoutError:
            result = GenerationResult(status='failed', explanation='AI_TIMEOUT')
        with store.transaction() as db:
            d = service.deal(db, deal_id, user.id, owner=True)
            if d.get('busy_token') != token or d['version'] != req.version: fail('VERSION_CONFLICT', 'Версия изменилась во время генерации')
            d.pop('busy_token', None); d.pop('busy_until', None)
            issues = time_conflicts(d['template'], d['terms'], service.clock(db)['virtual_time'])
            if home_binding is not None and home_review.binding(d,req.execution_context.initial_time)!=home_binding:
                result=GenerationResult(status='failed',explanation='HOME_REVIEW_STALE')
            elif issues:
                result = GenerationResult(status='needs_clarification', explanation=issues[0]['message'], conflicting_fields=[ConflictingField(**item) for item in issues])
            elif d['template'] != 'rental' and service.clock(db)['virtual_time'] != req.execution_context.initial_time:
                result = GenerationResult(status='failed', explanation='CLOCK_CHANGED')
            value = result.model_dump(mode='json')
            d.update(contract=value['contract'], verification=value['verification'], critique=value['critique'], generation=value, approvals=[])
            if result.status == 'needs_clarification':
                d['ready_for_generation'] = False
                d['missing_fields'] = value['missing_fields']
                d['conflicting_fields'] = value['conflicting_fields']
                questions = [issue['message'] for issue in value['critique']['issues'] if issue['status'] == 'open' and issue['requires_user_clarification']]
                d['messages'].append(dict(role='assistant', content=value['explanation'] + ('\n' + '\n'.join(questions) if questions else '')))
            d['status'] = 'verified' if result.status == 'verified' else 'interviewing' if result.status == 'needs_clarification' else 'rejected' if result.status == 'rejected' else 'draft'
            service.save(db, d)
            return data(request, remember(db, key, fingerprint, value))

    @app.post('/api/v1/deals/{deal_id}/send')
    def send(deal_id: str, body: SignatureRequest, request: Request):
        with store.transaction() as db:
            user = session_user(db, request); key, fingerprint, cached = idem(db, request, user, body)
            if cached is not None: return data(request, cached)
            d = service.deal(db, deal_id, user.id, owner=True)
            signed = service.sign(db, d, user.id, body)
            if signed.get('marketplace_conversation_id'):
                from .marketplace_api import record_contract_event
                record_contract_event(db,store,signed)
            return data(request, remember(db, key, fingerprint, signed))

    @app.post('/api/v1/deals/{deal_id}/accept')
    def accept_and_start(deal_id: str, body: SignatureRequest, request: Request):
        # Both operations share the transaction: a funding/time failure must
        # roll back the second signature as well as all financial operations.
        with store.transaction() as db:
            user = session_user(db, request); key, fingerprint, cached = idem(db, request, user, body)
            if cached is not None: return data(request, visible_deal(cached,user.id))
            d = service.deal(db, deal_id, user.id)
            result=service.accept_and_start(db,d,user.id,body)
            return data(request,remember(db,key,fingerprint,visible_deal(result,user.id)))

    @app.post('/api/v1/deals/{deal_id}/approvals', deprecated=True)
    def approve(deal_id: str, body: SignatureRequest, request: Request):
        with store.transaction() as db:
            user = session_user(db, request); key, fingerprint, cached = idem(db, request, user, body)
            if cached is not None: return data(request, visible_deal(cached,user.id))
            d = service.deal(db, deal_id, user.id)
            if user.id != d.get('recipient_id'): fail('FORBIDDEN', 'Инициатор подписывает через отправку')
            result=service.accept_and_start(db,d,user.id,body)
            return data(request,remember(db,key,fingerprint,visible_deal(result,user.id)))

    @app.post('/api/v1/deals/{deal_id}/revise')
    def revise(deal_id: str, body: ReviseRequest, request: Request):
        with store.transaction() as db:
            user = session_user(db, request); key, fingerprint, cached = idem(db, request, user, body)
            if cached is not None: return data(request, cached)
            d = service.deal(db, deal_id, user.id, owner=True); service.version(d, body.expected_version)
            if d.get('simulation_id'): fail('ALREADY_STARTED', 'Исполняемую версию изменить нельзя')
            store.put(db, f'version:{deal_id}:{d["version"]}', 'version', d)
            d.pop('offer_closed',None);d.pop('offer_closed_at',None);d.pop('offer_closed_by',None)
            d.update(version=d['version'] + 1, session_id=uid(), description=body.description, terms={}, messages=[], conflicting_fields=[], status='interviewing', approvals=[], contract=None, verification=None, critique=None,
                recipient_id=None, recipient_login=None, property_address=None, ready_for_generation=False, missing_fields=missing(d['template'], {}), sent_at=None, read_at=None)
            home_review.initialize(d,app.state.home_review_enabled)
            d.pop('busy_token', None); d.pop('busy_until', None); service.save(db, d)
            return data(request, remember(db, key, fingerprint, d))

    @app.post('/api/v1/deals/{deal_id}/simulations', status_code=201)
    def start(deal_id: str, body: StartRequest, request: Request):
        with store.transaction() as db:
            user = session_user(db, request); key, fingerprint, cached = idem(db, request, user, body)
            if cached is not None: return data(request, service.public_run(cached, user.id))
            d = service.deal(db, deal_id, user.id)
            return data(request, service.public_run(remember(db, key, fingerprint, service.start(db, d, user.id, body)), user.id))

    @app.get('/api/v1/simulations/{run_id}')
    def get_run(run_id: str, request: Request):
        with store.transaction() as db:
            user = session_user(db, request); run = store.get(db, 'run:' + run_id)
            if not run: fail('NOT_FOUND', 'Исполнение не найдено')
            service.deal(db, run['deal_id'], user.id)
            return data(request, service.public_run(service.run_view(db, run), user.id))

    @app.post('/api/v1/simulations/{run_id}/events')
    def event(run_id: str, body: EventRequest, request: Request):
        with store.transaction() as db:
            user = session_user(db, request); key, fingerprint, cached = idem(db, request, user, body)
            if cached is not None: return data(request, service.public_run(cached, user.id))
            run = store.get(db, 'run:' + run_id)
            if not run: fail('NOT_FOUND', 'Исполнение не найдено')
            service.deal(db, run['deal_id'], user.id)
            if body.type in ('cancel_requested', 'cancel_approved'): fail('DISPUTE_REQUIRED', 'Исполняемый договор нельзя удалить или отменить. Для разногласий откройте спор')
            if body.type == 'advance_time' and body.payload: fail('INVALID_PAYLOAD', 'advance_time принимает пустой payload')
            return data(request, service.public_run(remember(db, key, fingerprint, service.event(db, run, user.id, body)), user.id))

    @app.post('/api/v1/wallet/topups')
    def top_up(body: TopUpRequest, request: Request):
        with store.transaction() as db:
            user = session_user(db, request); key, fingerprint, cached = idem(db, request, user, body)
            if cached is not None: return data(request, cached)
            wallet = db.get(Wallet, user.id)
            if wallet.available_minor > 9223372036854775807 - body.amount_minor:
                fail('INVALID_AMOUNT', 'Превышен допустимый баланс BIGINT')
            wallet.available_minor += body.amount_minor
            clock = service.clock(db)['virtual_time']
            db.add(Ledger(user_id=user.id, deal_id=None, event_id=key, type='top_up', amount_minor=body.amount_minor, available_delta=body.amount_minor, reserved_delta=0, virtual_time=clock, detail=dict(source='explicit-demo-topup')))
            db.flush(); service.advance_all(db, clock, key)
            return data(request, remember(db, key, fingerprint, service.finance(db, user.id)))

    @app.get('/api/v1/me/finance')
    def finance(request: Request):
        with store.transaction() as db:
            user = session_user(db, request)
            return data(request, service.finance(db, user.id))

    @app.get('/api/v1/me/ledger')
    def ledger(request: Request, limit: int = 20, cursor: str | None = None):
        if not 1 <= limit <= 100: fail('INVALID_PAYLOAD', 'limit: 1–100')
        with store.transaction() as db:
            user = session_user(db, request)
            query = select(Ledger).where(Ledger.user_id == user.id)
            if cursor:
                anchor=db.get(Ledger,cursor)
                if anchor is None or anchor.user_id!=user.id:fail('INVALID_CURSOR','Обновите историю операций')
                query=query.where(or_(Ledger.virtual_time<anchor.virtual_time,and_(Ledger.virtual_time==anchor.virtual_time,Ledger.created_at<anchor.created_at),and_(Ledger.virtual_time==anchor.virtual_time,Ledger.created_at==anchor.created_at,Ledger.id<anchor.id)))
            rows = list(db.scalars(query.order_by(Ledger.virtual_time.desc(),Ledger.created_at.desc(),Ledger.id.desc()).limit(limit + 1)))
            items = [dict(id=r.id, deal_id=r.deal_id, event_id=r.event_id, deal_title=(store.get(db, 'deal:'+r.deal_id) or {}).get('title') if r.deal_id else None, type=r.type, amount_minor=r.amount_minor, available_delta=r.available_delta, reserved_delta=r.reserved_delta, virtual_time=r.virtual_time, detail=r.detail) for r in rows[:limit]]
            return data(request, dict(items=items, next_cursor=rows[limit-1].id if len(rows) > limit else None))

    from .marketplace_api import register_marketplace
    register_marketplace(app, store, service, session_user, data)
    from .notifications import register_notifications
    register_notifications(app, store, service, session_user, data)
    return app

app = create_app(initial_time=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()))
