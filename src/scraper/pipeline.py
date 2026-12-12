"""Catalog workflow operations shared independently of Airflow."""

from collections.abc import Iterable
from itertools import batched
from pathlib import Path

from .catalog_files import read_catalog_entries, write_catalog
from .jsonld import serialize_catalog
from .models import Instrument, Transposition, catalog_entries
from .musicxml import build_catalog
from .wikidata import (
    DISCOVERY_LIMIT,
    discover_batch,
    enrich_catalog,
    entity_labels,
    fetch_entities,
    merge_aliases,
)


def plan_hierarchy(sound_ids: list[str], index_path: Path) -> dict:
    existing = read_catalog_entries(index_path)
    candidates = []
    linked = []
    for entry in catalog_entries(build_catalog(set(sound_ids))):
        qid = existing.get(entry.id, {}).get("qid")
        if qid:
            linked.append({"id": entry.id, "qid": qid})
        elif isinstance(entry, Instrument):
            candidates.append({"id": entry.id, "name": entry.name["en"]})
    return {
        "discovery": [list(batch) for batch in batched(candidates, DISCOVERY_LIMIT)],
        "linked": linked,
    }


def join_qid_batch(batch: list[dict[str, str]]) -> list[dict]:
    instruments = [
        Instrument(id=record["id"], name={"en": record["name"]}) for record in batch
    ]
    entities = discover_batch(instruments)
    results = []
    for entry in instruments:
        if entry.qid is not None:
            names, aliases = entity_labels(entities[entry.qid])
            results.append({"id": entry.id, "qid": entry.qid, "name": names, "aliases": aliases})
    return results


def merge_qids(linked: list[dict], joined: Iterable[list[dict]]) -> list[list[dict]]:
    records = {record["id"]: record for batch in joined for record in batch}
    records.update((record["id"], record) for record in linked)
    # Keep records pointing to the same Wikidata item in a single request.
    by_qid = {}
    for record in records.values():
        by_qid.setdefault(record["qid"], []).append(record)
    return [
        [record for group in batch for record in group]
        for batch in batched(by_qid.values(), 50)
    ]


def lookup_labels(batch: list[dict]) -> list[dict]:
    cached = {
        record["qid"]: {"name": record["name"], "aliases": record["aliases"]}
        for record in batch
        if "name" in record
    }
    pending = {record["qid"] for record in batch} - cached.keys()
    entities = fetch_entities(pending, props="labels|aliases")
    results = []
    for record in batch:
        qid = record["qid"]
        if qid in cached:
            values = cached[qid]
        else:
            entity = entities.get(qid)
            if entity is None or "missing" in entity:
                raise RuntimeError(f"Wikidata did not return item {qid}")
            names, aliases = entity_labels(entity)
            values = {"name": names, "aliases": aliases}
        results.append({"id": record["id"], "qid": qid, **values})
    return results


def publish_catalog(
    sound_ids: list[str],
    labels: Iterable[list[dict]],
    index_path: Path,
) -> dict[str, int]:
    existing = read_catalog_entries(index_path)
    linked = {identifier for identifier, record in existing.items() if record.get("qid")}
    metadata = {identifier: dict(record) for identifier, record in existing.items()}
    for batch in labels:
        for record in batch:
            previous = metadata.setdefault(record["id"], {})
            if previous.get("qid") in (None, record["qid"]):
                names = {**previous.get("name", {}), **record["name"]}
                aliases = merge_aliases(names, previous.get("aliases") or {}, record["aliases"] or {})
                previous.update(qid=record["qid"], name=names, aliases=aliases)
    families = build_catalog(
        set(sound_ids),
        {identifier: record["qid"] for identifier, record in metadata.items() if record.get("qid")},
    )
    for entry in catalog_entries(families):
        previous = metadata.get(entry.id, {})
        entry.abbreviations = previous.get("abbreviations")
        entry.broad_match = previous.get("broadMatch")
        entry.source = previous.get("source", entry.source)
        entry.name.update(previous.get("name", {}))
        entry.aliases = previous.get("aliases")
        entry.short_name = previous.get("shortName")
        entry.exact_match = previous.get("exactMatch")
        if isinstance(entry, Instrument) and (pitch := previous.get("transposition")):
            entry.transposition = Transposition(
                diatonic=pitch["diatonic"],
                chromatic=pitch["chromatic"],
                octave_change=pitch.get("octaveChange"),
            )
    enrich_catalog(families, fetch_metadata=False)
    write_catalog(index_path, serialize_catalog(families))
    instruments = [entry for entry in catalog_entries(families) if isinstance(entry, Instrument)]
    return {
        "newly_matched": sum(entry.qid is not None and entry.id not in linked for entry in instruments),
        "unmapped": sum(entry.qid is None for entry in instruments),
    }
