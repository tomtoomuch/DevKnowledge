import asyncio
from unittest.mock import AsyncMock

import pytest
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.repositories.knowledge_revisions import archive_revision, revision_record
from app.repositories.knowledge_repository import MongoKnowledgeRepository
from app.schemas.knowledge import KnowledgeCreate, KnowledgeUpdate
from tests.integration.test_knowledge_persistence import make_item


def test_provenance_bounds_and_no_client_owned_history():
    payload = {"knowledge_type": "COURSE_NOTE", "title": "Note", "content": "Content"}
    for sources in ([{"title": "", "reference": "x"}], [{"title": "x", "reference": ""}],
                    [{"title": "x", "reference": "y"}] * 17, None):
        with pytest.raises(ValueError):
            KnowledgeCreate.model_validate({**payload, "sources": sources})
    with pytest.raises(ValueError):
        KnowledgeUpdate.model_validate({"sources": None})
    with pytest.raises(ValueError):
        KnowledgeUpdate.model_validate({"revisions": []})
    assert KnowledgeUpdate.model_validate({"sources": []}).sources == []


def test_snapshot_is_canonical_and_duplicate_corruption_fails_closed():
    original = make_item(900)
    record = revision_record(original)
    assert revision_record(dict(reversed(list(original.items())))) == record
    assert revision_record({**original, "content": "different"})["sha256"] != record["sha256"]
    collection = AsyncMock()
    collection.insert_one.side_effect = DuplicateKeyError("duplicate")
    collection.find_one.return_value = record
    asyncio.run(archive_revision(collection, original))
    collection.find_one.return_value = {**record, "sha256": "bad"}
    with pytest.raises(PyMongoError, match="integrity"):
        asyncio.run(archive_revision(collection, original))


def test_archived_corrupt_or_malformed_snapshot_is_never_returned():
    original = make_item(902)
    repo = MongoKnowledgeRepository(AsyncMock())
    repo.revisions = AsyncMock()
    repo.get = AsyncMock(return_value={**original, "revision": 1})
    record = revision_record(original)
    for broken in ({**record, "sha256": "bad"}, {**record, "snapshot": {}}, {}):
        repo.revisions.find_one.return_value = broken
        with pytest.raises(PyMongoError, match="integrity"):
            asyncio.run(repo.get_revision(original["knowledge_id"], 0))
