"""Location view, coverage and guarded automatic recognition.

GET endpoints are strictly read-only. PUT/confirm/batch are explicit user
actions: they may replace automatic suggestions, and later automatic analysis
can never overwrite the resulting manual/confirmed rows.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.logical_photo import LogicalPhoto
from app.models.place import LogicalPhotoLocation, Place
from app.schemas.location import (
    LocationAssignment,
    LocationAutoRunRequest,
    LocationAutoRunResponse,
    LocationBatchClearResponse,
    LocationBatchIdsRequest,
    LocationBatchRequest,
    LocationBatchResponse,
    LocationBatchUnconfirmResponse,
    LocationCoverageResponse,
    LocationPlace,
    LocationSetRequest,
    LogicalPhotoLocationResponse,
    RawGps,
)
from app.services.geocoding import GeocodingClient, load_geocoding_config
from app.services.location_assignments import (
    LOCATION_LAYER_AUTO,
    LOCATION_LAYER_USER,
    LocationIntegrityError,
    ManualLocationUnconfirmError,
    MissingLogicalPhotosError,
    apply_gps_geocoding,
    assign_manual_location_batch,
    clear_location,
    clear_location_batch,
    confirm_location,
    get_effective_location,
    location_coverage,
    set_manual_location,
    unconfirm_location,
    unconfirm_location_batch,
)
from app.services.time_context_locations import (
    analyze_time_context_suggestions,
    apply_time_context_suggestions,
)


router = APIRouter(prefix="/api/logical-photos", tags=["logical-photos"])
# Overview/recognition endpoints live under their own prefix; both routers are
# registered by app.main so the URL contract stays predictable.
locations_root_router = APIRouter(prefix="/api/locations", tags=["locations"])
logger = logging.getLogger(__name__)


def _place_payload(place: Place) -> LocationPlace:
    return LocationPlace(
        id=place.id,
        name=place.name,
        country=place.country,
        region=place.region,
        city=place.city,
        district=place.district,
        latitude=place.latitude,
        longitude=place.longitude,
    )


def _assignment_payload(
    assignment: LogicalPhotoLocation, place: Place, layer: str
) -> LocationAssignment:
    return LocationAssignment(
        place=_place_payload(place),
        source=assignment.source,
        confidence=assignment.confidence,
        confirmed=assignment.confirmed,
        manual_override=assignment.manual_override,
        layer=layer,
        updated_at=assignment.updated_at,
    )


def _build_location_response(
    db: Session, logical_photo_id: int
) -> LogicalPhotoLocationResponse:
    try:
        effective = get_effective_location(db, logical_photo_id)
    except LocationIntegrityError as error:
        logger.error(
            "Logical Photo %s has an invalid location assignment: %s",
            logical_photo_id,
            error,
        )
        raise HTTPException(status_code=500, detail="Location 数据完整性错误") from error
    if effective is None:
        raise HTTPException(status_code=404, detail="Logical Photo 不存在")

    raw = (
        RawGps(latitude=effective.raw.latitude, longitude=effective.raw.longitude)
        if effective.raw is not None
        else None
    )
    assignment = None
    if effective.assignment is not None and effective.place is not None:
        assignment = _assignment_payload(
            effective.assignment,
            effective.place,
            effective.layer or LOCATION_LAYER_AUTO,
        )
    auto = assignment if effective.layer == LOCATION_LAYER_AUTO else None
    user = assignment if effective.layer == LOCATION_LAYER_USER else None
    return LogicalPhotoLocationResponse(
        logical_photo_id=logical_photo_id,
        raw=raw,
        auto=auto,
        user=user,
        effective=assignment,
        cleared=effective.cleared,
    )


@router.get("/{logical_photo_id}/location", response_model=LogicalPhotoLocationResponse)
def get_logical_photo_location(
    logical_photo_id: int, db: Session = Depends(get_db)
) -> LogicalPhotoLocationResponse:
    if db.get(LogicalPhoto, logical_photo_id) is None:
        raise HTTPException(status_code=404, detail="Logical Photo 不存在")
    return _build_location_response(db, logical_photo_id)


@router.put("/{logical_photo_id}/location", response_model=LogicalPhotoLocationResponse)
def set_logical_photo_location(
    logical_photo_id: int,
    payload: LocationSetRequest,
    db: Session = Depends(get_db),
) -> LogicalPhotoLocationResponse:
    if db.get(LogicalPhoto, logical_photo_id) is None:
        raise HTTPException(status_code=404, detail="Logical Photo 不存在")
    place = db.get(Place, payload.place_id)
    if place is None:
        raise HTTPException(status_code=404, detail="Place 不存在")
    try:
        set_manual_location(db, logical_photo_id, place)
        db.commit()
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    return _build_location_response(db, logical_photo_id)


@router.post(
    "/{logical_photo_id}/location/confirm",
    response_model=LogicalPhotoLocationResponse,
)
def confirm_logical_photo_location(
    logical_photo_id: int, db: Session = Depends(get_db)
) -> LogicalPhotoLocationResponse:
    if db.get(LogicalPhoto, logical_photo_id) is None:
        raise HTTPException(status_code=404, detail="Logical Photo 不存在")
    try:
        assignment = confirm_location(db, logical_photo_id)
        if assignment is None:
            db.rollback()
            raise HTTPException(status_code=409, detail="没有可确认的地点建议")
        db.commit()
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    return _build_location_response(db, logical_photo_id)


@router.post("/location-batch", response_model=LocationBatchResponse)
def batch_set_logical_photo_locations(
    payload: LocationBatchRequest, db: Session = Depends(get_db)
) -> LocationBatchResponse:
    place = db.get(Place, payload.place_id)
    if place is None:
        raise HTTPException(status_code=404, detail="Place 不存在")
    try:
        result = assign_manual_location_batch(
            db, list(payload.logical_photo_ids), place
        )
        db.commit()
    except MissingLogicalPhotosError as error:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    return LocationBatchResponse(
        place=_place_payload(place),
        updated=result.updated,
        unchanged=result.unchanged,
    )

@router.post("/location-batch-clear", response_model=LocationBatchClearResponse)
def batch_clear_logical_photo_locations(
    payload: LocationBatchIdsRequest, db: Session = Depends(get_db)
) -> LocationBatchClearResponse:
    """Clear many locations at once; every id is validated before any write."""
    try:
        result = clear_location_batch(db, list(payload.logical_photo_ids))
        db.commit()
    except MissingLogicalPhotosError as error:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    return LocationBatchClearResponse(
        cleared=result.cleared, unchanged=result.unchanged
    )


@router.post(
    "/location-batch-unconfirm", response_model=LocationBatchUnconfirmResponse
)
def batch_unconfirm_logical_photo_locations(
    payload: LocationBatchIdsRequest, db: Session = Depends(get_db)
) -> LocationBatchUnconfirmResponse:
    """Unconfirm automatic suggestions; manual rows are skipped, not errors."""
    try:
        result = unconfirm_location_batch(db, list(payload.logical_photo_ids))
        db.commit()
    except MissingLogicalPhotosError as error:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    return LocationBatchUnconfirmResponse(
        unconfirmed=result.unconfirmed,
        unchanged=result.unchanged,
        skipped_manual=result.skipped_manual,
        skipped_no_assignment=result.skipped_no_assignment,
    )


@router.delete(
    "/{logical_photo_id}/location",
    response_model=LogicalPhotoLocationResponse,
)
def clear_logical_photo_location(
    logical_photo_id: int, db: Session = Depends(get_db)
) -> LogicalPhotoLocationResponse:
    if db.get(LogicalPhoto, logical_photo_id) is None:
        raise HTTPException(status_code=404, detail="Logical Photo 不存在")
    try:
        clear_location(db, logical_photo_id)
        db.commit()
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    return _build_location_response(db, logical_photo_id)


@router.delete(
    "/{logical_photo_id}/location/confirm",
    response_model=LogicalPhotoLocationResponse,
)
def unconfirm_logical_photo_location(
    logical_photo_id: int, db: Session = Depends(get_db)
) -> LogicalPhotoLocationResponse:
    if db.get(LogicalPhoto, logical_photo_id) is None:
        raise HTTPException(status_code=404, detail="Logical Photo 不存在")
    try:
        assignment = unconfirm_location(db, logical_photo_id)
        if assignment is None:
            db.rollback()
            raise HTTPException(status_code=409, detail="没有可取消确认的地点建议")
        db.commit()
    except ManualLocationUnconfirmError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    return _build_location_response(db, logical_photo_id)

@locations_root_router.get("/coverage", response_model=LocationCoverageResponse)
def get_location_coverage(
    db: Session = Depends(get_db),
) -> LocationCoverageResponse:
    """Read-only location coverage counters for the overview page."""
    coverage = location_coverage(db)
    return LocationCoverageResponse(
        logical_photos=coverage.logical_photos,
        photos=coverage.photos,
        photos_with_gps=coverage.photos_with_gps,
        logical_photos_with_gps=coverage.logical_photos_with_gps,
        located_logical_photos=coverage.located_logical_photos,
        without_location=coverage.without_location,
        cleared_logical_photos=coverage.cleared_logical_photos,
        suggested_unconfirmed=coverage.suggested_unconfirmed,
        manual_locations=coverage.manual_locations,
        auto_locations=coverage.auto_locations,
    )


@locations_root_router.post("/auto-run", response_model=LocationAutoRunResponse)
def run_location_auto_recognition(
    payload: Optional[LocationAutoRunRequest] = None,
    db: Session = Depends(get_db),
) -> LocationAutoRunResponse:
    """Guarded one-shot recognition: optional geocoding + offline time context.

    Reverse geocoding only runs when it is explicitly enabled by configuration;
    the disabled path never constructs a client and never touches the network.
    Time-context suggestions are fully offline and only write unconfirmed rows
    through the existing guarded service.
    """
    limit = payload.limit if payload is not None else LocationAutoRunRequest().limit

    geocoding_enabled = False
    geocoded = 0
    geocoding_skipped = 0
    geocoding_errors = 0
    geocoding_note = "逆地理编码未启用（默认离线），已跳过"
    try:
        config = load_geocoding_config()
    except ValueError as error:
        logger.warning("逆地理编码配置无效，已跳过: %s", error)
        config = None
        geocoding_note = "逆地理编码配置无效，已跳过"
    if config is not None and config.enabled:
        geocoding_enabled = True
        try:
            client = GeocodingClient(config)
            geocoding_result = apply_gps_geocoding(
                db, client.reverse, limit=limit
            )
        except Exception as error:  # noqa: BLE001 - report a safe summary
            db.rollback()
            logger.exception("逆地理编码批量处理失败: %s", error)
            geocoding_note = "逆地理编码处理失败，已跳过"
        else:
            geocoded = geocoding_result.geocoded
            geocoding_errors = len(geocoding_result.errors)
            candidates = max(
                0,
                geocoding_result.with_gps
                - geocoding_result.protected_skipped
                - geocoding_result.already_auto_skipped,
            )
            geocoding_skipped = max(
                0, candidates - geocoded - geocoding_errors
            )
            geocoding_note = f"逆地理编码已处理 {geocoded} 张 GPS 照片"

    applied_suggestions = 0
    time_context_note = ""
    try:
        analysis = analyze_time_context_suggestions(db)
        applied = apply_time_context_suggestions(db, analysis, limit=limit)
        applied_suggestions = applied.created + applied.updated
    except Exception as error:  # noqa: BLE001 - keep the summary endpoint safe
        db.rollback()
        logger.exception("时间邻近地点建议处理失败: %s", error)
        time_context_note = "时间邻近建议处理失败"

    remaining = location_coverage(db).without_location
    if time_context_note:
        notes = (
            f"{geocoding_note}；{time_context_note}；"
            f"剩余 {remaining} 张照片待定位。"
        )
    else:
        notes = (
            f"{geocoding_note}；时间邻近建议 {applied_suggestions} 条；"
            f"剩余 {remaining} 张照片待定位。"
        )
    if geocoding_errors:
        notes += f" {geocoding_errors} 张 GPS 照片处理失败。"
    return LocationAutoRunResponse(
        geocoding_enabled=geocoding_enabled,
        geocoded=geocoded,
        geocoding_skipped=geocoding_skipped,
        suggested=applied_suggestions,
        remaining_without_location=remaining,
        notes=notes,
    )
