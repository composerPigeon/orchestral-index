"""Discover and enrich musical instruments using Wikidata."""

import json
import re
from collections.abc import Iterator
from email.utils import parsedate_to_datetime
from itertools import batched
from time import sleep, time
from unicodedata import category, name as unicode_name, normalize
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .models import Instrument, InstrumentFamily, catalog_entries

API_URL = "https://www.wikidata.org/w/api.php"
USER_AGENT = (
    "OrchestralIndex/0.1 (https://github.com/composerPigeon/orchestral-index)"
)
LANGUAGE_TAG = re.compile(r"[a-z]{2,8}(?:-[a-z0-9]{1,8})*")
DISCOVERY_LIMIT = 20
INSTRUMENT_CLASSES = {"Q34379", "Q110295396"}


def discover_qids(
    families: list[InstrumentFamily],
    *,
    prefix: str,
    after: str = "",
) -> dict:
    instruments = _discovery_candidates(families, prefix=prefix, after=after)
    batch = instruments[:DISCOVERY_LIMIT]
    entities = discover_batch(batch)
    if len(instruments) > DISCOVERY_LIMIT:
        print(f"To continue discovery, add --discovery-after {batch[-1].id}", flush=True)
    return entities


def discover_all(
    families: list[InstrumentFamily], *, after: str
) -> Iterator[str]:
    instruments = _discovery_candidates(families, prefix="", after=after)
    for batch in batched(instruments, DISCOVERY_LIMIT):
        discover_batch(batch)
        yield batch[-1].id


def _discovery_candidates(
    families: list[InstrumentFamily], *, prefix: str, after: str
) -> list[Instrument]:
    return sorted(
        (
            entry
            for entry in catalog_entries(families)
            if isinstance(entry, Instrument)
            and (not prefix or entry.id == prefix or entry.id.startswith(f"{prefix}."))
            and entry.id > after
            and entry.qid is None
        ),
        key=lambda entry: entry.id,
    )


def discover_batch(instruments: list[Instrument] | tuple[Instrument, ...]) -> dict:
    pending = []
    searches: dict[str, set[str]] = {}
    for instrument in instruments:
        name = instrument.name["en"]
        if name not in searches:
            searches[name] = _search_instrument(name)
        pending.append((instrument, _normalize_name(name), searches[name]))

    entities = fetch_entities({qid for _, _, candidates in pending for qid in candidates})
    for instrument, name, candidates in pending:
        qualified = {
            qid
            for qid in candidates & entities.keys()
            if _matches_instrument(entities[qid], name)
        }
        if len(qualified) == 1:
            qid = qualified.pop()
            instrument.qid = qid
            apply_entity(instrument, entities[qid])
            print(f"{instrument.id}: {instrument.qid}", flush=True)
    return entities


def _search_instrument(name: str) -> set[str]:
    term = name.replace("\\", "\\\\").replace('"', '\\"')
    result = _request(
        {
            "action": "query",
            "list": "search",
            "srsearch": f'inlabel:"{term}@*"',
            "srnamespace": 0,
            "srlimit": 20,
            "srprop": "",
        }
    )
    return {
        candidate["title"]
        for candidate in result["query"]["search"]
        if re.fullmatch(r"Q[1-9][0-9]*", candidate["title"])
    }


def _matches_instrument(entity: dict, name: str) -> bool:
    labels = entity.get("labels", {}).values()
    aliases = entity.get("aliases", {}).values()
    if not (
        any(_normalize_name(label["value"]) == name for label in labels)
        or any(_normalize_name(alias["value"]) == name for group in aliases for alias in group)
    ):
        return False

    claims = entity.get("claims", {})
    for property_id in ("P1762", "P31", "P279"):
        for statement in claims.get(property_id, []):
            value = statement["mainsnak"].get("datavalue")
            if statement.get("rank") == "deprecated" or value is None:
                continue
            if property_id == "P1762" or (
                value["type"] == "wikibase-entityid"
                and value["value"].get("id") in INSTRUMENT_CLASSES
            ):
                return True
    return False


def _normalize_name(name: str) -> str:
    name = name.replace("♭", " flat ").replace("♯", " sharp ").replace("#", " sharp ")
    characters = []
    latin = False
    for character in normalize("NFKD", name).casefold():
        kind = category(character)
        if kind.startswith("M"):
            if not latin:
                characters.append(character)
            continue
        latin = unicode_name(character, "").startswith("LATIN ")
        if kind.startswith("P"):
            characters.append(" ")
        else:
            characters.append(character)
    return " ".join(normalize("NFC", "".join(characters)).split())


