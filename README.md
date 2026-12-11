# Orchestral Index

Orchestral Index is a planned instrument and orchestral part dictionary for software that works with musical scores, including React apps that split scores into parts.

## Repository layout

| Path | Purpose |
| --- | --- |
| `data/index.json` | Seed dictionary as a JSON array. |
| `data/index.context.json` | External context for interpreting the array as JSON-LD. |
| `data/index.schema.json` | JSON Schema for the compact corpus format. |
| `src/scraper` | Python scraper and dataset generation code. The root `pyproject.toml` and `uv.lock` manage this development environment. |
| `packages/python/` | Python consumer package. |
| `packages/javascript/` | JavaScript consumer package for Node.js and browser apps, including React. |
| `packages/dotnet/` | .NET consumer package. |
| `packages/java/` | Java consumer package. |
| `packages/go/` | Go consumer package. |

## Dataset and packages

The current corpus is hand-curated. The scraper will generate `data/index.json` as source imports are added. Each package will bundle the canonical JSON and expose a language-native API. The JavaScript package is intended to work in browser builds without Node.js file access.

The package directories reserve space for independent packaging and releases. The project website will live in a separate repository.

## Corpus format

The corpus is a top-level array of `InstrumentFamily` records. Each family has an `subfamilies` array of subfamilies and an `instrument` array of its direct `Instrument` records. Each instrument has an `instrumentType` array of concrete variants, which is empty when there are none. A score part such as Flute 2 doubling piccolo refers to multiple entries and belongs to the score.

The first segment of the MusicXML sound ID selects the top-level family. Further category segments select subfamilies. For example, Woodwinds has the `musicXmlSoundPrefix` `wind`, and its Reed woodwinds subfamily has the prefix `wind.reed`. Clarinet has the sound ID `wind.reed.clarinet` and belongs directly to Reed woodwinds. A variant extends the base instrument’s full sound ID, so `wind.reed.clarinet.a` belongs to Clarinet. Transposition and staff labels apply to the entry that declares them.

- Use the record's compact `id` as its catalog key. The `oi:` and `terms:` prefixes use the placeholder domain `orchestralindex.example`. Choose a permanent domain before publishing stable expanded RDF identifiers.
- `name`, `aliases`, `shortName`, and `abbreviations` are language maps keyed by lowercase language tags such as `en` and `cs`. Use `name` for the preferred display label, `aliases` for alternate names, `shortName` for the preferred staff label, and `abbreviations` for attested short forms used in matching. The seed staff labels are editorial defaults. Look up the requested name and fall back to the required English label when it is missing.
- Use `exactMatch` for an equivalent external concept and `broadMatch` when the external concept covers a wider category. `source` points to reference material for the record.
- `musicXmlSoundId` stores the standard MusicXML string independently of the catalog key. The seed uses selected identifiers from MusicXML 4.0.
- `transposition` describes how to move from written to sounding pitch. `diatonic` counts letter-name steps, `chromatic` counts semitones, and `octaveChange` adds octaves separately and defaults to zero. An absent transposition means the corpus supplies no default. An explicit pair of zeroes represents a concert-pitch instrument.

Validate the file with a Draft 2020-12 JSON Schema validator. For RDF processing, pass the contents of `data/index.context.json` as the JSON-LD 1.1 processor's `expandContext` option. Check unique record IDs and ensure each child’s sound prefix or ID extends its parent’s prefix or ID at a dot boundary.
