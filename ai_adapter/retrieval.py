"""Small, deterministic retrieval layer for the versioned SA-001 knowledge bases."""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from shared.models.contracts import Template

ROLES = ("interview", "compose", "critique")
TEMPLATES = ("sale", "service", "rental")
VERSION = "sa001-dsl-0.2.0-rag.3"
MAX_CHUNKS = 4
MAX_CHUNK_CHARS = 850
SCENARIO_TAG_PREFIX = "scenario:"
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
    def __init__(self, *, review_drafts: bool = False) -> None:
        directory = Path(__file__).with_name("knowledge")
        self._chunks = {}
        catalog = json.loads((directory / 'scenario-catalog.json').read_text(encoding='utf-8'))
        statuses = {'published', 'reviewed', 'draft'} if review_drafts else {'published'}
        self._scenario_ids = {chunk_id for entry in catalog['scenarios'] if entry['status'] in statuses
                              for chunk_id in entry['chunk_ids'].values()}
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

    def scenario_chunk(self, role: str, template: Template, chunk_id: str) -> dict[str, str]:
        for chunk in self._chunks[role]:
            if (chunk.id == chunk_id and chunk.id in self._scenario_ids and chunk.template == template and not chunk.core
                    and any(tag.startswith(SCENARIO_TAG_PREFIX) for tag in chunk.tags)):
                return {"id": chunk.id, "title": chunk.title, "source": chunk.source, "text": chunk.text}
        raise ValueError(f"Unknown scenario chunk {role}/{template}/{chunk_id}")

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
        scenario_matches = []
        for chunk in allowed:
            if chunk.core:
                continue
            scenario = any(tag.startswith(SCENARIO_TAG_PREFIX) for tag in chunk.tags)
            tags = set().union(*(tokens(tag) for tag in chunk.tags if not tag.startswith(SCENARIO_TAG_PREFIX)))
            query_matches = len(query_tokens & tags)
            if scenario:
                if chunk.id in self._scenario_ids and query_matches:
                    scenario_matches.append((query_matches, chunk))
                continue
            score = 4 * len(signal_tokens & tags) + query_matches
            if score:
                ranked.append((score, chunk))
        ranked.sort(key=lambda hit: (-hit[0], hit[1].id))
        optional_budget = MAX_CHUNKS - len(required)
        # Keep one matched scenario without crowding out validation diagnostics.
        scenario_matches.sort(key=lambda hit: (-hit[0], hit[1].id))
        scenario_context = [chunk for _, chunk in scenario_matches[:1]]
        selected = required + [
            chunk for _, chunk in ranked[:optional_budget - len(scenario_context)]
        ] + scenario_context
        return [
            {"id": chunk.id, "title": chunk.title, "source": chunk.source, "text": chunk.text}
            for chunk in selected
        ]
