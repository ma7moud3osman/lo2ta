"""Hub HTTP API used by workers (spec §7.1)."""

import hashlib
import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from lo2ta.core.models import PriceObservation, Site, Task, TaskStatus, Worker
from lo2ta.core.schemas import LeaseRequest, ResultIn, TaskOut
from lo2ta.hub.ingest import ingest_offers
from lo2ta.hub.leasing.service import finish_task, lease_task
from lo2ta.hub.settings_store import get_setting

IngestHook = Callable[[Session, Task, list[PriceObservation], datetime], None]


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def create_app(
    session_factory: sessionmaker[Session],
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ingest_hooks: list[IngestHook] | None = None,
) -> FastAPI:
    app = FastAPI(title="Lo2ta hub", version="0.1.0")
    hooks = ingest_hooks if ingest_hooks is not None else []
    app.state.ingest_hooks = hooks

    def get_session():
        with session_factory() as session:
            yield session

    SessionDep = Annotated[Session, Depends(get_session)]

    def current_worker(
        session: SessionDep, authorization: Annotated[str | None, Header()] = None
    ) -> Worker:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "missing bearer token")
        worker = session.scalar(
            select(Worker).where(Worker.token_hash == hash_token(authorization[7:].strip()))
        )
        if worker is None or not worker.active:
            raise HTTPException(401, "invalid token")
        worker.last_seen_at = clock()
        return worker

    WorkerDep = Annotated[Worker, Depends(current_worker)]

    @app.get("/health")
    def health() -> dict:
        return {"ok": True}

    @app.post("/tasks/lease", response_model=TaskOut | None)
    def lease(body: LeaseRequest, session: SessionDep, worker: WorkerDep, request: Request):
        now = clock()
        task = lease_task(session, worker, now, body.adapters)
        if task is None:
            session.commit()
            return Response(status_code=204)
        site = session.get(Site, task.site_id)
        out = TaskOut(
            id=task.id,
            kind=task.kind.value,
            site_domain=site.domain,
            adapter=site.adapter,
            url=task.url,
            payload=task.payload or {},
            delivery_zone=get_setting(session, "delivery_zone"),
            min_request_interval_s=site.min_request_interval_s,
            lease_expires_at=task.lease_expires_at,
        )
        session.commit()
        return out

    @app.post("/tasks/{task_id}/result", status_code=204)
    def result(task_id: int, body: ResultIn, session: SessionDep, worker: WorkerDep):
        now = clock()
        task = session.get(Task, task_id)
        if task is None:
            raise HTTPException(404, "unknown task")
        if task.status != TaskStatus.LEASED or task.lease_worker_id != worker.id:
            session.commit()
            raise HTTPException(409, "task is not leased to this worker")
        observations = []
        if body.outcome == "ok":
            observations = ingest_offers(session, task, body.offers, worker.id, now)
        finish_task(session, task, worker, body.outcome, body.error, now)
        for hook in app.state.ingest_hooks:
            hook(session, task, observations, now)
        session.commit()
        return Response(status_code=204)

    return app
