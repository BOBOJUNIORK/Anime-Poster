"""
services/http.py
Accès HTTP sans dépendance (urllib dans un thread) : requêtes JSON avec cache
court, nouvelles tentatives sur les erreurs passagères (429/5xx), et
téléchargement de fichiers avec plafond de taille.

Tout ce qui parle au réseau passe par `_fetch` / `_download_sync` : les tests
les remplacent par des faux, donc aucune requête réelle n'est faite en test.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from services.errors import JobError

log = logging.getLogger(__name__)

USER_AGENT = "VisuelBot/1.0 (+Telegram bot; contact: owner)"
TIMEOUT_S = 20
MAX_JSON_BYTES = 5 * 1024 * 1024
CACHE_TTL_S = 600
CACHE_MAX = 300
MAX_RETRY_WAIT_S = 15
RETRY_STATUS = {429, 500, 502, 503, 504}

_sleep = asyncio.sleep          # remplaçable dans les tests
_cache: dict[str, tuple[float, object]] = {}


class SourceError(JobError):
    """Un site de données (AniList, TMDB, serveur d'images) ne répond pas comme prévu."""


# ── Bas niveau (remplacé dans les tests) ──────────────────────────────────
def _fetch(method: str, url: str, body: bytes | None, headers: dict, timeout: float) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — URLs fixées par le code
            return resp.status, dict(resp.headers), resp.read(MAX_JSON_BYTES + 1)
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read(65536)


def _download_sync(url: str, dest: str, max_bytes: int, timeout: float) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    size = 0
    tmp = dest + ".part"
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp, "wb") as out:  # noqa: S310
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise SourceError("Le fichier image est trop gros pour être téléchargé.")
                out.write(chunk)
        os.replace(tmp, dest)
        return size
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ── Requêtes JSON ─────────────────────────────────────────────────────────
def _retry_delay(headers: dict, attempt: int) -> float:
    lowered = {str(k).lower(): v for k, v in headers.items()}
    try:
        return min(float(lowered.get("retry-after", "")), MAX_RETRY_WAIT_S)
    except (TypeError, ValueError):
        return min(1.5 * attempt, MAX_RETRY_WAIT_S)


async def _json_request(method: str, url: str, body: bytes | None, headers: dict, *,
                        ttl: float, retries: int, cache_key: str, name: str):
    now = time.monotonic()
    hit = _cache.get(cache_key)
    if ttl and hit and now - hit[0] < ttl:
        return hit[1]

    last = "réponse invalide"
    for attempt in range(1, retries + 1):
        try:
            status, resp_headers, data = await asyncio.to_thread(_fetch, method, url, body, headers, TIMEOUT_S)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = f"connexion impossible ({getattr(exc, 'reason', exc)})"
            status, resp_headers, data = 0, {}, b""
        else:
            if status == 200:
                try:
                    value = json.loads(data.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    raise SourceError(f"{name} a renvoyé une réponse illisible.") from None
                if ttl:
                    if len(_cache) >= CACHE_MAX:
                        _cache.pop(next(iter(_cache)))
                    _cache[cache_key] = (now, value)
                return value
            if status in (401, 403):
                raise SourceError(f"{name} refuse l'accès (clé API invalide ou manquante ?).")
            if status == 404:
                raise SourceError(f"{name} : introuvable.")
            last = f"erreur {status}"
            if status not in RETRY_STATUS:
                break
        if attempt < retries:
            await _sleep(_retry_delay(resp_headers, attempt))
    raise SourceError(f"{name} ne répond pas ({last}). Réessaie dans un instant.")


async def get_json(url: str, params: dict | None = None, headers: dict | None = None, *,
                   name: str = "Le site", ttl: float = CACHE_TTL_S, retries: int = 3):
    full = url + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}
    key = "GET " + full + json.dumps(sorted(hdrs.items() if headers else []), default=str)
    return await _json_request("GET", full, None, hdrs, ttl=ttl, retries=retries, cache_key=key, name=name)


async def post_json(url: str, payload: dict, headers: dict | None = None, *,
                    name: str = "Le site", ttl: float = CACHE_TTL_S, retries: int = 3):
    body = json.dumps(payload).encode("utf-8")
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json",
            "Content-Type": "application/json", **(headers or {})}
    key = "POST " + url + body.decode("utf-8")
    return await _json_request("POST", url, body, hdrs, ttl=ttl, retries=retries, cache_key=key, name=name)


# ── Fichiers ──────────────────────────────────────────────────────────────
async def download(url: str, dest: str, *, max_bytes: int = 60 * 1024 * 1024, retries: int = 2) -> int:
    """Télécharge `url` vers `dest` ; retourne la taille en octets."""
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    last = ""
    for attempt in range(1, retries + 1):
        try:
            return await asyncio.to_thread(_download_sync, url, dest, max_bytes, TIMEOUT_S * 3)
        except SourceError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = str(getattr(exc, "reason", exc))
            if attempt < retries:
                await _sleep(1.5 * attempt)
    raise SourceError(f"Téléchargement de l'image impossible ({last}).")


def clear_cache() -> None:
    _cache.clear()


async def fetch_bytes(url: str, scratch_dir: str, *, max_bytes: int = 8 * 1024 * 1024) -> bytes | None:
    """Petit fichier en mémoire (vignettes). None si ça échoue : une vignette
    manquante ne doit pas faire échouer toute la planche."""
    import uuid

    dest = os.path.join(scratch_dir, f"thumb_{uuid.uuid4().hex}")
    try:
        await download(url, dest, max_bytes=max_bytes, retries=2)
        return await asyncio.to_thread(lambda: open(dest, "rb").read())
    except (JobError, OSError):
        return None
    finally:
        try:
            os.remove(dest)
        except OSError:
            pass
