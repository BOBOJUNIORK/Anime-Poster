"""
services/drafts.py
Mémoire TEMPORAIRE des conversations en cours (en RAM, perdue au redémarrage,
et c'est voulu : une liste vieille de 20 minutes ne vaut plus rien).

  DraftStore     une « recherche de visuel » par brouillon : liste des titres,
                 œuvre choisie, visuels, page affichée, visuel choisi
  AwaitingStore  « le bot attend la prochaine réponse de cet admin » (un ID à
                 saisir, un canal à ajouter, un message de broadcast…)
"""
from __future__ import annotations

import asyncio
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Callable

DRAFT_TTL_S = 20 * 60
AWAITING_TTL_S = 5 * 60
MAX_DRAFTS_PER_USER = 3


@dataclass(eq=False)
class VisualDraft:
    token: str
    user_id: int
    query: str
    candidates: list                      # list[MediaInfo] : les titres proposés
    quality: str = "1080p"
    vtype: str = "poster"
    lang: str = "any"
    send_info: bool = True
    style: str = "classic"
    vostfr: bool = True
    send_file: bool = False
    created: float = 0.0
    info: Any = None                      # MediaInfo choisi
    visuals: list = field(default_factory=list)   # tous les visuels trouvés
    shown: list = field(default_factory=list)     # après filtre et tri
    note: str = ""
    page: int = 0
    chosen: int | None = None
    sending: bool = False
    title_index: int = 0                  # titre choisi dans la liste
    matches: list = field(default_factory=list)   # correspondances TMDB possibles
    match_index: int = 0
    thumbs: dict = field(default_factory=dict)    # url → octets (cache des vignettes)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)   # un seul tap traité à la fois

    @property
    def visual(self):
        if self.chosen is None or not (0 <= self.chosen < len(self.shown)):
            return None
        return self.shown[self.chosen]


class DraftStore:
    def __init__(self, now: Callable[[], float] = time.monotonic):
        self._now = now
        self._items: dict[str, VisualDraft] = {}

    def _purge(self) -> None:
        limit = self._now() - DRAFT_TTL_S
        for token in [t for t, d in self._items.items() if d.created < limit]:
            del self._items[token]

    def create(self, user_id: int, query: str, candidates: list, **options) -> VisualDraft:
        self._purge()
        mine = sorted((d for d in self._items.values() if d.user_id == user_id), key=lambda d: d.created)
        for old in mine[: max(0, len(mine) - MAX_DRAFTS_PER_USER + 1)]:  # garde les plus récents
            del self._items[old.token]
        token = secrets.token_urlsafe(5)
        while token in self._items:
            token = secrets.token_urlsafe(5)
        draft = VisualDraft(token, user_id, query, candidates, created=self._now(), **options)
        self._items[token] = draft
        return draft

    def get(self, token: str) -> VisualDraft | None:
        self._purge()
        return self._items.get(token)

    def touch(self, token: str) -> None:
        """Repousse l'expiration tant que la personne est active."""
        draft = self._items.get(token)
        if draft is not None:
            draft.created = self._now()

    def remove(self, token: str) -> None:
        self._items.pop(token, None)

    def clear_user(self, user_id: int) -> None:
        for token in [t for t, d in self._items.items() if d.user_id == user_id]:
            del self._items[token]


@dataclass(slots=True)
class Awaiting:
    action: str
    data: dict[str, Any]
    created: float


class AwaitingStore:
    def __init__(self, now: Callable[[], float] = time.monotonic):
        self._now = now
        self._items: dict[int, Awaiting] = {}

    def set(self, user_id: int, action: str, **data: Any) -> None:
        self._items[user_id] = Awaiting(action, data, self._now())

    def get(self, user_id: int) -> Awaiting | None:
        item = self._items.get(user_id)
        if item and self._now() - item.created > AWAITING_TTL_S:
            del self._items[user_id]
            return None
        return item

    def clear(self, user_id: int) -> None:
        self._items.pop(user_id, None)


drafts = DraftStore()
awaiting = AwaitingStore()
