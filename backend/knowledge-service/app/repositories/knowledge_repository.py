"""MongoDB persistence with explicit UUID and UTC representations."""

from datetime import UTC, datetime
import re
from typing import Any
from uuid import UUID

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.errors import PyMongoError
from pymongo.asynchronous.database import AsyncDatabase

from app.repositories.tag_repository import MongoTagRepository
from app.repositories.technology_repository import MongoTechnologyRepository
from app.repositories.knowledge_revisions import archive_revision, revision_record


class MongoKnowledgeRepository:
    """Reuse the application's database; never create a client per request."""

    def __init__(self, database: AsyncDatabase) -> None:
        self.collection = database["knowledge_items"]
        self.revisions = database["knowledge_revisions"]
        self.tags = MongoTagRepository(database)
        self.technologies = MongoTechnologyRepository(database)

    async def ensure_indexes(self) -> None:
        await self.collection.create_index(
            [("deleted_at", ASCENDING), ("created_at", DESCENDING), ("_id", ASCENDING)],
            name="active_chronological",
        )
        await self.revisions.create_index(
            [("knowledge_id", ASCENDING), ("revision", DESCENDING)],
            name="knowledge_revision", unique=True,
        )

    @staticmethod
    def _encode(item: dict[str, Any]) -> dict[str, Any]:
        document = dict(item)
        document["_id"] = str(document.pop("knowledge_id"))
        if document.get("created_by_user_id") is not None:
            document["created_by_user_id"] = str(document["created_by_user_id"])
        for field in ("tag_ids", "technology_ids", "technology_version_ids"):
            if field in document:
                document[field] = [str(item) for item in document[field]]
        return document

    @staticmethod
    def _decode(document: dict[str, Any]) -> dict[str, Any]:
        item = dict(document)
        item["knowledge_id"] = UUID(item.pop("_id"))
        if item.get("created_by_user_id") is not None:
            item["created_by_user_id"] = UUID(item["created_by_user_id"])
        for field in ("tag_ids", "technology_ids", "technology_version_ids"):
            if field in item:
                item[field] = [UUID(str(identifier)) for identifier in item[field]]
        # BSON dates are UTC with millisecond precision. The configured client
        # uses tz_aware=True; normalize to UTC also for a supplied test adapter.
        for field in ("created_at", "updated_at", "validated_at", "deleted_at"):
            value = item.get(field)
            if isinstance(value, datetime):
                item[field] = (
                    value.replace(tzinfo=UTC) if value.tzinfo is None
                    else value.astimezone(UTC)
                )
        return item

    @staticmethod
    def _active_filter(knowledge_id: UUID) -> dict[str, Any]:
        return {"_id": str(knowledge_id), "deleted_at": None}

    @classmethod
    def _revision_filter(cls, knowledge_id: UUID, revision: int) -> dict[str, Any]:
        query = cls._active_filter(knowledge_id)
        if revision == 0:
            query["$or"] = [{"revision": 0}, {"revision": {"$exists": False}}]
        else:
            query["revision"] = revision
        return query

    async def create(self, item: dict[str, Any]) -> dict[str, Any]:
        await self.tags.ensure_exist(item.get("tag_ids", []))
        await self.technologies.ensure_links(
            item.get("technology_ids", []), item.get("technology_version_ids", []),
        )
        document = self._encode(item)
        await self.collection.insert_one(document)
        return self._decode(document)

    async def get(self, knowledge_id: UUID) -> dict[str, Any] | None:
        document = await self.collection.find_one(self._active_filter(knowledge_id))
        return self._decode(document) if document is not None else None

    async def list(
        self,
        *,
        skip: int,
        limit: int,
        knowledge_type: str | None = None,
        status: str | None = None,
        q: str | None = None,
        is_favorite: bool | None = None,
        tag_id: UUID | None = None,
        technology_id: UUID | None = None,
        technology_version_id: UUID | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        query: dict[str, Any] = {"deleted_at": None}
        if knowledge_type is not None:
            query["knowledge_type"] = knowledge_type
        if status is not None:
            query["status"] = status
        if is_favorite is not None:
            query["is_favorite"] = is_favorite
        if tag_id is not None:
            query["tag_ids"] = str(tag_id)
        if technology_id is not None:
            query["technology_ids"] = str(technology_id)
        if technology_version_id is not None:
            query["technology_version_ids"] = str(technology_version_id)
        if q is not None:
            # Literal matching only: user input never becomes a regex expression.
            # This intentionally scans candidate documents; see docs for scale limits.
            literal = re.escape(q)
            query["$or"] = [
                {field: {"$regex": literal, "$options": "i"}}
                for field in ("title", "description", "content")
            ]
        total = await self.collection.count_documents(query)
        cursor = (
            self.collection.find(query)
            .sort([("created_at", DESCENDING), ("_id", ASCENDING)])
            .skip(skip)
            .limit(limit)
        )
        documents = await cursor.to_list(length=limit)
        return [self._decode(document) for document in documents], total

    async def update(
        self, knowledge_id: UUID, changes: dict[str, Any], expected_revision: int = 0
    ) -> dict[str, Any] | None:
        current = await self.collection.find_one(self._revision_filter(knowledge_id, expected_revision))
        if current is None:
            return None
        if "tag_ids" in changes:
            await self.tags.ensure_exist(changes["tag_ids"])
            changes = {**changes, "tag_ids": [str(item) for item in changes["tag_ids"]]}
        link_fields = ("technology_ids", "technology_version_ids")
        if any(field in changes for field in link_fields):
            # The other list may already be stored: validate the *resulting*
            # union, never only the submitted PATCH fragment.
            ids = {
                field: changes.get(field, [UUID(str(v)) for v in current.get(field, [])])
                for field in link_fields
            }
            await self.technologies.ensure_links(
                ids["technology_ids"], ids["technology_version_ids"],
            )
            changes = {**changes, **{
                field: [str(identifier) for identifier in changes[field]]
                for field in link_fields if field in changes
            }}
        await archive_revision(self.revisions, self._decode(current))
        document = await self.collection.find_one_and_update(
            self._revision_filter(knowledge_id, expected_revision),
            {"$set": changes, "$inc": {"revision": 1}},
            return_document=ReturnDocument.AFTER,
        )
        return self._decode(document) if document is not None else None

    async def soft_delete(self, knowledge_id: UUID, deleted_at: datetime, expected_revision: int = 0) -> bool:
        current = await self.collection.find_one(self._revision_filter(knowledge_id, expected_revision))
        if current is None:
            return False
        await archive_revision(self.revisions, self._decode(current))
        document = await self.collection.find_one_and_update(
            self._revision_filter(knowledge_id, expected_revision),
            {"$set": {"deleted_at": deleted_at, "updated_at": deleted_at}, "$inc": {"revision": 1}},
            return_document=ReturnDocument.AFTER,
        )
        return document is not None

    async def get_revision(self, knowledge_id: UUID, revision: int) -> dict | None:
        current = await self.get(knowledge_id)
        if current is None:
            return None
        if revision == current.get("revision", 0):
            result = revision_record(current)
        elif revision < current.get("revision", 0):
            result = await self.revisions.find_one({"_id": f"{knowledge_id}:{revision}"}, {"_id": 0})
        else:
            return None
        if result is not None:
            try:
                expected = revision_record(result["snapshot"])
                valid = (expected["knowledge_id"] == str(knowledge_id) and expected["revision"] == revision
                         and expected["sha256"] == result["sha256"])
            except (KeyError, ValueError, TypeError):
                valid = False
            if not valid:
                raise PyMongoError("Knowledge revision integrity conflict") from None
        # A concurrent deletion must not reopen an archived document.
        return result if await self.get(knowledge_id) is not None else None

    async def list_revisions(self, knowledge_id: UUID, *, skip: int, limit: int) -> dict | None:
        current = await self.get(knowledge_id)
        if current is None:
            return None
        record = revision_record(current)
        query = {"knowledge_id": str(knowledge_id), "revision": {"$lt": record["revision"]}}
        total = 1 + await self.revisions.count_documents(query)
        projection = {"_id": 0, "revision": 1, "sha256": 1, "snapshot.title": 1, "snapshot.updated_at": 1}
        records = await (self.revisions.find(query, projection).sort("revision", DESCENDING)
                         .skip(max(0, skip - 1)).limit(limit if skip else max(1, limit - 1))
                         .to_list(length=limit))
        if skip == 0:
            records = [record, *records][:limit]
        items = [{"revision": row["revision"], "sha256": row["sha256"],
                  "title": row["snapshot"]["title"], "updated_at": row["snapshot"]["updated_at"]}
                 for row in records]
        if await self.get(knowledge_id) is None:
            return None
        return {"items": items, "total": total, "skip": skip, "limit": limit}
