"""Immutable snapshots of committed versions, captured before conditional writes.

Archiving a pre-image before CAS needs no cross-collection transaction: a failed
CAS may leave a snapshot of the still-current version, never of an uncommitted
new version. The live record gates all reads, including deletion and access.
"""

import hashlib
import json

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.schemas.knowledge import KnowledgeRead


def revision_record(item: dict) -> dict:
    snapshot = KnowledgeRead.model_validate(item).model_dump(mode="json")
    canonical = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {
        "knowledge_id": snapshot["knowledge_id"],
        "revision": snapshot["revision"],
        "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        "snapshot": snapshot,
    }


async def archive_revision(collection, item: dict) -> None:
    record = revision_record(item)
    key = f'{record["knowledge_id"]}:{record["revision"]}'
    try:
        await collection.insert_one({"_id": key, **record})
    except DuplicateKeyError:
        previous = await collection.find_one({"_id": key})
        if previous is None or previous.get("sha256") != record["sha256"] or previous.get("snapshot") != record["snapshot"]:
            # Do not silently overwrite evidence, nor expose stored data in errors.
            raise PyMongoError("Knowledge revision integrity conflict") from None
