"""
Internal Machine-to-Machine (M2M) API Router for VRAJA AI Integration.
Enforces X-Internal-Service-Key authentication, tenant isolation, destination validation,
idempotency, and audit logging. Reuses existing Product C models, lifecycle, and generators.
"""

import json
import re
from datetime import datetime
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session
from sqlalchemy import or_, func
from sqlalchemy.exc import IntegrityError

from app.database import get_db
from app.models import QRCode, QRAssignment, QRStatus, AuditLog
from app.auth_m2m import require_internal_service_key
from app.services.qr_generator import get_qr_redirect_url
from app.services.qr_printer import generate_qr_png_bytes
from app.services.destination_validator import validate_tenant_destination_url
from app.routers.assignment import _resolve_qr
from app.schemas import (
    InternalAllocateRequest,
    InternalAllocateResponse,
    InternalDeactivateRequest,
    InternalDeactivateResponse,
    InternalReassignRequest,
    InternalTenantQRItem,
    InternalTenantQRListResponse,
)

TENANT_ID_REGEX = re.compile(r"^[a-zA-Z0-9_\-]+$")

router = APIRouter(
    prefix="/api/internal",
    tags=["Internal M2M"],
    dependencies=[Depends(require_internal_service_key)],
)


def _validate_tenant_id(tenant_id: str) -> str:
    """Validates tenant identifier format."""
    if not tenant_id or not isinstance(tenant_id, str):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Tenant ID must be a non-empty string.",
        )
    clean = tenant_id.strip()
    if not TENANT_ID_REGEX.match(clean) or len(clean) > 100:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid tenant identifier: '{clean}'. Must be alphanumeric with hyphens/underscores (max 100 chars).",
        )
    return clean


# ==============================================================================
# OPERATION 1: Programmatic QR Allocation
# ==============================================================================
@router.post("/tenants/{tenant_id}/allocate", response_model=InternalAllocateResponse)
async def allocate_qr_for_tenant(
    tenant_id: str,
    request: InternalAllocateRequest,
    db: Session = Depends(get_db),
):
    """
    Allocates an unassigned QR code from inventory to a VRAJA AI tenant and product.
    Supports idempotent retries and enforces destination validation.
    """
    clean_tenant_id = _validate_tenant_id(tenant_id)

    # 1. Validate destination URL and product binding
    val_res = validate_tenant_destination_url(
        destination_url=request.destination_url,
        expected_tenant_id=clean_tenant_id,
        expected_product_type=request.product_type,
    )
    product_type = val_res["product_type"]
    table_num = val_res["table_number"] or request.table_number

    # 2. Idempotency Check:
    # Check if an active assignment for this (tenant, product, table) already exists
    existing_assignment_query = db.query(QRAssignment).filter(
        QRAssignment.tenant_id == clean_tenant_id,
        QRAssignment.product_type == product_type,
        QRAssignment.is_active == True,
    )
    if table_num:
        existing_assignment_query = existing_assignment_query.filter(QRAssignment.table_number == table_num)
    else:
        existing_assignment_query = existing_assignment_query.filter(
            or_(QRAssignment.table_number == None, QRAssignment.table_number == "")
        )

    existing_assignment = existing_assignment_query.first()
    if existing_assignment:
        qr = db.query(QRCode).filter(QRCode.id == existing_assignment.qr_code_id).first()
        if qr and qr.current_destination == val_res["validated_url"] and qr.status == QRStatus.ACTIVE:
            # Exact match -> Idempotent replay
            return InternalAllocateResponse(
                qr_id=qr.qr_id,
                token=qr.token,
                redirect_url=get_qr_redirect_url(qr.token),
                destination_url=qr.current_destination,
                business_name=qr.current_business_name,
                tenant_id=clean_tenant_id,
                product_type=existing_assignment.product_type,
                table_number=existing_assignment.table_number,
                status=qr.status.value,
                assigned_at=existing_assignment.assigned_at,
                is_idempotent_replay=True,
            )
        elif qr and qr.status == QRStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"An active QR code ({qr.qr_id}) is already assigned to tenant '{clean_tenant_id}' for product '{product_type}'"
                       + (f" table '{table_num}'." if table_num else ". Use the reassign endpoint to change destinations."),
            )

    # 3. Select next available UNASSIGNED QR code from pre-generated inventory
    qr = db.query(QRCode).filter(
        QRCode.status == QRStatus.UNASSIGNED
    ).order_by(QRCode.id.asc()).first()

    if not qr:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No unassigned QR codes available in inventory. Please bulk-generate additional inventory.",
        )

    # 4. Atomic Allocation Transition
    qr.status = QRStatus.ACTIVE
    qr.current_destination = val_res["validated_url"]
    qr.current_business_name = request.business_name
    qr.current_tenant_id = clean_tenant_id

    assignment = QRAssignment(
        qr_code_id=qr.id,
        business_name=request.business_name,
        destination_url=val_res["validated_url"],
        notes=request.notes,
        tenant_id=clean_tenant_id,
        product_type=product_type,
        table_number=table_num,
        is_active=True,
        assigned_by=1,  # Default system administrator actor for M2M allocations
        assigned_at=datetime.utcnow(),
    )
    db.add(assignment)

    # 5. Audit Trail
    audit = AuditLog(
        user_id=None,
        action="internal_allocate",
        entity_type="qr_code",
        entity_id=qr.id,
        status="success",
        details=json.dumps({
            "actor": "internal_service",
            "qr_id": qr.qr_id,
            "tenant_id": clean_tenant_id,
            "product_type": product_type,
            "table_number": table_num,
            "destination_url": val_res["validated_url"],
            "business_name": request.business_name,
            "idempotency_key": request.idempotency_key,
        }),
    )
    db.add(audit)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Conflict: Concurrent allocation collision detected. Please retry request.",
        )

    db.refresh(qr)
    db.refresh(assignment)

    return InternalAllocateResponse(
        qr_id=qr.qr_id,
        token=qr.token,
        redirect_url=get_qr_redirect_url(qr.token),
        destination_url=qr.current_destination,
        business_name=qr.current_business_name,
        tenant_id=clean_tenant_id,
        product_type=assignment.product_type,
        table_number=assignment.table_number,
        status=qr.status.value,
        assigned_at=assignment.assigned_at,
        is_idempotent_replay=False,
    )


