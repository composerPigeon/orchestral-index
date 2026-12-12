"""Read and write the catalog manifest and individual family files."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import cast

INDEX_PATH = Path(__file__).resolve().parents[2] / "data" / "index.json"


def read_catalog_entries(index_path: Path) -> dict[str, dict]:
    try:
        with index_path.open(encoding="utf-8") as catalog_file:
            index = json.load(catalog_file)
    except FileNotFoundError:
        return {}

    entries = {}
    # Older catalogs stored the full family records directly in the index.
    roots = index if isinstance(index, list) else index["families"]
    pending = [(record, index_path.parent) for record in roots]
    while pending:
        record, directory = pending.pop()
        if "file" in record:
            path = directory / record["file"]
            with path.open(encoding="utf-8") as family_file:
                record = json.load(family_file)
            directory = path.parent
        entries[record["id"]] = record
        for key in ("subfamilies", "instrument", "subinstruments"):
            pending.extend((child, directory) for child in record.get(key, []))
    return entries


def write_catalog(index_path: Path, families: list[dict[str, object]]) -> None:
    directory = index_path.parent / "families"
    directory.mkdir(exist_ok=True)
    root_links = [
        _write_family(family, directory, relative_to=index_path.parent)
        for family in families
    ]
    write_json(index_path, {"families": root_links})


def _write_family(
    family: dict[str, object], directory: Path, *, relative_to: Path
) -> dict[str, str]:
    family_id = cast(str, family["id"])
    path = directory / f"{family_id}.json"
    subfamilies = cast(list[dict[str, object]], family["subfamilies"])
    subfamily_links = [
        _write_family(child, directory, relative_to=directory) for child in subfamilies
    ]
    write_json(path, {**family, "subfamilies": subfamily_links})
    return {"id": family_id, "file": path.relative_to(relative_to).as_posix()}


def write_json(path: Path, content: dict[str, object]) -> None:
    serialized = json.dumps(content, ensure_ascii=False, indent=2) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == serialized:
        return
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete_on_close=False
    ) as output:
        output.write(serialized)
        output.close()
        Path(output.name).replace(path)