def enrich_catalog(
    families: list[InstrumentFamily],
    *,
    fetch_metadata: bool,
    prefetched: dict | None = None,
) -> None:
    entries = []
    for entry in catalog_entries(families):
        qid = entry.qid
        if qid is not None:
            item_url = f"https://www.wikidata.org/entity/{qid}"
            entry.exact_match = list(dict.fromkeys([*(entry.exact_match or []), item_url]))
            entries.append((entry, qid))
    if not fetch_metadata:
        return

    entities = dict(prefetched or {})
    entities.update(fetch_entities({qid for _, qid in entries} - entities.keys()))

    for entry, qid in entries:
        entity = entities.get(qid)
        if entity is None or "missing" in entity:
            raise RuntimeError(f"Wikidata did not return item {qid}")
        apply_entity(entry, entity)


def fetch_entities(qids: set[str], *, props: str = "labels|aliases|claims") -> dict:
    entities = {}
    for batch in batched(sorted(qids), 50):
        result = _request(
            {
                "action": "wbgetentities",
                "ids": "|".join(batch),
                "props": props,
            }
        )
        entities.update(result["entities"])
    return entities


def _request(parameters: dict[str, str | int]) -> dict:
    query = urlencode({"format": "json", "maxlag": 5, **parameters})
    request = Request(
        f"{API_URL}?{query}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    sleep(1)
    for attempt in range(3):
        minimum_delay = 5
        try:
            with urlopen(request, timeout=30) as response:
                payload = json.load(response)
                retry_after = response.headers.get("Retry-After")
        except HTTPError as error:
            if error.code not in {429, 502, 503, 504}:
                raise
            with error:
                retry_after = error.headers.get("Retry-After")
                message = f"HTTP {error.code}"
        except (URLError, TimeoutError) as error:
            retry_after = None
            message = str(error)
        else:
            error = payload.get("error")
            if error is None:
                return payload
            message = error.get("info", error["code"])
            if "search is currently too busy" in message.casefold():
                minimum_delay = 20
            elif error["code"] not in {"maxlag", "ratelimited"}:
                raise RuntimeError(f"Wikidata request failed: {message}")

        delay = max(minimum_delay * 2**attempt, _retry_delay(retry_after))
        if attempt == 2 or delay > 60:
            raise RuntimeError(f"Wikidata request deferred: {message}")
        sleep(delay)

    raise AssertionError("unreachable")


def _retry_delay(retry_after: str | None) -> float:
    if not retry_after:
        return 0
    if retry_after.isdecimal():
        return int(retry_after)
    try:
        return max(0, parsedate_to_datetime(retry_after).timestamp() - time())
    except (ValueError, OverflowError):
        return 0


def entity_labels(entity: dict) -> tuple[dict[str, str], dict[str, list[str]]]:
    names = {
        language: label["value"]
        for language, label in entity.get("labels", {}).items()
        if LANGUAGE_TAG.fullmatch(language) and label["value"].strip()
    }
    aliases = {
        language: [alias["value"] for alias in values if alias["value"].strip()]
        for language, values in entity.get("aliases", {}).items()
        if LANGUAGE_TAG.fullmatch(language)
    }
    return names, aliases


def merge_aliases(
    names: dict[str, str], existing: dict[str, list[str]], incoming: dict[str, list[str]]
) -> dict[str, list[str]] | None:
    merged = {}
    for language in dict.fromkeys([*existing, *incoming]):
        alternates = [
            alias
            for alias in dict.fromkeys([*existing.get(language, []), *incoming.get(language, [])])
            if alias.strip() and alias != names.get(language)
        ]
        if alternates:
            merged[language] = alternates
    return merged or None


def apply_entity(entry: InstrumentFamily | Instrument, entity: dict) -> None:
    names, aliases = entity_labels(entity)
    entry.name.update(names)
    entry.aliases = merge_aliases(entry.name, entry.aliases or {}, aliases)

    short_names = {}
    statements = entity.get("claims", {}).get("P1813", [])
    for rank in ("preferred", "normal"):
        for statement in statements:
            if statement.get("rank") != rank:
                continue
            value = statement["mainsnak"].get("datavalue", {}).get("value", {})
            language = value.get("language", "")
            text = value.get("text", "")
            if LANGUAGE_TAG.fullmatch(language) and text.strip():
                short_names.setdefault(language, text)
    entry.short_name = {**(entry.short_name or {}), **short_names} or None