# ==============================================================================
# OPERATION 2: Query Tenant QR Assignments
# ==============================================================================
@router.get("/tenants/{tenant_id}/qrs", response_model=InternalTenantQRListResponse)
async def list_tenant_qrs(
    tenant_id: str,
    product_type: Optional[str] = Query(None, description="Filter by product: 'review_manager' or 'digital_card'"),
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by QRStatus: 'active', 'disabled'"),
    table_number: Optional[str] = Query(None, description="Filter by dining table number"),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """
    Retrieves all QR codes associated with a specific VRAJA AI tenant.
    Enforces strict tenant isolation.
    """
    clean_tenant_id = _validate_tenant_id(tenant_id)

    query = db.query(QRCode).filter(QRCode.current_tenant_id == clean_tenant_id)

    if status_filter:
        try:
            st = QRStatus(status_filter.lower())
            query = query.filter(QRCode.status == st)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid status filter '{status_filter}'. Expected: active, disabled, unassigned, retired.",
            )

    if product_type or table_number:
        query = query.join(
            QRAssignment,
            (QRAssignment.qr_code_id == QRCode.id) & (QRAssignment.is_active == True)
        )
        if product_type:
            query = query.filter(QRAssignment.product_type == product_type.lower())
        if table_number:
            query = query.filter(QRAssignment.table_number == table_number)

    total = query.count()
    total_pages = max(1, (total + per_page - 1) // per_page)
    qrs = query.order_by(QRCode.id.desc()).offset((page - 1) * per_page).limit(per_page).all()

    items = []
    for qr in qrs:
        # Fetch active assignment for metadata
        active_assign = db.query(QRAssignment).filter(
            QRAssignment.qr_code_id == qr.id,
            QRAssignment.is_active == True,
        ).first()

        items.append(
            InternalTenantQRItem(
                qr_id=qr.qr_id,
                token=qr.token,
                redirect_url=get_qr_redirect_url(qr.token),
                destination_url=qr.current_destination,
                business_name=qr.current_business_name,
                tenant_id=qr.current_tenant_id,
                product_type=active_assign.product_type if active_assign else None,
                table_number=active_assign.table_number if active_assign else None,
                status=qr.status.value,
                created_at=qr.created_at,
                updated_at=qr.updated_at,
            )
        )

    return InternalTenantQRListResponse(
        tenant_id=clean_tenant_id,
        items=items,
        total=total,
        page=page,
        per_page=per_page,
        total_pages=total_pages,
    )


# ==============================================================================
# OPERATION 3: QR Deactivation
# ==============================================================================
@router.post("/tenants/{tenant_id}/deactivate", response_model=InternalDeactivateResponse)
async def deactivate_tenant_qrs(
    tenant_id: str,
    request: InternalDeactivateRequest,
    db: Session = Depends(get_db),
):
    """
    Deactivates one or all active QR codes for a tenant.
    Preserves destination and history; prevents cross-tenant deactivation.
    """
    clean_tenant_id = _validate_tenant_id(tenant_id)

    if request.qr_id:
        # Single QR code deactivation
        qr = _resolve_qr(request.qr_id, db)
        if qr.current_tenant_id != clean_tenant_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"QR code '{request.qr_id}' is not assigned to tenant '{clean_tenant_id}'.",
            )
        if qr.status == QRStatus.RETIRED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot deactivate a retired QR code. Retirement is permanent.",
            )
        if qr.status == QRStatus.DISABLED:
            # Idempotent response
            return InternalDeactivateResponse(
                tenant_id=clean_tenant_id,
                deactivated_count=0,
                deactivated_qr_ids=[qr.qr_id],
                message=f"QR code {qr.qr_id} is already disabled.",
            )

        qr.status = QRStatus.DISABLED
        audit = AuditLog(
            user_id=None,
            action="internal_deactivate",
            entity_type="qr_code",
            entity_id=qr.id,
            status="success",
            details=json.dumps({
                "actor": "internal_service",
                "tenant_id": clean_tenant_id,
                "qr_id": qr.qr_id,
                "reason": request.reason,
            }),
        )
        db.add(audit)
        db.commit()

        return InternalDeactivateResponse(
            tenant_id=clean_tenant_id,
            deactivated_count=1,
            deactivated_qr_ids=[qr.qr_id],
            message=f"QR code {qr.qr_id} successfully disabled (destination preserved).",
        )

    # Bulk tenant deactivation
    query = db.query(QRCode).filter(
        QRCode.current_tenant_id == clean_tenant_id,
        QRCode.status == QRStatus.ACTIVE,
    )
    if request.product_type:
        query = query.join(
            QRAssignment,
            (QRAssignment.qr_code_id == QRCode.id) & (QRAssignment.is_active == True)
        ).filter(QRAssignment.product_type == request.product_type.lower())

    qrs_to_deactivate = query.all()
    deactivated_ids = []

    for qr in qrs_to_deactivate:
        qr.status = QRStatus.DISABLED
        deactivated_ids.append(qr.qr_id)
        audit = AuditLog(
            user_id=None,
            action="internal_deactivate",
            entity_type="qr_code",
            entity_id=qr.id,
            status="success",
            details=json.dumps({
                "actor": "internal_service",
                "tenant_id": clean_tenant_id,
                "qr_id": qr.qr_id,
                "reason": request.reason,
            }),
        )
        db.add(audit)

    db.commit()

    return InternalDeactivateResponse(
        tenant_id=clean_tenant_id,
        deactivated_count=len(deactivated_ids),
        deactivated_qr_ids=deactivated_ids,
        message=f"Successfully deactivated {len(deactivated_ids)} QR code(s) for tenant '{clean_tenant_id}'.",
    )


