"""Domain models for the scraper's instrument catalog."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(kw_only=True, slots=True)
class _CatalogEntry:
    id: str
    name: dict[str, str]
    qid: str | None = None
    aliases: dict[str, list[str]] | None = None
    short_name: dict[str, str] | None = None
    abbreviations: dict[str, list[str]] | None = None
    exact_match: list[str] | None = None
    broad_match: list[str] | None = None
    source: list[str] | None = None


@dataclass(kw_only=True, slots=True)
class Transposition:
    """Written-to-sounding pitch offset in steps, semitones, and octaves."""

    diatonic: int
    chromatic: int
    octave_change: int | None = None


@dataclass(kw_only=True, slots=True)
class Instrument(_CatalogEntry):
    """An instrument or voice and its more specific variants."""

    music_xml_sound_id: str | None = None
    transposition: Transposition | None = None
    subinstruments: list[Instrument] = field(default_factory=list)


@dataclass(kw_only=True, slots=True)
class InstrumentFamily(_CatalogEntry):
    """Instruments and subfamilies sharing a MusicXML sound ID prefix."""

    music_xml_sound_prefix: str
    subfamilies: list[InstrumentFamily] = field(default_factory=list)
    instruments: list[Instrument] = field(default_factory=list)
