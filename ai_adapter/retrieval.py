"""Small, deterministic retrieval layer for the versioned SA-001 knowledge bases."""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from shared.models.contracts import Template

ROLES = ("interview", "compose", "critique")
TEMPLATES = ("sale", "service", "rental")
VERSION = "sa001-dsl-0.2.0-rag.2"
MAX_CHUNKS = 4
MAX_CHUNK_CHARS = 850
TOKEN = re.compile(r"[a-zа-я0-9_]+")


def tokens(text: str) -> set[str]:
    return set(TOKEN.findall(text.casefold().replace("ё", "е")))


@dataclass(frozen=True)
class Chunk:
    id: str
    template: str
    title: str
    source: str
    tags: list[str]
    text: str
    core: bool


class KnowledgeBase:
    def __init__(self) -> None:
        directory = Path(__file__).with_name("knowledge")
        self._chunks = {}
        ids = set()
        for role in ROLES:
            data = json.loads((directory / f"{role}.json").read_text(encoding="utf-8"))
            if data["version"] != VERSION or data["role"] != role:
                raise ValueError(f"Incorrect corpus metadata: {role}")
            chunks = [Chunk(**entry) for entry in data["chunks"]]
            for chunk in chunks:
                if (
                    chunk.id in ids
                    or chunk.template not in ("*", *TEMPLATES)
                    or not 1 <= len(chunk.text) <= MAX_CHUNK_CHARS
                ):
                    raise ValueError(f"Invalid knowledge chunk: {chunk.id}")
                ids.add(chunk.id)
            for template in ("*", *TEMPLATES):
                if sum(chunk.core and chunk.template == template for chunk in chunks) != 1:
                    raise ValueError(f"Expected one required chunk for {role}/{template}")
            self._chunks[role] = chunks

    def retrieve(
        self,
        role: str,
        template: Template,
        *,
        signals: Iterable[str] = (),
        query: str = "",
    ) -> list[dict[str, str]]:
        allowed = [chunk for chunk in self._chunks[role] if chunk.template in ("*", template)]
        required = [chunk for chunk in allowed if chunk.core]
        signal_tokens = set().union(*(tokens(signal) for signal in signals))
        query_tokens = tokens(query)
        ranked = []
        for chunk in allowed:
            if chunk.core:
                continue
            tags = set().union(*(tokens(tag) for tag in chunk.tags))
            score = 4 * len(signal_tokens & tags) + len(query_tokens & tags)
            if score:
                ranked.append((score, chunk))
        ranked.sort(key=lambda hit: (-hit[0], hit[1].id))
        selected = required + [chunk for _, chunk in ranked[:MAX_CHUNKS - len(required)]]
        return [
            {"id": chunk.id, "title": chunk.title, "source": chunk.source, "text": chunk.text}
            for chunk in selected
        ]