# ==============================================================================
# OPERATION 4: QR Reassignment
# ==============================================================================
@router.post("/tenants/{tenant_id}/reassign", response_model=InternalAllocateResponse)
async def reassign_tenant_qr(
    tenant_id: str,
    request: InternalReassignRequest,
    db: Session = Depends(get_db),
):
    """
    Reassigns an existing active or disabled QR code to a new destination.
    Maintains historical assignment audit trail; prevents cross-tenant reassignment.
    """
    clean_tenant_id = _validate_tenant_id(tenant_id)
    qr = _resolve_qr(request.qr_id, db)

    # Tenant ownership check
    if qr.current_tenant_id != clean_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Cross-tenant violation: QR code '{request.qr_id}' does not belong to tenant '{clean_tenant_id}'.",
        )

    if qr.status == QRStatus.RETIRED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot reassign a retired QR code. Retirement is permanent.",
        )
    if qr.status == QRStatus.UNASSIGNED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot reassign an unassigned QR code. Use the allocate endpoint.",
        )

    # Validate new destination URL
    val_res = validate_tenant_destination_url(
        destination_url=request.new_destination_url,
        expected_tenant_id=clean_tenant_id,
        expected_product_type=request.product_type,
    )
    product_type = val_res["product_type"]
    table_num = val_res["table_number"] or request.table_number

    # Idempotency check: if destination and table are already identical, return current assignment
    if qr.current_destination == val_res["validated_url"] and qr.status == QRStatus.ACTIVE:
        current_assign = db.query(QRAssignment).filter(
            QRAssignment.qr_code_id == qr.id,
            QRAssignment.is_active == True,
        ).first()
        if current_assign and current_assign.table_number == table_num:
            return InternalAllocateResponse(
                qr_id=qr.qr_id,
                token=qr.token,
                redirect_url=get_qr_redirect_url(qr.token),
                destination_url=qr.current_destination,
                business_name=qr.current_business_name,
                tenant_id=clean_tenant_id,
                product_type=current_assign.product_type,
                table_number=current_assign.table_number,
                status=qr.status.value,
                assigned_at=current_assign.assigned_at,
                is_idempotent_replay=True,
            )

    # Deactivate current assignment
    current_assign = db.query(QRAssignment).filter(
        QRAssignment.qr_code_id == qr.id,
        QRAssignment.is_active == True,
    ).first()

    old_dest = qr.current_destination
    if current_assign:
        current_assign.is_active = False
        current_assign.deactivated_at = datetime.utcnow()
        current_assign.deactivated_by = 1

    # Create new assignment record
    biz_name = request.business_name or qr.current_business_name or clean_tenant_id
    new_assign = QRAssignment(
        qr_code_id=qr.id,
        business_name=biz_name,
        destination_url=val_res["validated_url"],
        notes=request.notes,
        tenant_id=clean_tenant_id,
        product_type=product_type,
        table_number=table_num,
        assigned_by=1,
        assigned_at=datetime.utcnow(),
        is_active=True,
    )
    db.add(new_assign)

    # Update QRCode denormalized fields
    qr.status = QRStatus.ACTIVE
    qr.current_destination = val_res["validated_url"]
    qr.current_business_name = biz_name
    qr.current_tenant_id = clean_tenant_id

    # Audit Trail
    audit = AuditLog(
        user_id=None,
        action="internal_reassign",
        entity_type="qr_code",
        entity_id=qr.id,
        status="success",
        details=json.dumps({
            "actor": "internal_service",
            "tenant_id": clean_tenant_id,
            "qr_id": qr.qr_id,
            "old_destination": old_dest,
            "new_destination": val_res["validated_url"],
            "product_type": product_type,
            "table_number": table_num,
            "idempotency_key": request.idempotency_key,
        }),
    )
    db.add(audit)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Conflict: Concurrent reassignment detected. Please retry request.",
        )

    db.refresh(qr)
    db.refresh(new_assign)

    return InternalAllocateResponse(
        qr_id=qr.qr_id,
        token=qr.token,
        redirect_url=get_qr_redirect_url(qr.token),
        destination_url=qr.current_destination,
        business_name=qr.current_business_name,
        tenant_id=clean_tenant_id,
        product_type=new_assign.product_type,
        table_number=new_assign.table_number,
        status=qr.status.value,
        assigned_at=new_assign.assigned_at,
        is_idempotent_replay=False,
    )


