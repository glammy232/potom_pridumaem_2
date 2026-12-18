"""DeepSeek JSON transport for all agent roles. Domain validation stays outside."""
import asyncio
import os
from contextlib import asynccontextmanager


class DeepSeekInterview:
    def __init__(self, client, model: str):
        self.client = client
        self.model = model

    async def complete(self, *, role, system, user):
        if role not in ("interview", "extraction", "compose", "critique"):
            raise ValueError("Unsupported DeepSeek role")
        if 'json' not in system.casefold():
            system+='\nОтвет верните только одним валидным JSON-объектом по переданной схеме.'
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
            "max_tokens": {"extraction":8192,"compose":4096,"critique":4096}.get(role,2048),
            "stream": False,
        }
        for attempt in range(2):
            async with self.client.post("https://api.deepseek.com/chat/completions",
                                        json=payload, allow_redirects=False) as response:
                if response.status == 200:
                    try:
                        choice = (await response.json())["choices"][0]
                        text = choice["message"]["content"]
                        if choice.get("finish_reason") != "stop":
                            raise ValueError
                        if not isinstance(text, str) or not text.strip():
                            raise ValueError
                    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
                        raise RuntimeError("Invalid or incomplete DeepSeek response") from None
                    return text
                if attempt or response.status not in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"DeepSeek HTTP {response.status}")
            await asyncio.sleep(0.5)

    async def complete_structured(self, *, role, system, user, schema):
        # The adapter already embeds the exact schema in the system prompt.
        return await self.complete(role=role, system=system, user=user)


@asynccontextmanager
async def open_deepseek():
    import aiohttp

    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Set DEEPSEEK_API_KEY to enable DeepSeek interviewing")
    model = os.getenv("DEEPSEEK_MODEL", "").strip() or os.getenv("DEEPSEEK_INTERVIEW_MODEL", "").strip() or "deepseek-flash"
    async with aiohttp.ClientSession(
        headers={"Authorization": f"Bearer {key}"},
        timeout=aiohttp.ClientTimeout(total=25),
    ) as client:
        yield DeepSeekInterview(client, model)
