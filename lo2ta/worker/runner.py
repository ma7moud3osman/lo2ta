"""Worker loop: lease a task from the hub, fetch + parse, report back (spec §7.1)."""

import logging
import time

import httpx

from lo2ta.adapters.base import BlockedError, ParseError
from lo2ta.adapters.registry import all_adapters, get_adapter
from lo2ta.core.schemas import ResultIn, TaskOut

log = logging.getLogger("lo2ta.worker")


class HubClient:
    def __init__(self, base_url: str, token: str, client: httpx.Client | None = None):
        self.http = client or httpx.Client(base_url=base_url.rstrip("/"), timeout=60)
        self.http.headers["Authorization"] = f"Bearer {token}"

    def lease(self, adapters: list[str] | None) -> TaskOut | None:
        resp = self.http.post("/tasks/lease", json={"adapters": adapters})
        if resp.status_code == 204:
            return None
        resp.raise_for_status()
        return TaskOut.model_validate(resp.json())

    def report(self, task_id: int, result: ResultIn) -> None:
        resp = self.http.post(f"/tasks/{task_id}/result", json=result.model_dump(mode="json"))
        if resp.status_code == 409:
            log.warning("task %s: lease lost before reporting", task_id)
            return
        resp.raise_for_status()


def usable_adapters(browser: bool) -> list[str]:
    return [a.name for a in all_adapters().values() if browser or not a.needs_browser]


def process(task: TaskOut, fetcher) -> ResultIn:
    adapter = get_adapter(task.adapter)
    try:
        html = fetcher.get(
            task.url,
            browser=adapter.needs_browser,
            min_interval=task.min_request_interval_s,
            wait_for=adapter.wait_for_selector,
        )
        if task.kind == "fetch_listing":
            offers = adapter.parse_listing(html, task.url)
        else:
            offers = adapter.parse_product(html, task.url)
        return ResultIn(outcome="ok", offers=offers)
    except BlockedError as e:
        return ResultIn(outcome="blocked", error=str(e))
    except ParseError as e:
        return ResultIn(outcome="failed", error=f"parse: {e}")
    except Exception as e:  # network errors, timeouts, unexpected markup
        return ResultIn(outcome="failed", error=f"{type(e).__name__}: {e}")


def run_once(hub: HubClient, fetcher, adapters: list[str]) -> bool:
    task = hub.lease(adapters)
    if task is None:
        return False
    result = process(task, fetcher)
    log.info(
        "task %s %s %s -> %s (%d offers)",
        task.id,
        task.adapter,
        task.url,
        result.outcome,
        len(result.offers),
    )
    hub.report(task.id, result)
    return True


def run_loop(
    hub: HubClient,
    fetcher,
    adapters: list[str],
    idle_sleep: float = 60,
    max_seconds: float | None = None,
    sleep=time.sleep,
    clock=time.monotonic,
) -> int:
    """Work until the queue is empty for good (max_seconds) or forever. Returns tasks done."""
    started = clock()
    done = 0
    while max_seconds is None or clock() - started < max_seconds:
        try:
            if run_once(hub, fetcher, adapters):
                done += 1
                continue
        except httpx.HTTPError as e:
            log.warning("hub unreachable: %s", e)
        if max_seconds is not None and clock() - started + idle_sleep >= max_seconds:
            break
        sleep(idle_sleep)
    return done
