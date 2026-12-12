"""Read and write the catalog manifest and individual family files."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import cast


def read_catalog_qids(index_path: Path) -> dict[str, str]:
    try:
        with index_path.open(encoding="utf-8") as catalog_file:
            index = json.load(catalog_file)
    except FileNotFoundError:
        return {}

    qids = {}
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
        if record.get("qid") is not None:
            qids[record["id"]] = record["qid"]
        for key in ("subfamilies", "instrument", "subinstruments"):
            pending.extend((child, directory) for child in record.get(key, []))
    return qids


def write_catalog(index_path: Path, families: list[dict[str, object]]) -> None:
    directory = index_path.parent / "families"
    directory.mkdir(exist_ok=True)
    root_links = [
        _write_family(family, directory, relative_to=index_path.parent)
        for family in families
    ]
    _write_json(index_path, {"families": root_links})


def _write_family(
    family: dict[str, object], directory: Path, *, relative_to: Path
) -> dict[str, str]:
    family_id = cast(str, family["id"])
    path = directory / f"{family_id}.json"
    subfamilies = cast(list[dict[str, object]], family["subfamilies"])
    subfamily_links = [
        _write_family(child, directory, relative_to=directory) for child in subfamilies
    ]
    _write_json(path, {**family, "subfamilies": subfamily_links})
    return {"id": family_id, "file": path.relative_to(relative_to).as_posix()}


def _write_json(path: Path, content: dict[str, object]) -> None:
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete_on_close=False
    ) as output:
        json.dump(content, output, ensure_ascii=False, indent=2)
        output.write("\n")
        output.close()
        Path(output.name).replace(path)
