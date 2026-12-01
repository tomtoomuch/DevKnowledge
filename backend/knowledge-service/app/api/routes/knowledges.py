"""HTTP transport and injectable dependencies for the knowledge CRUD."""

from typing import Annotated
import re
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from pymongo.errors import ConnectionFailure

from app.repositories.knowledge_repository import MongoKnowledgeRepository
from app.schemas.knowledge import (
    KnowledgeCreate, KnowledgePage, KnowledgeRead, KnowledgeType, KnowledgeUpdate, Status,
    KnowledgeRevision, RevisionPage,
)
from app.services.knowledge_service import KnowledgeService, RequesterIdentity
from app.auth.local import requester_identity as get_requester_identity, require


router = APIRouter(prefix="/api/v1/knowledges", tags=["Knowledges"])


def get_knowledge_service(request: Request) -> KnowledgeService:
    database = getattr(request.app.state, "mongodb_database", None)
    if database is None:
        raise ConnectionFailure("MongoDB is not initialized")
    return KnowledgeService(MongoKnowledgeRepository(database))


Service = Annotated[KnowledgeService, Depends(get_knowledge_service)]
Requester = Annotated[RequesterIdentity, Depends(get_requester_identity)]


def expected_revision(if_match: Annotated[list[str] | None, Header()] = None) -> int:
    if if_match is None:
        raise HTTPException(428, "If-Match is required; read the resource first")
    if len(if_match) != 1 or not re.fullmatch(r'"(0|[1-9][0-9]{0,18})"', if_match[0]):
        raise HTTPException(400, 'If-Match must contain one quoted revision number')
    revision = int(if_match[0][1:-1])
    if revision >= 2**63 - 1:
        raise HTTPException(400, "Revision is out of range")
    return revision


Revision = Annotated[int, Depends(expected_revision)]
WRITE_ERRORS = {404: {"description": "Knowledge not found"},
                400: {"description": "Invalid If-Match"},
                412: {"description": "Revision changed"},
                428: {"description": "If-Match required"},
                503: {"description": "MongoDB unavailable"}}


def with_etag(item: KnowledgeRead, response: Response) -> KnowledgeRead:
    response.headers["ETag"] = f'"{item.revision}"'
    response.headers["Cache-Control"] = "no-store"
    return item


@router.post("", response_model=KnowledgeRead, status_code=status.HTTP_201_CREATED,
             responses={503: {"description": "MongoDB unavailable"}})
async def create_knowledge(payload: KnowledgeCreate, response: Response, service: Service,
                           requester: Requester) -> KnowledgeRead:
    require(requester, "knowledge.create")
    return with_etag(await service.create(payload, requester), response)


@router.get("", response_model=KnowledgePage,
            responses={503: {"description": "MongoDB unavailable"}})
async def list_knowledges(
    service: Service,
    requester: Requester,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    knowledge_type: KnowledgeType | None = None,
    status: Annotated[Status | None, Query()] = None,
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    is_favorite: Annotated[bool | None, Query()] = None,
    tag_id: UUID | None = None,
    technology_id: UUID | None = None,
    technology_version_id: UUID | None = None,
) -> KnowledgePage:
    require(requester, "knowledge.read")
    if q is not None:
        q = q.strip()
        if not q:
            raise HTTPException(422, "q must contain non-whitespace characters")
    filters = dict(
        skip=skip, limit=limit, knowledge_type=knowledge_type, status=status,
        q=q, is_favorite=is_favorite,
    )
    if tag_id is not None:
        filters["tag_id"] = tag_id
    if technology_id is not None:
        filters["technology_id"] = technology_id
    if technology_version_id is not None:
        filters["technology_version_id"] = technology_version_id
    return await service.list(**filters)


@router.get("/{knowledge_id}", response_model=KnowledgeRead,
            responses={404: {"description": "Knowledge not found"},
                       503: {"description": "MongoDB unavailable"}})
async def get_knowledge(knowledge_id: UUID, response: Response, service: Service,
                        requester: Requester) -> KnowledgeRead:
    require(requester, "knowledge.read")
    return with_etag(await service.get(knowledge_id), response)


@router.get("/{knowledge_id}/revisions", response_model=RevisionPage)
async def list_revisions(knowledge_id: UUID, response: Response, service: Service, requester: Requester,
                         skip: Annotated[int, Query(ge=0)] = 0,
                         limit: Annotated[int, Query(ge=1, le=100)] = 20) -> dict:
    require(requester, "knowledge.read")
    response.headers["Cache-Control"] = "no-store"
    result = await service.repository.list_revisions(knowledge_id, skip=skip, limit=limit)
    if result is None:
        raise HTTPException(404, "Knowledge not found")
    return result


@router.get("/{knowledge_id}/revisions/{version}", response_model=KnowledgeRevision)
async def get_revision(knowledge_id: UUID, version: int, response: Response,
                       service: Service, requester: Requester) -> dict:
    require(requester, "knowledge.read")
    if version < 0 or version >= 2**63 - 1:
        raise HTTPException(422, "Invalid revision")
    result = await service.repository.get_revision(knowledge_id, version)
    if result is None:
        raise HTTPException(404, "Knowledge revision not found")
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = f'"{result["sha256"]}"'
    return result


@router.patch("/{knowledge_id}", response_model=KnowledgeRead,
              responses=WRITE_ERRORS)
async def update_knowledge(knowledge_id: UUID, payload: KnowledgeUpdate,
                           response: Response, service: Service, revision: Revision,
                           requester: Requester) -> KnowledgeRead:
    require(requester, "knowledge.update")
    return with_etag(await service.update(knowledge_id, payload, revision), response)


@router.delete("/{knowledge_id}", status_code=status.HTTP_204_NO_CONTENT,
               responses=WRITE_ERRORS)
async def delete_knowledge(knowledge_id: UUID, service: Service, revision: Revision,
                           requester: Requester) -> Response:
    require(requester, "knowledge.delete")
    await service.delete(knowledge_id, revision)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
