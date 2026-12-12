"""Airflow orchestration for the Orchestral Index catalog."""

from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

from airflow.sdk import DAG, TriggerRule, task

from src.scraper.catalog_files import INDEX_PATH
from src.scraper.musicxml import download_sound_ids
from src.scraper.pipeline import (
    join_qid_batch,
    lookup_labels,
    merge_qids,
    plan_hierarchy,
    publish_catalog,
)

WIKIDATA_TASK = {
    "pool": "wikidata",
    "retries": 2,
    "retry_delay": timedelta(minutes=2),
    "retry_exponential_backoff": True,
}


with DAG(
    dag_id="orchestralindex_wikidata",
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    schedule=None,
    catchup=False,
    max_active_runs=1,
) as dag:
    @task(retries=2, retry_delay=timedelta(minutes=1))
    def download_musicxml() -> list[str]:
        return sorted(download_sound_ids())

    @task(multiple_outputs=True)
    def build_instrument_hierarchy(sound_ids: list[str]) -> dict:
        return plan_hierarchy(sound_ids, INDEX_PATH)

    @task
    def plan_qid_batches(hierarchy: dict) -> list[list[dict[str, str]]]:
        return hierarchy["discovery"]

    @task(**WIKIDATA_TASK)
    def join_qids(batch: list[dict[str, str]]) -> list[dict]:
        return join_qid_batch(batch)

    @task(trigger_rule=TriggerRule.NONE_FAILED)
    def plan_metadata(linked: list[dict], joined: Iterable[list[dict]]) -> list[list[dict]]:
        return merge_qids(linked, joined or ())

    @task(**WIKIDATA_TASK)
    def fetch_labels(batch: list[dict]) -> list[dict]:
        return lookup_labels(batch)

    @task(trigger_rule=TriggerRule.NONE_FAILED)
    def publish(
        sound_ids: list[str], labels: Iterable[list[dict]],
    ) -> dict[str, int]:
        metrics = publish_catalog(sound_ids, labels or (), INDEX_PATH)
        print(metrics)
        return metrics

    sounds = download_musicxml()
    hierarchy = build_instrument_hierarchy(sounds)
    joined = join_qids.expand(batch=plan_qid_batches(hierarchy))
    batches = plan_metadata(hierarchy["linked"], joined)
    labels = fetch_labels.expand(batch=batches)
    publish(sounds, labels)
