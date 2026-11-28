from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import require_roles
from app.models.entities import Course, Enrollment, EnrollmentStatus, FinalTestSubmission, FinalTestSubmissionStatus, LearningProgress, Lesson, Question, QuizAttempt, User, UserRole
from app.schemas.common import ok
from app.schemas.progress import CourseProgressOut, ProgressOut, ProgressUpdate

router = APIRouter(prefix="/progress", tags=["Progress"])


def require_enrollment(db: Session, student_id: int, course_id: int) -> Enrollment:
    enrollment = db.scalar(
        select(Enrollment).where(
            Enrollment.student_id == student_id,
            Enrollment.course_id == course_id,
            Enrollment.status.in_([EnrollmentStatus.active, EnrollmentStatus.completed]),
        )
    )
    if not enrollment:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Enrollment required")
    return enrollment


def calculate_course_progress(db: Session, student_id: int, course_id: int) -> CourseProgressOut:
    lessons = db.execute(
        select(Lesson.id, LearningProgress.is_completed)
        .outerjoin(
            LearningProgress,
            and_(LearningProgress.lesson_id == Lesson.id, LearningProgress.student_id == student_id),
        )
        .where(Lesson.course_id == course_id, Lesson.is_deleted.is_(False), Lesson.is_visible.is_(True))
    ).all()
    completed_lesson_ids = [lesson_id for lesson_id, completed in lessons if completed]
    total = len(lessons)
    completed = len(completed_lesson_ids)
    percent = round((completed / total) * 100, 2) if total else 0.0
    return CourseProgressOut(
        course_id=course_id,
        completed_lessons=completed,
        total_lessons=total,
        percent=percent,
        completed_lesson_ids=completed_lesson_ids,
    )


def course_completion_error(db: Session, student_id: int, course: Course) -> str | None:
    progress = calculate_course_progress(db, student_id, course.id)
    if not progress.total_lessons or progress.completed_lessons != progress.total_lessons:
        return "Course lessons are not 100% completed"

    if course.require_final_test and not db.scalar(
        select(FinalTestSubmission.id).where(
            FinalTestSubmission.student_id == student_id,
            FinalTestSubmission.course_id == course.id,
            FinalTestSubmission.status == FinalTestSubmissionStatus.passed,
        ).limit(1)
    ):
        return "Final test is not passed"

    active_quiz = select(Question.id).where(Question.lesson_id == Lesson.id, Question.is_active.is_(True)).exists()
    passing_attempt = select(QuizAttempt.id).where(
        QuizAttempt.lesson_id == Lesson.id, QuizAttempt.student_id == student_id, QuizAttempt.passed.is_(True)
    ).exists()
    if db.scalar(select(Lesson.id).where(Lesson.id.in_(progress.completed_lesson_ids), active_quiz, ~passing_attempt).limit(1)):
        return "Required quizzes are not passed"
    return None


def _has_active_quiz(db: Session, lesson_id: int) -> bool:
    return bool(
        db.scalar(
            select(Question.id).where(
                Question.lesson_id == lesson_id,
                Question.is_active.is_(True),
            )
        )
    )


def _has_passing_quiz(db: Session, student_id: int, lesson_id: int) -> bool:
    return bool(
        db.scalar(
            select(QuizAttempt).where(
                QuizAttempt.student_id == student_id,
                QuizAttempt.lesson_id == lesson_id,
                QuizAttempt.passed.is_(True),
            )
        )
    )


def sync_lesson_completion(db: Session, progress: LearningProgress, lesson: Lesson) -> None:
    if progress.is_completed:
        return
    if lesson.video_url:
        content_completed = (progress.progress_percent or 0) >= lesson.course.lesson_completion_percent
    else:
        content_completed = True

    quiz_completed = not _has_active_quiz(db, lesson.id) or _has_passing_quiz(db, progress.student_id, lesson.id)
    if content_completed and quiz_completed:
        progress.is_completed = True
        progress.completed_at = progress.completed_at or datetime.now(UTC)


def apply_progress_update(
    progress: LearningProgress,
    lesson: Lesson,
    watched_seconds: int,
    max_watched_seconds: int,
    duration_seconds: int,
    progress_percent: float,
) -> None:
    progress.duration_seconds = max(progress.duration_seconds or 0, duration_seconds, lesson.duration_seconds or 0)
    previous_max_watched = progress.max_watched_seconds or 0

    if progress.duration_seconds:
        safe_watched_seconds = min(watched_seconds, progress.duration_seconds)
        requested_max_watched = min(max(max_watched_seconds, safe_watched_seconds), progress.duration_seconds)
    else:
        safe_watched_seconds = watched_seconds
        requested_max_watched = max(max_watched_seconds, safe_watched_seconds)

    if lesson.video_url and not progress.is_completed:
        last_updated = progress.updated_at
        if last_updated and last_updated.tzinfo is None:
            last_updated = last_updated.replace(tzinfo=UTC)
        elapsed_seconds = 0 if not last_updated else max(0, int((datetime.now(UTC) - last_updated).total_seconds()))
        requested_max_watched = min(requested_max_watched, previous_max_watched + elapsed_seconds + 5)

    progress.max_watched_seconds = max(previous_max_watched, requested_max_watched)
    progress.watched_seconds = min(safe_watched_seconds, progress.max_watched_seconds)
    calculated_percent = (
        0
        if progress.duration_seconds <= 0
        else round((progress.max_watched_seconds / progress.duration_seconds) * 100, 2)
    )
    progress.progress_percent = 100 if progress.is_completed else min(100, calculated_percent)


@router.post("")
def update_progress(payload: ProgressUpdate, db: Session = Depends(get_db), current_user: User = Depends(require_roles(UserRole.student))):
    lesson = db.get(Lesson, payload.lesson_id)
    if not lesson or lesson.is_deleted or not lesson.is_visible:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")
    require_enrollment(db, current_user.id, lesson.course_id)
    progress = db.scalar(select(LearningProgress).where(LearningProgress.student_id == current_user.id, LearningProgress.lesson_id == lesson.id))
    if not progress:
        progress = LearningProgress(
            student_id=current_user.id,
            course_id=lesson.course_id,
            lesson_id=lesson.id,
            watched_seconds=0,
            is_completed=False,
        )
        db.add(progress)
    apply_progress_update(
        progress,
        lesson,
        payload.watched_seconds,
        payload.max_watched_seconds,
        payload.duration_seconds,
        payload.progress_percent,
    )
    progress.document_viewed = progress.document_viewed or payload.document_viewed
    sync_lesson_completion(db, progress, lesson)
    db.commit()
    db.refresh(progress)
    return ok(ProgressOut.model_validate(progress), "Progress updated")


@router.get("/course/{course_id}")
def course_progress(course_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_roles(UserRole.student))):
    require_enrollment(db, current_user.id, course_id)
    return ok(calculate_course_progress(db, current_user.id, course_id))
