"""Discover and enrich musical instruments using Wikidata."""

import json
import re
from collections.abc import Iterator
from email.utils import parsedate_to_datetime
from itertools import batched
from time import sleep, time
from unicodedata import category, name as unicode_name, normalize
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .models import Instrument, InstrumentFamily

API_URL = "https://www.wikidata.org/w/api.php"
SPARQL_URL = "https://query-next.wikidata.org/sparql"
USER_AGENT = (
    "OrchestralIndex/0.1 (https://github.com/composerPigeon/orchestral-index)"
)
LANGUAGE_TAG = re.compile(r"[a-z]{2,8}(?:-[a-z0-9]{1,8})*")
DISCOVERY_LIMIT = 20


def discover_qids(
    families: list[InstrumentFamily],
    *,
    prefix: str,
    after: str = "",
) -> None:
    instruments = sorted(
        (
            entry
            for entry in _catalog_entries(families)
            if isinstance(entry, Instrument)
            and (entry.id == prefix or entry.id.startswith(f"{prefix}."))
            and entry.id > after
            and entry.qid is None
        ),
        key=lambda entry: entry.id,
    )
    pending = []
    searches: dict[str, set[str]] = {}
    for instrument in instruments[:DISCOVERY_LIMIT]:
        name = instrument.name["en"]
        if name not in searches:
            searches[name] = _search_instrument(name)
        pending.append((instrument, _normalize_name(name), searches[name]))

    matches = _query_instrument_matches(
        {(name, qid) for _, name, candidates in pending for qid in candidates}
    )
    for instrument, name, candidates in pending:
        qualified = candidates & matches.get(name, set())
        if len(qualified) == 1:
            instrument.qid = qualified.pop()
            print(f"{instrument.id}: {instrument.qid}", flush=True)
    if len(instruments) > DISCOVERY_LIMIT:
        print(f"To continue discovery, add --discovery-after {pending[-1][0].id}", flush=True)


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


def _query_instrument_matches(candidates: set[tuple[str, str]]) -> dict[str, set[str]]:
    matches: dict[str, set[str]] = {}
    for batch in batched(sorted(candidates), 50):
        values = " ".join(
            f"({json.dumps(name, ensure_ascii=False)} wd:{qid})" for name, qid in batch
        )
        # SPARQL handles plain ASCII names. Keep other literals for Unicode
        # normalization, including case folding, accents, and accidentals.
        query = f"""
PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX p: <http://www.wikidata.org/prop/>
PREFIX ps: <http://www.wikidata.org/prop/statement/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
SELECT DISTINCT ?needle ?item ?name WHERE {{
  VALUES (?needle ?item) {{ {values} }}
  FILTER EXISTS {{
    {{
      ?item p:P1762 ?statement .
      ?statement ps:P1762 ?classification .
    }}
    UNION
    {{
      VALUES ?class {{ wd:Q34379 wd:Q110295396 }}
      {{
        ?item p:P31 ?statement .
        ?statement ps:P31 ?class .
      }}
      UNION
      {{
        ?item p:P279 ?statement .
        ?statement ps:P279 ?class .
      }}
    }}
    ?statement wikibase:rank ?rank .
    FILTER(?rank != wikibase:DeprecatedRank)
  }}
  ?item (rdfs:label|skos:altLabel) ?name .
  FILTER(
    REGEX(STR(?name), "[^A-Za-z0-9 -]") ||
    REPLACE(REPLACE(LCASE(STR(?name)), "[ -]+", " "), "^ | $", "") = ?needle
  )
}}
"""
        result = _request(
            {"query": query},
            url=SPARQL_URL,
            accept="application/sparql-results+json",
        )
        for row in result["results"]["bindings"]:
            needle = row["needle"]["value"]
            if _normalize_name(row["name"]["value"]) == needle:
                qid = row["item"]["value"].rsplit("/", 1)[-1]
                matches.setdefault(needle, set()).add(qid)
    return matches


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


def enrich_catalog(families: list[InstrumentFamily], *, fetch_metadata: bool) -> None:
    entries = []
    for entry in _catalog_entries(families):
        qid = entry.qid
        if qid is not None:
            item_url = f"https://www.wikidata.org/entity/{qid}"
            entry.exact_match = list(dict.fromkeys([*(entry.exact_match or []), item_url]))
            entries.append((entry, qid))
    if not fetch_metadata:
        return

    entities = _fetch_entities({qid for _, qid in entries})

    for entry, qid in entries:
        entity = entities.get(qid)
        if entity is None or "missing" in entity:
            raise RuntimeError(f"Wikidata did not return item {qid}")
        _apply_entity(entry, entity)


def _catalog_entries(
    families: list[InstrumentFamily],
) -> Iterator[InstrumentFamily | Instrument]:
    for family in families:
        yield family
        yield from _walk_instruments(family.instruments)
        yield from _catalog_entries(family.subfamilies)


def _walk_instruments(instruments: list[Instrument]) -> Iterator[Instrument]:
    for instrument in instruments:
        yield instrument
        yield from _walk_instruments(instrument.subinstruments)


def _fetch_entities(qids: set[str]) -> dict:
    entities = {}
    for batch in batched(sorted(qids), 50):
        result = _request(
            {
                "action": "wbgetentities",
                "ids": "|".join(batch),
                "props": "labels|aliases|claims",
            }
        )
        entities.update(result["entities"])
    return entities


def _request(
    parameters: dict[str, str | int],
    *,
    url: str = API_URL,
    accept: str = "application/json",
) -> dict:
    if url == API_URL:
        parameters = {"format": "json", "maxlag": 5, **parameters}
    query = urlencode(parameters)
    request = Request(
        f"{url}?{query}",
        headers={"User-Agent": USER_AGENT, "Accept": accept},
    )
    sleep(1)
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as response:
                payload = json.load(response)
                retry_after = response.headers.get("Retry-After")
        except HTTPError as error:
            if error.code not in {429, 503}:
                raise
            with error:
                retry_after = error.headers.get("Retry-After")
                message = f"HTTP {error.code}"
        else:
            error = payload.get("error")
            if error is None:
                return payload
            message = error.get("info", error["code"])
            if error["code"] not in {"maxlag", "ratelimited"}:
                raise RuntimeError(f"Wikidata request failed: {message}")

        delay = max(5 * 2**attempt, _retry_delay(retry_after))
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


def _apply_entity(entry: InstrumentFamily | Instrument, entity: dict) -> None:
    names = {
        language: label["value"]
        for language, label in entity.get("labels", {}).items()
        if LANGUAGE_TAG.fullmatch(language) and label["value"].strip()
    }
    entry.name.update(names)

    aliases = dict(entry.aliases or {})
    for language, values in entity.get("aliases", {}).items():
        if LANGUAGE_TAG.fullmatch(language):
            distinct = dict.fromkeys(
                [*aliases.get(language, []), *(alias["value"] for alias in values)]
            )
            alternates = [
                value
                for value in distinct
                if value.strip() and value != entry.name.get(language)
            ]
            if alternates:
                aliases[language] = alternates
    entry.aliases = aliases or None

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