# ==============================================================================
# OPERATION 5: Digital Card QR Asset Streaming
# ==============================================================================
@router.get("/tenants/{tenant_id}/card-qr-asset")
async def get_digital_card_qr_asset(
    tenant_id: str,
    size: int = Query(400, ge=100, le=1000, description="QR image size in pixels"),
    db: Session = Depends(get_db),
):
    """
    Generates and streams the high-resolution PNG QR asset for a tenant's Digital Card.
    Decodes directly to permanent redirect gateway url (/q/{token}).
    Requires an active Digital Card QR assignment.
    """
    clean_tenant_id = _validate_tenant_id(tenant_id)

    # Locate active digital_card QR code for tenant
    qr = db.query(QRCode).join(
        QRAssignment,
        (QRAssignment.qr_code_id == QRCode.id) & (QRAssignment.is_active == True)
    ).filter(
        QRCode.current_tenant_id == clean_tenant_id,
        QRCode.status == QRStatus.ACTIVE,
        QRAssignment.product_type == "digital_card",
    ).first()

    if not qr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No active Digital Card QR code found for tenant '{clean_tenant_id}'.",
        )

    redirect_url = get_qr_redirect_url(qr.token)
    png_bytes = generate_qr_png_bytes(
        data=redirect_url,
        size=size,
        border=2,
        label=qr.qr_id,
    )

    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "Cache-Control": "public, max-age=86400",
            "Content-Disposition": f'inline; filename="card_qr_{clean_tenant_id}.png"',
        },
    )


# ==============================================================================
# OPERATION 5b: General Tenant QR Asset Retrieval by QR ID
# ==============================================================================
@router.get("/tenants/{tenant_id}/qrs/{qr_id}/asset")
async def get_tenant_qr_asset(
    tenant_id: str,
    qr_id: str,
    size: int = Query(400, ge=100, le=1000, description="QR image size in pixels"),
    db: Session = Depends(get_db),
):
    """
    Streams the high-resolution PNG QR asset for a specific tenant QR code.
    Verifies tenant ownership and active status.
    """
    clean_tenant_id = _validate_tenant_id(tenant_id)
    qr = _resolve_qr(qr_id, db)

    if qr.current_tenant_id != clean_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"QR code '{qr_id}' is not assigned to tenant '{clean_tenant_id}'.",
        )

    if qr.status != QRStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Cannot export asset for QR code in '{qr.status.value}' status.",
        )

    redirect_url = get_qr_redirect_url(qr.token)
    png_bytes = generate_qr_png_bytes(
        data=redirect_url,
        size=size,
        border=2,
        label=qr.qr_id,
    )

    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "Cache-Control": "public, max-age=86400",
            "Content-Disposition": f'inline; filename="{qr.qr_id}_{clean_tenant_id}.png"',
        },
    )
