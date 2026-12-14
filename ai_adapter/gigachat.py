"""Optional transport backed by the official GigaChat Python SDK."""

import os
import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from .adapter import TransportRole



class GigaChatTransport:
    def __init__(self, client: Any) -> None:
        self._client = client
        self._request_lock = asyncio.Lock()

    async def complete(self, *, role: TransportRole, system: str, user: str) -> str:
        return await self._complete(role=role, system=system, user=user)

    async def complete_structured(self, *, role: TransportRole, system: str, user: str, schema: dict) -> str:
        return await self._complete(role=role, system=system, user=user, schema=schema)

    async def _complete(self, *, role: TransportRole, system: str, user: str, schema: dict | None = None) -> str:
        from gigachat.models import Chat, Messages, MessagesRole

        request = Chat(model=(os.environ.get('GIGACHAT_INTERVIEW_MODEL') or None) if role in ('interview', 'extraction') else None, messages=[
            Messages(role=MessagesRole.SYSTEM, content=system),
            Messages(role=MessagesRole.USER, content=user),
        ], temperature=0.1, max_tokens={'interview': 2048, 'extraction': 8192}.get(role),
            response_format={'type':'json_schema','schema':schema,'strict':True} if schema is not None else None)
        # The primary .achat.create surface targets /v2. This deployment uses API v1.
        from gigachat.exceptions import RateLimitError
        # Personal API credentials allow one concurrent completion. Serialize
        # roles within this worker; bounded retries also handle another worker.
        async with self._request_lock:
            for attempt in range(4):
                try:
                    response = await self._client.achat(request)
                    break
                except RateLimitError:
                    if attempt == 3:raise
                    await asyncio.sleep(0.5 * (2 ** attempt))
        text = response.choices[0].message.content if response.choices else ''
        if response.choices and getattr(response.choices[0], 'finish_reason', None) == 'length':
            logging.getLogger(__name__).warning('GigaChat output limit reached role=%s chars=%s', role, len(text or ''))
        if not text or not text.strip():
            raise ValueError(f"{role}: GigaChat returned no text")
        return text


@asynccontextmanager
async def open_gigachat() -> AsyncIterator[GigaChatTransport]:
    from gigachat import GigaChat

    credentials = os.environ.get("GIGACHAT_CREDENTIALS")
    if not credentials:
        raise RuntimeError("Set GIGACHAT_CREDENTIALS in the Backend environment")

    async with GigaChat(
        credentials=credentials,
        base_url=os.environ.get("GIGACHAT_BASE_URL", "https://api.giga.chat/v1"),
        model=os.environ.get("GIGACHAT_MODEL", "GigaChat-2"),
        scope=os.environ.get("GIGACHAT_SCOPE", "GIGACHAT_API_PERS"),
        ca_bundle_file=os.environ.get("GIGACHAT_CA_BUNDLE_FILE") or None,
        verify_ssl_certs=True,
        timeout=25.0,
        max_retries=1,
        async_backend="aiohttp",
    ) as client:
        yield GigaChatTransport(client)
