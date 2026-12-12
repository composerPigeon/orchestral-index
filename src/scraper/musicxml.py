"""Download MusicXML sounds and assemble the instrument hierarchy."""

from urllib.request import urlopen
from xml.etree import ElementTree

from .models import Instrument, InstrumentFamily

SOUNDS_URL = "https://raw.githubusercontent.com/w3c/musicxml/v4.0/schema/sounds.xml"

# MusicXML lists variants under these instrument prefixes without a base sound.
INSTRUMENT_PREFIX_NAMES = {
    "pitched-percussion.ranat": "Ranat",
    "strings.lyra": "Lyra",
    "wind.flutes.koncovka": "Koncovka",
    "wind.flutes.overtone": "Overtone flute",
}
SKIPPED_PREFIXES = {"effect.door", "strings.violono", "synth.tone"}


def build_catalog(
    sound_ids: set[str], qids: dict[str, str] | None = None
) -> list[InstrumentFamily]:
    qids = qids or {}
    roots: list[InstrumentFamily] = []
    families: dict[str, InstrumentFamily] = {}
    instruments: dict[str, Instrument] = {}
    implied_instruments = {
        prefix
        for prefix in INSTRUMENT_PREFIX_NAMES
        if any(sound_id.startswith(f"{prefix}.") for sound_id in sound_ids)
    }

    for sound_id in sorted(sound_ids | implied_instruments):
        segments = sound_id.split(".")
        parent_family = None
        parent_instrument = None
        name_start = len(segments) - 1
        for depth in range(1, len(segments)):
            prefix = ".".join(segments[:depth])
            ancestor = instruments.get(prefix)
            if ancestor is not None:
                if parent_instrument is None:
                    name_start = depth - 1
                parent_instrument = ancestor
            if parent_instrument is not None:
                continue
            if prefix in SKIPPED_PREFIXES:
                continue

            family = families.get(prefix)
            if family is None:
                family = InstrumentFamily(
                    id=prefix,
                    name={"en": _display_name([segments[depth - 1]])},
                    qid=qids.get(prefix),
                    music_xml_sound_prefix=prefix,
                )
                families[prefix] = family
                siblings = roots if parent_family is None else parent_family.subfamilies
                siblings.append(family)
            parent_family = family
        registered = sound_id in sound_ids
        instrument = Instrument(
            id=sound_id,
            name={
                "en": INSTRUMENT_PREFIX_NAMES.get(sound_id)
                or _display_name(segments[name_start:])
            },
            qid=qids.get(sound_id),
            music_xml_sound_id=sound_id if registered else None,
            source=[SOUNDS_URL] if registered else None,
        )
        if parent_instrument is not None:
            parent_instrument.subinstruments.append(instrument)
        elif parent_family is not None:
            parent_family.instruments.append(instrument)
        else:
            raise ValueError(f"{sound_id}: expected a MusicXML family and instrument")
        instruments[sound_id] = instrument

    return roots


def _display_name(segments: list[str]) -> str:
    return " ".join(segments).replace("-", " ").capitalize()


def download_sound_ids() -> set[str]:
    with urlopen(SOUNDS_URL, timeout=30) as response:
        sounds = ElementTree.parse(response).getroot()
    sound_ids = {sound.attrib["id"] for sound in sounds.findall("sound")}
    if not sound_ids:
        raise ValueError("No sound IDs found in the MusicXML definitions")
    return sound_ids
