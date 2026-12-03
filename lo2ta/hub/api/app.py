"""Hub HTTP API used by workers (spec §7.1)."""

import hashlib
import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from lo2ta.core.models import Task, Worker
from lo2ta.core.schemas import LeaseRequest, ResultIn, TaskOut
from lo2ta.hub.service import IngestHook, NotLeasedError, lease_for, report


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
    def lease(body: LeaseRequest, session: SessionDep, worker: WorkerDep):
        out = lease_for(session, worker, clock(), body.adapters)
        session.commit()
        return Response(status_code=204) if out is None else out

    @app.post("/tasks/{task_id}/result", status_code=204)
    def result(task_id: int, body: ResultIn, session: SessionDep, worker: WorkerDep):
        try:
            report(session, worker, task_id, body, clock(), app.state.ingest_hooks)
        except NotLeasedError:
            session.commit()
            if session.get(Task, task_id) is None:
                raise HTTPException(404, "unknown task") from None
            raise HTTPException(409, "task is not leased to this worker") from None
        session.commit()
        return Response(status_code=204)

    return app
