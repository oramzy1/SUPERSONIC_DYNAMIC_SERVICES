from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import schemas as S
from app.config import get_settings
from app.db import get_db, utcnow
from app.deps import get_current_user, is_staff, require_admin
from app.enums import ContractStatus, JobStatus, NotificationEntity, Role
from app.models import Contract, ContractSignature, User
from app.ratelimit import client_ip, rate_limit
from app.services import notifications as N
from app.services import serializers as SR
from app.services.mail import Mail, send_safely
from app.services.pdf import contract_pdf
from app.services.workflow import conflict, contract_fingerprint, refresh_contract_expiry, transition_job

router = APIRouter(prefix="/contracts", tags=["Contracts"])

CONSENT_TEXT = ("I have reviewed the contract above and consent to sign it electronically, agreeing to the "
                "terms and conditions.")
TokenPath = Path(..., min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")


def _by_token(db: Session, token: str) -> Contract:
    c = db.scalar(select(Contract).where(Contract.signing_token == token))
    if c is None:
        raise HTTPException(status_code=404, detail="This contract link is invalid or has expired.")
    if refresh_contract_expiry(c):
        db.commit()
    return c


def _state_conflict(c: Contract) -> HTTPException:
    return conflict({
        ContractStatus.SIGNED.value: "This contract has already been fully signed.",
        ContractStatus.CUSTOMER_SIGNED.value: "This contract has already been signed by the customer.",
        ContractStatus.DECLINED.value: "This contract has been declined.",
        ContractStatus.EXPIRED.value: "This contract has expired. Please contact us for a new one.",
    }.get(c.status, "This action is not possible in the contract's current state."))


@router.get("/byid/{contract_id}", response_model=S.ContractResponse)
def get_contract(contract_id: int, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)) -> S.ContractResponse:
    c = db.get(Contract, contract_id)
    if c is None or not (is_staff(user) or c.customer_id == user.id):
        raise HTTPException(status_code=404, detail="Contract not found.")
    if refresh_contract_expiry(c):
        db.commit()
    return SR.contract_response(c, include_url=True)


@router.get("/{token}", response_model=S.ContractResponse, dependencies=[Depends(rate_limit("contract-view", 60, 60))])
def get_contract_by_token(token: str = TokenPath, db: Session = Depends(get_db)) -> S.ContractResponse:
    return SR.contract_response(_by_token(db, token), include_url=True)


@router.get("/{token}/pdf", response_class=Response, dependencies=[Depends(rate_limit("contract-view", 60, 60))],
            responses={200: {"content": {"application/pdf": {}}, "description": "Contract PDF"}})
def download_contract_pdf(token: str = TokenPath, db: Session = Depends(get_db)) -> Response:
    c = _by_token(db, token)
    return Response(content=contract_pdf(c), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{c.contract_number}.pdf"',
                             "Cache-Control": "private, no-store"})


@router.post("/{token}/sign", response_model=S.ContractResponse,
             dependencies=[Depends(rate_limit("contract-sign", 10, 60))])
def sign_contract(body: S.ContractSignRequest, request: Request, token: str = TokenPath,
                  db: Session = Depends(get_db)) -> S.ContractResponse:
    c = _by_token(db, token)
    if c.status != ContractStatus.SENT.value:
        raise _state_conflict(c)
    if not body.consent:
        raise HTTPException(status_code=422, detail="You must confirm consent to sign.")
    if contract_fingerprint(c) != c.document_sha256:  # snapshot tampering guard
        raise conflict("The contract document has changed. Please contact us.")
    c.signatures.append(ContractSignature(
        party="customer", signer_name=body.full_name.strip(), ip_address=client_ip(request),
        user_agent=(request.headers.get("user-agent") or "")[:255], consent_text=CONSENT_TEXT,
        document_sha256=c.document_sha256,
    ))
    c.status = ContractStatus.CUSTOMER_SIGNED.value
    N.notify_staff(db, roles=(Role.ADMIN,), type="alert", title=f"Contract {c.contract_number} signed by customer",
                   message="Ready for company countersignature.", entity_type=NotificationEntity.CONTRACT,
                   entity_id=c.id)
    db.commit()
    return SR.contract_response(c, include_url=True)


@router.post("/{token}/decline", response_model=S.ContractResponse,
             dependencies=[Depends(rate_limit("contract-sign", 10, 60))])
def decline_contract(body: S.ContractDeclineRequest, token: str = TokenPath,
                     db: Session = Depends(get_db)) -> S.ContractResponse:
    c = _by_token(db, token)
    if c.status != ContractStatus.SENT.value:
        raise _state_conflict(c)
    c.status = ContractStatus.DECLINED.value
    c.declined_at = utcnow()
    c.decline_reason = body.reason
    job = c.quote.job
    if job is not None and job.status not in (JobStatus.COMPLETED.value, JobStatus.CANCELLED.value):
        transition_job(db, job, JobStatus.CANCELLED, None, notes="Contract declined by customer")
    N.notify_staff(db, roles=(Role.ADMIN, Role.DISPATCHER), type="alert",
                   title=f"Contract {c.contract_number} declined", message=body.reason,
                   entity_type=NotificationEntity.CONTRACT, entity_id=c.id)
    db.commit()
    return SR.contract_response(c, include_url=True)


@router.post("/{contract_id}/company-sign", response_model=S.ContractResponse)
def sign_company(contract_id: int, request: Request, background: BackgroundTasks,
                 admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> S.ContractResponse:
    c = db.get(Contract, contract_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Contract not found.")
    refresh_contract_expiry(c)
    if c.status != ContractStatus.CUSTOMER_SIGNED.value:
        if c.status == ContractStatus.SENT.value:
            raise conflict("The customer has not signed this contract yet.")
        raise _state_conflict(c)
    c.signatures.append(ContractSignature(
        party="company", signer_name=admin.full_name, signer_user_id=admin.id, ip_address=client_ip(request),
        user_agent=(request.headers.get("user-agent") or "")[:255], document_sha256=c.document_sha256,
    ))
    c.status = ContractStatus.SIGNED.value
    job = c.quote.job
    if job is not None and job.status == JobStatus.PENDING.value:
        transition_job(db, job, JobStatus.CONFIRMED, admin, notes="Contract fully signed")
    N.notify(db, [c.customer_id], type="success", title=f"Contract {c.contract_number} fully signed",
             message="Your move is confirmed.", entity_type=NotificationEntity.QUOTE, entity_id=c.quote_id)
    db.commit()
    s = get_settings()
    background.add_task(send_safely, Mail(
        to=c.customer_email, subject=f"Contract {c.contract_number} is fully signed",
        body=f"Hello {c.customer_name},\n\nYour contract has been countersigned. You can download it here:\n"
             f"{SR.contract_url(c)}\n\n{s.COMPANY_NAME}",
    ))
    return SR.contract_response(c, include_url=True)
