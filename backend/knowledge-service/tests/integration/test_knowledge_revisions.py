import asyncio
from unittest.mock import AsyncMock

import pytest
from pymongo.errors import ConnectionFailure

from app.repositories.knowledge_repository import MongoKnowledgeRepository
from app.repositories.knowledge_revisions import revision_record
from tests.integration.test_knowledge_persistence import make_item

pytestmark = pytest.mark.integration


def test_revision_archive_concurrency_failure_and_deletion(isolated_database):
    async def scenario():
        async with isolated_database() as db:
            repo = MongoKnowledgeRepository(db)
            await repo.ensure_indexes()
            original = make_item(901)
            original["sources"] = [{"title": "Guide", "reference": "urn:fixture:guide", "locator": "p. 2"}]
            await repo.create(original)
            # A legacy item starts at its actual revision, with no fabricated past.
            assert (await repo.get_revision(original["knowledge_id"], 0))["snapshot"]["sources"] == original["sources"]
            writes = await asyncio.gather(*[
                repo.update(original["knowledge_id"], {"title": title}, 0)
                for title in ("writer one", "writer two")
            ])
            assert sum(item is not None for item in writes) == 1
            old = await repo.get_revision(original["knowledge_id"], 0)
            assert old == revision_record(original)
            assert await repo.revisions.count_documents({}) == 1
            assert [r["revision"] for r in (await repo.list_revisions(original["knowledge_id"], skip=0, limit=1))["items"]] == [1]
            assert [r["revision"] for r in (await repo.list_revisions(original["knowledge_id"], skip=1, limit=1))["items"]] == [0]
            assert (await repo.list_revisions(original["knowledge_id"], skip=2, limit=1))["items"] == []
            assert await repo.get_revision(original["knowledge_id"], 2) is None
            # Archive outage must prevent a content change.
            before = await repo.get(original["knowledge_id"])
            insert = repo.revisions.insert_one
            repo.revisions.insert_one = AsyncMock(side_effect=ConnectionFailure("test"))
            with pytest.raises(ConnectionFailure):
                await repo.update(original["knowledge_id"], {"content": "must not commit"}, 1)
            assert await repo.get(original["knowledge_id"]) == before
            repo.revisions.insert_one = insert
            assert await repo.soft_delete(original["knowledge_id"], original["updated_at"], 1)
            assert await repo.get_revision(original["knowledge_id"], 0) is None
            assert await repo.list_revisions(original["knowledge_id"], skip=0, limit=10) is None
    asyncio.run(scenario())
