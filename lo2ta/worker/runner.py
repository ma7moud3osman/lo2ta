"""Worker loop: lease a task from the hub, fetch + parse, report back (spec §7.1)."""

import logging
import threading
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


class DirectHub:
    """Lease and report straight through the central database (Supabase): no reachable hub
    server needed. Same interface as HubClient."""

    def __init__(self, session_factory, token: str, clock=None):
        from datetime import UTC, datetime

        from lo2ta.hub.api.app import hash_token
        from lo2ta.hub.hooks import default_hooks

        self.factory = session_factory
        self.token_hash = hash_token(token)
        self.hooks = default_hooks()
        self.clock = clock or (lambda: datetime.now(UTC))

    def _worker(self, session):
        from sqlalchemy import select

        from lo2ta.core.models import Worker

        worker = session.scalar(select(Worker).where(Worker.token_hash == self.token_hash))
        if worker is None or not worker.active:
            raise PermissionError("unknown or inactive worker token")
        return worker

    def lease(self, adapters: list[str] | None) -> TaskOut | None:
        from lo2ta.hub.service import lease_for

        with self.factory() as session:
            out = lease_for(session, self._worker(session), self.clock(), adapters)
            session.commit()
            return out

    def report(self, task_id: int, result: ResultIn) -> None:
        from lo2ta.hub.service import NotLeasedError
        from lo2ta.hub.service import report as report_result

        with self.factory() as session:
            try:
                report_result(
                    session, self._worker(session), task_id, result, self.clock(), self.hooks
                )
            except NotLeasedError:
                log.warning("task %s: lease lost before reporting", task_id)
                session.rollback()
                return
            session.commit()


def usable_adapters(browser: bool) -> list[str]:
    return [a.name for a in all_adapters().values() if browser or not a.needs_browser]


def process(task: TaskOut, fetcher) -> ResultIn:
    adapter = get_adapter(task.adapter)
    try:
        group = (
            {"group": adapter.rate_group, "group_interval": adapter.rate_group_interval}
            if adapter.rate_group
            else {}
        )
        html = fetcher.get(
            task.url,
            browser=adapter.needs_browser,
            min_interval=task.min_request_interval_s,
            wait_for=adapter.wait_for_selector,
            **group,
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
    exit_when_idle: bool = False,
) -> int:
    """Work until the queue is empty for good (max_seconds) or forever. Returns tasks done.
    `exit_when_idle`: stop at the first empty queue (a phone woken in bursts lets itself sleep)."""
    started = clock()
    done = 0
    while max_seconds is None or clock() - started < max_seconds:
        try:
            if run_once(hub, fetcher, adapters):
                done += 1
                continue
        except (httpx.HTTPError, OSError) as e:
            log.warning("hub unreachable: %s", e)
        except Exception as e:  # database briefly unreachable (laptop wake, network change)
            if type(e).__module__.startswith(("sqlalchemy", "psycopg")):
                log.warning("database unreachable: %s", e)
            else:
                raise
        if exit_when_idle:
            break
        if max_seconds is not None and clock() - started + idle_sleep >= max_seconds:
            break
        sleep(idle_sleep)
    return done


def run_parallel(
    hub,
    fetcher,
    adapters: list[str],
    threads: int,
    idle_sleep: float = 60,
    max_seconds: float | None = None,
    exit_when_idle: bool = False,
) -> int:
    """`threads` loops over one hub and one fetcher (its per-host and per-platform spacing is
    shared). Only the first loop may take browser stores: one browser is not shared across
    threads. The others take plain-HTTP stores, so a long search-watch run finishes in time."""
    opts = {"idle_sleep": idle_sleep, "max_seconds": max_seconds, "exit_when_idle": exit_when_idle}
    if threads <= 1:
        return run_loop(hub, fetcher, adapters, **opts)
    http_only = [name for name in adapters if not get_adapter(name).needs_browser]
    counts = [0] * threads

    def loop(i: int, names: list[str]) -> None:
        counts[i] = run_loop(hub, fetcher, names, **opts)

    extra = [
        threading.Thread(target=loop, args=(i, http_only), daemon=True, name=f"worker-{i}")
        for i in range(1, threads)
    ]
    for t in extra:
        t.start()
    loop(0, adapters)
    for t in extra:
        t.join(timeout=idle_sleep + 120)
    return sum(counts)
