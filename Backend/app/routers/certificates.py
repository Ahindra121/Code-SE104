import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import get_current_user, require_roles
from app.models.entities import Certificate, User, UserRole
from app.routers.progress import course_completion_error, require_enrollment
from app.schemas.certificate import CertificateOut
from app.schemas.common import ok

router = APIRouter(prefix="/certificates", tags=["Certificates"])


def eligibility(db: Session, student_id: int, course_id: int) -> None:
    enrollment = require_enrollment(db, student_id, course_id)
    error = course_completion_error(db, student_id, enrollment.course)
    if error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error)


@router.post("/course/{course_id}")
def issue_certificate(course_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_roles(UserRole.student))):
    existing = db.scalar(select(Certificate).where(Certificate.student_id == current_user.id, Certificate.course_id == course_id))
    if existing:
        return ok(CertificateOut.model_validate(existing), "Certificate already issued")
    eligibility(db, current_user.id, course_id)
    cert = Certificate(certificate_code=f"LH-{uuid.uuid4().hex[:12].upper()}", student_id=current_user.id, course_id=course_id)
    db.add(cert)
    db.commit()
    db.refresh(cert)
    return ok(CertificateOut.model_validate(cert), "Certificate issued")


@router.get("/mine")
def my_certificates(db: Session = Depends(get_db), current_user: User = Depends(require_roles(UserRole.student))):
    certs = db.scalars(select(Certificate).where(Certificate.student_id == current_user.id).order_by(Certificate.issued_at.desc())).all()
    return ok([CertificateOut.model_validate(cert) for cert in certs])


@router.get("/{certificate_code}")
def verify_certificate(certificate_code: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    cert = db.scalar(select(Certificate).where(Certificate.certificate_code == certificate_code))
    if not cert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Certificate not found")
    return ok(CertificateOut.model_validate(cert))
