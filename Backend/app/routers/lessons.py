from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.dependencies.auth import get_current_user, require_roles
from app.models.entities import Course, CourseStatus, Enrollment, EnrollmentStatus, LearningProgress, Lesson, User, UserRole
from app.schemas.common import ok
from app.schemas.lesson import LessonCreate, LessonOut, LessonReorder, LessonUpdate
from app.schemas.progress import LessonProgressUpdate, ProgressOut
from app.routers.progress import apply_progress_update, require_enrollment, sync_lesson_completion
from app.services.course_service import assert_course_owner
from app.services.settings_service import get_extensions_setting, get_int_setting
from app.services.storage_service import create_signed_url, delete_storage_file, storage_object_path, upload_file_to_storage

router = APIRouter(prefix="/lessons", tags=["Lessons"])
CONTENT_RESTORE_DAYS = 30


def _now() -> datetime:
    return datetime.now(UTC)


def _can_restore(deleted_at: datetime | None) -> bool:
    if deleted_at is None:
        return True
    if deleted_at.tzinfo is None:
        deleted_at = deleted_at.replace(tzinfo=UTC)
    return deleted_at >= _now() - timedelta(days=CONTENT_RESTORE_DAYS)


def can_access_lesson(db: Session, user: User, lesson: Lesson) -> bool:
    if user.role == UserRole.admin:
        return True
    if user.role == UserRole.instructor and lesson.course.instructor_id == user.id:
        return True
    return user.role == UserRole.student and lesson.is_visible and is_enrolled_in_course(db, user, lesson.course_id)


def is_enrolled_in_course(db: Session, user: User, course_id: int) -> bool:
    return bool(
        db.scalar(
            select(Enrollment).where(
                Enrollment.student_id == user.id,
                Enrollment.course_id == course_id,
                Enrollment.status.in_([EnrollmentStatus.active, EnrollmentStatus.completed]),
            )
        )
    )


def _asset_folder(lesson: Lesson, kind: Literal["video", "document"]) -> str:
    return f"courses/course_{lesson.course_id}/lessons/lesson_{lesson.id}/{kind}s"


def _validate_asset_link(url: str | None) -> None:
    if url is None:
        return
    try:
        parsed = urlsplit(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid lesson file link") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or storage_object_path(url, settings.supabase_lesson_files_bucket):
        raise HTTPException(status_code=400, detail="Provide an external HTTP link or upload the lesson file")


def _lesson_asset_url(lesson: Lesson, kind: Literal["video", "document"]) -> str | None:
    value = lesson.video_url if kind == "video" else lesson.document_url
    if not value:
        return None
    bucket = settings.supabase_lesson_files_bucket
    path = storage_object_path(value, bucket)
    if path:
        if path.rpartition("/")[0] != _asset_folder(lesson, kind):
            return None
        return create_signed_url(path, bucket, expires_in=14400 if kind == "video" else 3600)
    if value.startswith(("http://", "https://", "/uploads/")):
        return value
    return None


def _accessible_lesson(db: Session, lesson_id: int, user: User) -> Lesson:
    lesson = db.get(Lesson, lesson_id)
    if not lesson or lesson.is_deleted or not lesson.course:
        raise HTTPException(status_code=404, detail="Lesson not found")
    if not can_access_lesson(db, user, lesson):
        raise HTTPException(status_code=403, detail="Lesson access denied")
    return lesson


async def _save_upload(
    file: UploadFile,
    folder: str,
    allowed_extensions: set[str],
    max_size: int,
    invalid_message: str,
    size_message: str,
) -> tuple[str, str, str]:
    return await upload_file_to_storage(
        file=file,
        folder=folder,
        allowed_extensions=allowed_extensions,
        max_size=max_size,
        invalid_message=invalid_message,
        size_message=size_message,
        bucket=settings.supabase_lesson_files_bucket,
    )


def _get_lesson_for_student_progress(db: Session, lesson_id: int, current_user: User) -> Lesson:
    lesson = db.get(Lesson, lesson_id)
    if not lesson or lesson.is_deleted or not lesson.is_visible:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")
    require_enrollment(db, current_user.id, lesson.course_id)
    return lesson


def _get_or_create_progress(db: Session, lesson: Lesson, current_user: User) -> LearningProgress:
    progress = db.scalar(
        select(LearningProgress).where(
            LearningProgress.student_id == current_user.id,
            LearningProgress.lesson_id == lesson.id,
        )
    )
    if progress:
        return progress
    progress = LearningProgress(
        student_id=current_user.id,
        course_id=lesson.course_id,
        lesson_id=lesson.id,
        watched_seconds=0,
        max_watched_seconds=0,
        duration_seconds=lesson.duration_seconds or 0,
        progress_percent=0,
        is_completed=False,
    )
    db.add(progress)
    return progress


@router.get("/course/{course_id}")
def list_lessons(
    course_id: int,
    include_deleted: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    course = db.get(Course, course_id)
    if not course:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    if course.is_deleted:
        can_view_deleted = (
            current_user.role == UserRole.admin
            or (current_user.role == UserRole.instructor and course.instructor_id == current_user.id)
            or (current_user.role == UserRole.student and is_enrolled_in_course(db, current_user, course_id))
        )
        if not can_view_deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    if current_user.role == UserRole.instructor and course.instructor_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Bạn chỉ có thể quản lý khóa học của mình")
    filters = [Lesson.course_id == course_id]
    if not (include_deleted and current_user.role == UserRole.instructor):
        filters.append(Lesson.is_deleted.is_(False))
    lessons = db.scalars(select(Lesson).where(*filters).order_by(Lesson.order_index)).all()
    if current_user.role == UserRole.student:
        enrolled = is_enrolled_in_course(db, current_user, course_id)
        if not enrolled and course.status != CourseStatus.approved:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Enrollment required")
        lessons = [lesson for lesson in lessons if lesson.is_visible]
        if not enrolled:
            return ok([
                LessonOut.model_validate(lesson).model_copy(update={
                    "content": None, "video_url": None, "document_url": None, "document_name": None, "document_type": None,
                })
                for lesson in lessons
            ])
    return ok([LessonOut.model_validate(lesson) for lesson in lessons])


@router.post("")
def create_lesson(payload: LessonCreate, db: Session = Depends(get_db), current_user: User = Depends(require_roles(UserRole.instructor))):
    course = db.get(Course, payload.course_id)
    if not course or course.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    assert_course_owner(course, current_user)
    _validate_asset_link(payload.video_url)
    _validate_asset_link(payload.document_url)
    lesson = Lesson(**payload.model_dump())
    db.add(lesson)
    db.commit()
    db.refresh(lesson)
    return ok(LessonOut.model_validate(lesson), "Lesson created")


@router.patch("/course/{course_id}/reorder")
def reorder_lessons(
    course_id: int,
    payload: LessonReorder,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.instructor)),
):
    course = db.get(Course, course_id)
    if not course or course.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    assert_course_owner(course, current_user)

    lesson_ids = [item.id for item in payload.items]
    if len(set(lesson_ids)) != len(lesson_ids):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Duplicate lessons in reorder payload")

    lessons = db.scalars(select(Lesson).where(Lesson.course_id == course_id, Lesson.id.in_(lesson_ids))).all()
    if len(lessons) != len(lesson_ids):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="All lessons must belong to this course")

    lessons_by_id = {lesson.id: lesson for lesson in lessons}
    for lesson in lessons:
        lesson.order_index = -lesson.id
    db.flush()

    for item in payload.items:
        lessons_by_id[item.id].order_index = item.order_index

    db.commit()
    ordered = db.scalars(select(Lesson).where(Lesson.course_id == course_id).order_by(Lesson.order_index)).all()
    return ok([LessonOut.model_validate(lesson) for lesson in ordered], "Lesson order updated")


