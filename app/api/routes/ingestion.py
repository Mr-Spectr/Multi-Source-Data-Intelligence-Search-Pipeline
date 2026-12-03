"""Ingestion job submission, file upload, and job status monitoring endpoints."""

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session, get_ingestion_service
from app.database.repositories import IngestionJobRepository
from app.schemas.ingestion import (
    IngestionErrorResponse,
    IngestionJobListResponse,
    IngestionJobResponse,
    IngestionStartRequest,
    IngestionStartResponse,
)
from app.services.ingestion_service import ConflictError, IngestionService, NotFoundError

router = APIRouter(prefix="/ingestion", tags=["Ingestion"])


@router.post(
    "/start",
    response_model=IngestionStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_ingestion(
    payload: IngestionStartRequest,
    session: Session = Depends(get_db_session),
    service: IngestionService = Depends(get_ingestion_service),
) -> IngestionStartResponse:
    """Create an ingestion job and enqueue it asynchronously to RabbitMQ."""
    try:
        job = service.start_ingestion(
            session,
            source_id=payload.source_id,
            job_type=payload.job_type,
            source_url=payload.source_url,
            configuration=payload.configuration,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return IngestionStartResponse(
        job_id=job.id,
        source_id=job.source_id,
        status=job.status,
        job_type=job.job_type,
        message="Ingestion job accepted for asynchronous processing",
    )


@router.post(
    "/upload",
    response_model=IngestionStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_file_for_ingestion(
    file: UploadFile = File(...),
    source_id: uuid.UUID | None = Form(default=None),
    source_name: str | None = Form(default=None),
    session: Session = Depends(get_db_session),
    service: IngestionService = Depends(get_ingestion_service),
) -> IngestionStartResponse:
    """Upload a PDF, CSV, or JSON file and queue an ingestion job."""
    content = await file.read()
    try:
        job = service.upload_and_start_ingestion(
            session,
            filename=file.filename,
            content=content,
            source_id=source_id,
            source_name=source_name,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return IngestionStartResponse(
        job_id=job.id,
        source_id=job.source_id,
        status=job.status,
        job_type=job.job_type,
        message="Uploaded file accepted for asynchronous ingestion",
    )


@router.get("/jobs", response_model=IngestionJobListResponse)
def list_ingestion_jobs(
    source_id: uuid.UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_db_session),
) -> IngestionJobListResponse:
    """List ingestion jobs with status and execution statistics."""
    offset = (page - 1) * page_size
    repo = IngestionJobRepository(session)
    jobs, total = repo.list_jobs(
        source_id=source_id,
        status=status_filter,
        offset=offset,
        limit=page_size,
    )
    items = []
    for job in jobs:
        job_resp = IngestionJobResponse.model_validate(job)
        job_resp.errors = [
            IngestionErrorResponse.model_validate(err) for err in repo.list_errors(job.id)
        ]
        items.append(job_resp)
    return IngestionJobListResponse(total=total, page=page, page_size=page_size, items=items)


@router.get("/jobs/{job_id}", response_model=IngestionJobResponse)
def get_ingestion_job(
    job_id: uuid.UUID,
    session: Session = Depends(get_db_session),
) -> IngestionJobResponse:
    """Retrieve ingestion job status, metrics, and recorded errors."""
    repo = IngestionJobRepository(session)
    job = repo.get_by_id(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ingestion job not found")
    resp = IngestionJobResponse.model_validate(job)
    resp.errors = [IngestionErrorResponse.model_validate(err) for err in repo.list_errors(job.id)]
    return resp
