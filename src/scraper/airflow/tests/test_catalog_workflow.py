"""Exercise the Airflow task callables with one MusicXML sound."""

import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from src.scraper.airflow.dags import orchestralindex
from src.scraper.catalog_files import read_catalog_entries
from src.scraper.pipeline import lookup_labels, publish_catalog
from src.scraper.wikidata import API_URL

SOUND_ID = "wind.flutes.fujara"
QID = "Q11787"
SOUNDS_XML = b'<sounds><sound id="wind.flutes.fujara"/></sounds>'


def wikidata_response(payload: dict) -> BytesIO:
    response = BytesIO(json.dumps(payload).encode())
    response.headers = {}
    return response


class CatalogWorkflowTest(TestCase):
    def test_shared_qid_keeps_each_instruments_fallback_name(self) -> None:
        second = "wind.flutes.shepherds-pipe"
        with TemporaryDirectory() as output:
            index_path = Path(output) / "index.json"
            batch = [
                {"id": SOUND_ID, "qid": QID, "name": {"sk": "Fujara"}, "aliases": {}},
                {"id": second, "qid": QID},
            ]
            labels = lookup_labels(batch)
            publish_catalog([SOUND_ID, second], [labels], index_path)
            records = read_catalog_entries(index_path)
            self.assertEqual(records[SOUND_ID]["name"], {"en": "Fujara", "sk": "Fujara"})
            self.assertEqual(records[second]["name"], {"en": "Shepherds pipe", "sk": "Fujara"})

    def test_builds_hierarchy_and_preserves_registered_sound_id(self) -> None:
        sound_id = "wind.flutes.koncovka.alto"
        xml = f'<sounds><sound id="{sound_id}"/></sounds>'.encode()
        dag = orchestralindex.dag
        with TemporaryDirectory() as output:
            index_path = Path(output) / "index.json"
            with (
                patch.object(orchestralindex, "INDEX_PATH", index_path),
                patch("src.scraper.musicxml.urlopen", return_value=BytesIO(xml)),
            ):
                sounds = dag.get_task("download_musicxml").python_callable()
                self.assertEqual(sounds, [sound_id])
                hierarchy = dag.get_task("build_instrument_hierarchy").python_callable(sounds)
                self.assertEqual(
                    hierarchy["discovery"],
                    [[
                        {"id": "wind.flutes.koncovka", "name": "Koncovka"},
                        {"id": sound_id, "name": "Koncovka alto"},
                    ]],
                )
                dag.get_task("publish").python_callable(sounds, [])

            families = index_path.parent / "families"
            wind = json.loads((families / "wind.json").read_text(encoding="utf-8"))
            self.assertEqual(
                wind["subfamilies"], [{"id": "wind.flutes", "file": "wind.flutes.json"}]
            )
            flutes = json.loads((families / "wind.flutes.json").read_text(encoding="utf-8"))
            koncovka, = flutes["instrument"]
            self.assertEqual(koncovka["id"], "wind.flutes.koncovka")
            self.assertNotIn("musicXmlSoundId", koncovka)
            alto, = koncovka["subinstruments"]
            self.assertEqual(alto["id"], sound_id)
            self.assertEqual(alto["musicXmlSoundId"], sound_id)

    def run_tasks(self) -> dict[str, int]:
        def task(name: str):
            return orchestralindex.dag.get_task(name).python_callable

        sounds = task("download_musicxml")()
        hierarchy = task("build_instrument_hierarchy")(sounds)
        joined = [
            task("join_qids")(batch)
            for batch in task("plan_qid_batches")(hierarchy)
        ]
        batches = task("plan_metadata")(hierarchy["linked"], joined)
        labels = [task("fetch_labels")(batch) for batch in batches]
        return task("publish")(sounds, labels)

    def test_discovers_publishes_and_refreshes_one_instrument(self) -> None:
        search = {"query": {"search": [{"title": QID}]}}
        candidate = {
            "entities": {
                QID: {
                    "labels": {"en": {"value": "Fujara"}},
                    "aliases": {"en": [{"value": "Slovak pipe"}]},
                    "claims": {
                        "P1762": [{
                            "rank": "normal",
                            "mainsnak": {"datavalue": {"type": "string", "value": "421.211.12"}},
                        }],
                    },
                },
            },
        }
        refreshed = {
            "entities": {
                QID: {
                    "labels": {"en": {"value": "Fujara"}, "sk": {"value": "Fujara"}},
                },
            },
        }

        with TemporaryDirectory() as output:
            index_path = Path(output) / "index.json"
            with (
                patch.object(orchestralindex, "INDEX_PATH", index_path),
                patch("src.scraper.musicxml.urlopen", side_effect=lambda *args, **kwargs: BytesIO(SOUNDS_XML)),
                patch("src.scraper.wikidata.sleep"),
                patch(
                    "src.scraper.wikidata.urlopen",
                    side_effect=[wikidata_response(result) for result in (search, candidate, refreshed)],
                ) as wikidata,
            ):
                self.assertEqual(self.run_tasks(), {"newly_matched": 1, "unmapped": 0})
                self.assertEqual(wikidata.call_count, 2)
                first = read_catalog_entries(index_path)[SOUND_ID]
                self.assertEqual(first["qid"], QID)
                self.assertEqual(first["exactMatch"], [f"https://www.wikidata.org/entity/{QID}"])

                self.assertEqual(self.run_tasks(), {"newly_matched": 0, "unmapped": 0})
                self.assertEqual(wikidata.call_count, 3)

            manifest = json.loads(index_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["families"], [{"id": "wind", "file": "families/wind.json"}])
            flute_file = index_path.parent / "families" / "wind.flutes.json"
            instrument, = json.loads(flute_file.read_text(encoding="utf-8"))["instrument"]
            self.assertEqual(instrument["id"], SOUND_ID)
            self.assertEqual(instrument["musicXmlSoundId"], SOUND_ID)
            self.assertEqual(instrument["qid"], QID)
            self.assertEqual(instrument["name"]["sk"], "Fujara")
            self.assertEqual(instrument["aliases"], {"en": ["Slovak pipe"]})

        endpoints = [urlsplit(call.args[0].full_url) for call in wikidata.call_args_list]
        self.assertTrue(all(f"{url.scheme}://{url.netloc}{url.path}" == API_URL for url in endpoints))
        requests = [parse_qs(url.query) for url in endpoints]
        self.assertEqual([request["action"] for request in requests], [["query"], ["wbgetentities"], ["wbgetentities"]])
        self.assertEqual(requests[0]["srsearch"], ['inlabel:"Fujara@*"'])
        self.assertEqual(requests[2]["props"], ["labels|aliases"])
