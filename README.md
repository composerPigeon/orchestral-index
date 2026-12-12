# Orchestral Index

Orchestral Index is a planned instrument and orchestral part dictionary for software that works with musical scores, including React apps that split scores into parts.

## Repository layout

| Path | Purpose |
| --- | --- |
| `src/scraper/airflow/` | Airflow DAG and local Compose configuration. |
| `data/index.json` | Catalog manifest listing the top-level family files. |
| `data/families/` | One JSON document per family or subfamily. |
| `data/index.context.json` | External context for interpreting family documents as JSON-LD. |
| `data/index.schema.json` | JSON Schema for the compact corpus format. |
| `src/scraper/` | MusicXML, Wikidata, and catalog operations used by Airflow and the CLI. |
| `packages/python/` | Python consumer package. |
| `packages/javascript/` | JavaScript consumer package for Node.js and browser apps, including React. |
| `packages/dotnet/` | .NET consumer package. |
| `packages/java/` | Java consumer package. |
| `packages/go/` | Go consumer package. |

## Dataset and packages

Run `python -m src.scraper` from the repository root to download the MusicXML 4.0 sound definitions and regenerate the manifest and family files. This first pass derives IDs, English labels, and the hierarchy from MusicXML sound IDs.

Run `python -m src.scraper --wikidata` to enrich the catalog using the QIDs already recorded in the family files. Wikidata labels, aliases, and short-name statements supply `name`, `aliases`, and `shortName` where available. Every family and instrument has a `qid` field. Matched entries store the Wikidata item ID and link to it through `exactMatch`. Unmapped entries store `null`. To add a reviewed match, set the record’s `qid` in its family file. The scraper carries these QIDs forward when rebuilding the hierarchy. The scraper batches requests and backs off when Wikidata reports rate limiting or replication lag.

Run `python -m src.scraper --discover-qids wind.flutes` to search for missing instrument QIDs, then enrich the catalog. Use an individual sound ID to search only that instrument and its variants. Discovery searches Wikidata labels and aliases across all indexed languages using the name derived from the MusicXML sound ID. The scraper fetches candidate records in Action API batches, compares normalized labels and aliases, and checks classification statements while excluding deprecated ones. It reuses fetched matches for enrichment. It processes up to 20 unmapped instruments per run. Use the printed `--discovery-after` cursor to continue a larger branch. Discovery assigns a QID when exactly one returned candidate matches the instrument name as a label or alias and has Wikidata classification evidence for a musical instrument. Existing QIDs are preserved, and ambiguous or unmatched entries remain `null`.

Run `python -m src.scraper --discover-qids all` for a full discovery pass. The scraper saves the catalog and a local checkpoint after every 20 instruments. Rerun the same command after an interruption to resume. The checkpoint is cleared on completion, so a later pass can revisit instruments still missing QIDs. Full discovery reuses existing Wikidata metadata and enriches new matches using the candidate data it already fetched. Add `--wikidata` to refresh all linked items after discovery.

Each package will bundle the canonical JSON and expose a language-native API. The JavaScript package is intended to work in browser builds without Node.js file access.

The package directories reserve space for independent packaging and releases. The project website will live in a separate repository.

## Airflow discovery

From the repository root, run `docker compose -f src/scraper/airflow/compose.yaml up` and open `http://localhost:8080`. Use the credentials printed by Airflow, then unpause and trigger the `orchestralindex_wikidata` DAG. The local Compose service creates a two-slot Wikidata pool and stores Airflow state in a Docker volume. Prefix the command with `WIKIDATA_POOL_SLOTS=1` to serialize Wikidata batches if the endpoint is busy.

The DAG downloads MusicXML, builds the instrument hierarchy, and joins QIDs in batches of up to 20 unmapped instruments. It then fetches multilingual labels and aliases, reusing metadata already fetched during discovery. Abbreviation fetching is a planned separate step once a source is chosen. Wikidata work shares the same two-slot pool and keeps the scraper’s request spacing and retry handling. The publish task writes the catalog after the mapped tasks succeed and reports the number of new matches and remaining unmapped instruments. If a batch fails after its retries, clear the failed task in the same DAG run to retry it while retaining successful batch results. QIDs already saved by the command-line scraper are kept. Run one catalog writer at a time.

Run the Airflow integration test from the repository root with `docker compose -f src/scraper/airflow/compose.yaml run --rm --no-deps --entrypoint bash airflow -ec "python -B -m unittest discover -s /workspace/orchestralindex/src/scraper/airflow/tests"`. The test uses mocked HTTP responses and a temporary catalog.

## Corpus format

The manifest has a `families` array with an `id` and `file` for each top-level family. Each family document has a `subfamilies` array of links in the same form and an `instrument` array of its direct `Instrument` records. Resolve each `file` path relative to the document that contains it. For example, the manifest links to `families/wind.json`, which links to its sibling `wind.flutes.json`. Each instrument has a `subinstruments` array of more specific `Instrument` records, which is empty when there are none. A score part such as Flute 2 doubling piccolo refers to multiple entries and belongs to the score.

The first segment of the MusicXML sound ID selects the top-level family. Further category segments select subfamilies. For example, Woodwinds has the `musicXmlSoundPrefix` `wind`, and its Reed woodwinds subfamily has the prefix `wind.reed`. Clarinet has the sound ID `wind.reed.clarinet` and belongs directly to Reed woodwinds. A variant belongs to the instrument with the longest matching sound ID prefix. For example, `wind.reed.clarinet.piccolo.aflat` belongs to `wind.reed.clarinet.piccolo`, which belongs to Clarinet. Transposition and staff labels apply to the entry that declares them.

- Use the record's `id` as its catalog key. It is the exact MusicXML sound ID or the family's sound prefix. The JSON-LD context resolves it against `@base`. The base and the `terms:` namespace use the placeholder domain `orchestralindex.example`.
- `name`, `aliases`, `shortName`, and `abbreviations` are language maps keyed by lowercase language tags such as `en` and `cs`. Use `name` for the preferred display label, `aliases` for alternate names, `shortName` for the preferred staff label, and `abbreviations` for attested short forms used in matching. The seed staff labels are editorial defaults. Look up the requested name and fall back to the required English label when it is missing.
- Use `exactMatch` for an equivalent external concept and `broadMatch` when the external concept covers a wider category. `source` points to reference material for the record.
- `musicXmlSoundId` stores the standard MusicXML 4.0 string. When MusicXML lists variants of a known instrument without registering the base sound, the parent uses the shared prefix as its catalog `id` and omits `musicXmlSoundId`. For example, `wind.flutes.koncovka` is the parent of `wind.flutes.koncovka.alto`.
- `transposition` describes how to move from written to sounding pitch. `diatonic` counts letter-name steps, `chromatic` counts semitones, and `octaveChange` adds octaves separately and defaults to zero. An absent transposition means the corpus supplies no default. An explicit pair of zeroes represents a concert-pitch instrument.

The Draft 2020-12 JSON Schema covers the manifest and individual family files. For RDF processing, expand the family documents with the parsed `@context` object from `data/index.context.json` as the JSON-LD 1.1 processor's `expandContext` option. Subfamily IDs link the expanded family records across files.
