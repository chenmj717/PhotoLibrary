"""Tag CRUD and shared helpers for Logical Photo tag assignment.

Names are unique case-insensitively at the application level (SQLite has no
case-insensitive unique constraint); links target Logical Photos so a RAW/JPG
pair is tagged once.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.tag import LogicalPhotoTag, Tag
from app.schemas.tag import (
    TagCreateRequest,
    TagCreateResponse,
    TagDeleteResponse,
    TagItem,
    TagListResponse,
    TagSummary,
    TagUpdateRequest,
)


router = APIRouter(prefix="/api/tags", tags=["tags"])
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Shared helpers (also used by app.api.logical_photos)
# ---------------------------------------------------------------------------


def find_tag_by_name(db: Session, name: str) -> Optional[Tag]:
    """Case-insensitive tag lookup, robust for non-ASCII names."""
    target = name.casefold()
    for tag in db.scalars(select(Tag).order_by(Tag.id)):
        if tag.name.casefold() == target:
            return tag
    return None


def tag_photo_count(db: Session, tag_id: int) -> int:
    return (
        db.scalar(
            select(
                func.count(func.distinct(LogicalPhotoTag.logical_photo_id))
            ).where(LogicalPhotoTag.tag_id == tag_id)
        )
        or 0
    )


def tag_photo_counts(db: Session) -> dict:
    rows = db.execute(
        select(
            LogicalPhotoTag.tag_id,
            func.count(func.distinct(LogicalPhotoTag.logical_photo_id)),
        ).group_by(LogicalPhotoTag.tag_id)
    ).all()
    return {tag_id: count for tag_id, count in rows}


def tag_summary(db: Session, tag: Tag, counts: Optional[dict] = None) -> TagSummary:
    count = (
        counts.get(tag.id, 0)
        if counts is not None
        else tag_photo_count(db, tag.id)
    )
    return TagSummary(id=tag.id, name=tag.name, photo_count=count)


def tag_item(db: Session, tag: Tag, counts: Optional[dict] = None) -> TagItem:
    count = (
        counts.get(tag.id, 0)
        if counts is not None
        else tag_photo_count(db, tag.id)
    )
    return TagItem(
        id=tag.id,
        name=tag.name,
        photo_count=count,
        created_at=tag.created_at,
    )


def tags_for_logical_photo(db: Session, logical_photo_id: int) -> list:
    """All tags of one Logical Photo, ordered by name."""
    rows = db.execute(
        select(
            Tag,
            func.count(func.distinct(LogicalPhotoTag.logical_photo_id)).label(
                "photo_count"
            ),
        )
        .join(LogicalPhotoTag, LogicalPhotoTag.tag_id == Tag.id)
        .where(LogicalPhotoTag.logical_photo_id == logical_photo_id)
        .group_by(Tag.id)
        .order_by(func.lower(Tag.name), Tag.id)
    ).all()
    return [
        TagItem(
            id=tag.id,
            name=tag.name,
            photo_count=photo_count,
            created_at=tag.created_at,
        )
        for tag, photo_count in rows
    ]


def get_or_create_tag(db: Session, name: str) -> tuple:
    """Reuse a case-insensitive tag name, otherwise create it (uncommitted)."""
    existing = find_tag_by_name(db, name)
    if existing is not None:
        return existing, False
    tag = Tag(name=name)
    db.add(tag)
    db.flush()
    return tag, True


# ---------------------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------------------


@router.get("", response_model=TagListResponse)
def list_tags(
    q: Optional[str] = Query(None, max_length=100),
    sort: str = Query("count", pattern=r"^(name|count)$"),
    limit: int = Query(100, ge=1, le=200),
    db: Session = Depends(get_db),
) -> TagListResponse:
    """Tags with their distinct Logical Photo counts."""
    counts = tag_photo_counts(db)
    tags = list(db.scalars(select(Tag).order_by(Tag.id)))
    needle = (q or "").strip().casefold()
    if needle:
        tags = [tag for tag in tags if needle in tag.name.casefold()]
    if sort == "name":
        tags.sort(key=lambda tag: (tag.name.casefold(), tag.id))
    else:
        tags.sort(
            key=lambda tag: (
                -counts.get(tag.id, 0),
                tag.name.casefold(),
                tag.id,
            )
        )
    return TagListResponse(
        items=[tag_item(db, tag, counts=counts) for tag in tags[:limit]],
        total=len(tags),
    )


@router.post("", response_model=TagCreateResponse)
def create_tag(
    payload: TagCreateRequest, db: Session = Depends(get_db)
) -> TagCreateResponse:
    """Create a tag or return the existing case-insensitive match."""
    existing = find_tag_by_name(db, payload.name)
    if existing is not None:
        return TagCreateResponse(
            tag=tag_summary(db, existing), created=False
        )
    tag = Tag(name=payload.name)
    db.add(tag)
    db.commit()
    db.refresh(tag)
    return TagCreateResponse(tag=tag_summary(db, tag), created=True)


@router.patch("/{tag_id}", response_model=TagSummary)
def rename_tag(
    tag_id: int,
    payload: TagUpdateRequest,
    db: Session = Depends(get_db),
) -> TagSummary:
    """Rename a tag; names stay unique case-insensitively."""
    tag = db.get(Tag, tag_id)
    if tag is None:
        raise HTTPException(status_code=404, detail="标签不存在")
    existing = find_tag_by_name(db, payload.name)
    if existing is not None and existing.id != tag.id:
        raise HTTPException(status_code=409, detail="标签名称已存在")
    tag.name = payload.name
    db.commit()
    db.refresh(tag)
    return tag_summary(db, tag)


@router.delete("/{tag_id}", response_model=TagDeleteResponse)
def delete_tag(
    tag_id: int, db: Session = Depends(get_db)
) -> TagDeleteResponse:
    """Delete a tag and every link that uses it."""
    tag = db.get(Tag, tag_id)
    if tag is None:
        raise HTTPException(status_code=404, detail="标签不存在")
    unlinked = (
        db.execute(
            delete(LogicalPhotoTag).where(LogicalPhotoTag.tag_id == tag_id)
        ).rowcount
        or 0
    )
    db.delete(tag)
    db.commit()
    return TagDeleteResponse(deleted=True, unlinked=unlinked)
