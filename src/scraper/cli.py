"""Command-line entry point for the Orchestral Index scraper."""

import json
from argparse import ArgumentParser
from pathlib import Path

from .catalog_files import INDEX_PATH, read_catalog_entries, write_catalog, write_json
from .jsonld import serialize_catalog
from .models import InstrumentFamily, catalog_entries
from .musicxml import build_catalog, download_sound_ids
from .wikidata import discover_all, discover_qids, enrich_catalog


def _discover_full_catalog(
    index_path: Path,
    families: list[InstrumentFamily],
    existing: dict[str, dict],
    *,
    after: str,
    refresh: bool,
) -> None:
    checkpoint = index_path.with_name(".wikidata-discovery.json")
    if not after and checkpoint.exists():
        after = json.loads(checkpoint.read_text(encoding="utf-8"))["after"]
        print(f"Resuming discovery after {after}", flush=True)

    for entry in catalog_entries(families):
        if entry.qid is not None:
            previous = existing[entry.id]
            entry.name.update(previous.get("name", {}))
            entry.aliases = previous.get("aliases")
            entry.short_name = previous.get("shortName")
            entry.exact_match = previous.get("exactMatch")

    for cursor in discover_all(families, after=after):
        enrich_catalog(families, fetch_metadata=False)
        write_catalog(index_path, serialize_catalog(families))
        write_json(checkpoint, {"after": cursor})
        print(f"Saved discovery through {cursor}", flush=True)

    if refresh:
        enrich_catalog(families, fetch_metadata=True)
    write_catalog(index_path, serialize_catalog(families))
    checkpoint.unlink(missing_ok=True)
    print("Full Wikidata discovery complete.", flush=True)


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument(
        "--wikidata", action="store_true", help="Enrich reviewed Wikidata matches"
    )
    parser.add_argument(
        "--discover-qids", metavar="PREFIX|all",
        help="Discover missing Wikidata IDs in a branch or across the whole catalog",
    )
    parser.add_argument(
        "--discovery-after", default="", metavar="ID",
        help="Resume QID discovery after this catalog ID",
    )
    args = parser.parse_args()
    if args.discovery_after and not args.discover_qids:
        parser.error("--discovery-after requires --discover-qids")

    sound_ids = download_sound_ids()

    existing = read_catalog_entries(INDEX_PATH)
    qids = {
        identifier: entry["qid"]
        for identifier, entry in existing.items()
        if entry.get("qid")
    }
    families = build_catalog(sound_ids, qids)
    if args.discover_qids == "all":
        _discover_full_catalog(
            INDEX_PATH, families, existing, after=args.discovery_after, refresh=args.wikidata
        )
        return
    prefetched = None
    if args.discover_qids:
        prefetched = discover_qids(
            families,
            prefix=args.discover_qids,
            after=args.discovery_after,
        )
    enrich_catalog(
        families,
        fetch_metadata=args.wikidata or bool(args.discover_qids),
        prefetched=prefetched,
    )

    write_catalog(INDEX_PATH, serialize_catalog(families))