@router.get("/{lesson_id}")
def get_lesson(lesson_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    lesson = _accessible_lesson(db, lesson_id, current_user)
    return ok(LessonOut.model_validate(lesson).model_copy(update={
        "video_url": _lesson_asset_url(lesson, "video"),
        "document_url": _lesson_asset_url(lesson, "document"),
    }))


@router.get("/{lesson_id}/media/{kind}")
def get_lesson_media(
    lesson_id: int,
    kind: Literal["video", "document"],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lesson = _accessible_lesson(db, lesson_id, current_user)
    url = _lesson_asset_url(lesson, kind)
    if not url:
        raise HTTPException(status_code=404, detail="Lesson file not found")
    return ok({"url": url})


@router.patch("/{lesson_id}")
def update_lesson(
    lesson_id: int,
    payload: LessonUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.instructor)),
):
    lesson = db.get(Lesson, lesson_id, with_for_update=True)
    if not lesson or lesson.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")
    assert_course_owner(lesson.course, current_user)
    updates = payload.model_dump(exclude_unset=True)
    old_video_url = lesson.video_url
    old_document_url = lesson.document_url
    video_changed = "video_url" in updates and updates["video_url"] != old_video_url
    document_changed = "document_url" in updates and updates["document_url"] != old_document_url
    if video_changed:
        _validate_asset_link(updates["video_url"])
    if document_changed:
        _validate_asset_link(updates["document_url"])
    for field, value in updates.items():
        setattr(lesson, field, value)
    if document_changed and not lesson.document_url:
        lesson.document_name = None
        lesson.document_type = None
    video_folder = _asset_folder(lesson, "video")
    document_folder = _asset_folder(lesson, "document")
    db.commit()
    if video_changed:
        delete_storage_file(old_video_url, settings.supabase_lesson_files_bucket, video_folder)
    if document_changed:
        delete_storage_file(old_document_url, settings.supabase_lesson_files_bucket, document_folder)
    db.refresh(lesson)
    return ok(LessonOut.model_validate(lesson), "Lesson updated")


