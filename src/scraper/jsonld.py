"""Serialize scraper records to the compact Orchestral Index JSON-LD format."""

from collections.abc import Iterable

from .models import Instrument, InstrumentFamily


def serialize_catalog(families: Iterable[InstrumentFamily]) -> list[dict[str, object]]:
    return [_serialize_entry(family) for family in families]


def _serialize_entry(
    entry: InstrumentFamily | Instrument,
) -> dict[str, object]:
    result: dict[str, object] = {
        "id": entry.id,
        "type": ["skos:Concept", f"terms:{type(entry).__name__}"],
        "name": entry.name,
        "qid": entry.qid,
    }
    optional_fields = {
        "aliases": entry.aliases,
        "shortName": entry.short_name,
        "abbreviations": entry.abbreviations,
        "exactMatch": entry.exact_match,
        "broadMatch": entry.broad_match,
        "source": entry.source,
    }
    result.update(
        (key, value) for key, value in optional_fields.items() if value is not None
    )
    if isinstance(entry, InstrumentFamily):
        result["musicXmlSoundPrefix"] = entry.music_xml_sound_prefix
        subfamilies = []
        for subfamily in entry.subfamilies:
            parent_prefix, _, segment = subfamily.music_xml_sound_prefix.rpartition(".")
            if parent_prefix != entry.music_xml_sound_prefix or not segment:
                raise ValueError(
                    f"{subfamily.id}: expected a direct subfamily of "
                    f"{entry.music_xml_sound_prefix}"
                )
            subfamilies.append(_serialize_entry(subfamily))
        result["subfamilies"] = subfamilies
        result["instrument"] = _serialize_children(
            entry.instruments, entry.music_xml_sound_prefix
        )
        return result

    if entry.music_xml_sound_id is not None:
        result["musicXmlSoundId"] = entry.music_xml_sound_id
    result["subinstruments"] = _serialize_children(
        entry.subinstruments, entry.music_xml_sound_id or entry.id
    )
    transposition = entry.transposition
    if transposition is not None:
        pitch_offset = {
            "diatonic": transposition.diatonic,
            "chromatic": transposition.chromatic,
        }
        if transposition.octave_change is not None:
            pitch_offset["octaveChange"] = transposition.octave_change
        result["transposition"] = pitch_offset

    return result


def _serialize_children(
    children: Iterable[Instrument], parent_prefix: str
) -> list[dict[str, object]]:
    result = []
    for child in children:
        sound_id = child.music_xml_sound_id or child.id
        if not sound_id.startswith(f"{parent_prefix}."):
            raise ValueError(
                f"{child.id}: MusicXML sound ID does not match parent {parent_prefix}"
            )
        result.append(_serialize_entry(child))
    return result