@router.post("/{lesson_id}/upload-video")
async def upload_lesson_video(
    lesson_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.instructor)),
):
    lesson = db.get(Lesson, lesson_id, with_for_update=True)
    if not lesson or lesson.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")
    assert_course_owner(lesson.course, current_user)

    upload_dir = _asset_folder(lesson, "video")
    max_size_mb = get_int_setting(db, "max_video_size_mb")
    new_url, _, _ = await _save_upload(
        file,
        upload_dir,
        get_extensions_setting(db, "allowed_video_extensions"),
        max_size_mb * 1024 * 1024,
        "Sai dinh dang video",
        f"Video vuot qua dung luong toi da {max_size_mb}MB",
    )
    old_url = lesson.video_url
    lesson.video_url = new_url
    db.commit()
    delete_storage_file(old_url, settings.supabase_lesson_files_bucket, upload_dir)
    db.refresh(lesson)
    return ok(LessonOut.model_validate(lesson), "Video uploaded")


@router.post("/{lesson_id}/upload-document")
async def upload_lesson_document(
    lesson_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.instructor)),
):
    lesson = db.get(Lesson, lesson_id, with_for_update=True)
    if not lesson or lesson.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")
    assert_course_owner(lesson.course, current_user)

    upload_dir = _asset_folder(lesson, "document")
    max_size_mb = get_int_setting(db, "max_document_size_mb")
    new_url, document_name, document_type = await _save_upload(
        file,
        upload_dir,
        get_extensions_setting(db, "allowed_document_extensions"),
        max_size_mb * 1024 * 1024,
        "Sai dinh dang tai lieu",
        f"Tai lieu vuot qua dung luong toi da {max_size_mb}MB",
    )
    old_url = lesson.document_url
    lesson.document_url = new_url
    lesson.document_name = document_name
    lesson.document_type = document_type
    db.commit()
    delete_storage_file(old_url, settings.supabase_lesson_files_bucket, upload_dir)
    db.refresh(lesson)
    return ok(LessonOut.model_validate(lesson), "Document uploaded")


@router.get("/{lesson_id}/download-document")
def download_lesson_document(lesson_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    lesson = _accessible_lesson(db, lesson_id, current_user)
    url = _lesson_asset_url(lesson, "document")
    if not url:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return RedirectResponse(url)


@router.get("/{lesson_id}/progress")
def get_lesson_progress(
    lesson_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.student)),
):
    lesson = _get_lesson_for_student_progress(db, lesson_id, current_user)
    progress = db.scalar(
        select(LearningProgress).where(
            LearningProgress.student_id == current_user.id,
            LearningProgress.lesson_id == lesson.id,
        )
    )
    if not progress:
        progress = _get_or_create_progress(db, lesson, current_user)
        db.commit()
        db.refresh(progress)
    return ok(ProgressOut.model_validate(progress))


@router.post("/{lesson_id}/progress")
def update_lesson_progress(
    lesson_id: int,
    payload: LessonProgressUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.student)),
):
    lesson = _get_lesson_for_student_progress(db, lesson_id, current_user)
    progress = _get_or_create_progress(db, lesson, current_user)
    apply_progress_update(
        progress,
        lesson,
        payload.watched_seconds,
        payload.max_watched_seconds,
        payload.duration_seconds,
        payload.progress_percent,
    )
    sync_lesson_completion(db, progress, lesson)
    db.commit()
    db.refresh(progress)
    return ok(ProgressOut.model_validate(progress), "Progress updated")


@router.post("/{lesson_id}/complete")
def complete_lesson(
    lesson_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.student)),
):
    lesson = _get_lesson_for_student_progress(db, lesson_id, current_user)
    if lesson.video_url:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Video lessons must be completed by watching at least {lesson.course.lesson_completion_percent}% and passing quiz if available")
    progress = _get_or_create_progress(db, lesson, current_user)
    progress.watched_seconds = lesson.duration_seconds or progress.watched_seconds or 0
    progress.max_watched_seconds = max(progress.max_watched_seconds or 0, lesson.duration_seconds or 0)
    progress.duration_seconds = max(progress.duration_seconds or 0, lesson.duration_seconds or 0)
    progress.progress_percent = 100
    progress.document_viewed = True
    sync_lesson_completion(db, progress, lesson)
    db.commit()
    db.refresh(progress)
    return ok(ProgressOut.model_validate(progress), "Lesson completed")


@router.delete("/{lesson_id}")
def soft_delete_lesson(lesson_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_roles(UserRole.instructor))):
    lesson = db.get(Lesson, lesson_id)
    if not lesson or lesson.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")
    assert_course_owner(lesson.course, current_user)
    lesson.is_deleted = True
    lesson.is_visible = False
    lesson.deleted_at = _now()
    db.commit()
    return ok(None, "Đã ẩn bài học")


@router.patch("/{lesson_id}/restore")
def restore_lesson(lesson_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_roles(UserRole.instructor))):
    lesson = db.get(Lesson, lesson_id)
    if not lesson:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bài học")
    assert_course_owner(lesson.course, current_user)
    if not lesson.is_deleted:
        return ok(LessonOut.model_validate(lesson), "Bài học đang hoạt động")
    if not _can_restore(lesson.deleted_at):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bài học đã quá thời hạn khôi phục")
    lesson.is_deleted = False
    lesson.deleted_at = None
    lesson.is_visible = True
    db.commit()
    db.refresh(lesson)
    return ok(LessonOut.model_validate(lesson), "Đã khôi phục bài học")
