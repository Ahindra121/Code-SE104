"""Initial PostgreSQL schema.

Revision ID: 20260516_0001
Revises:
Create Date: 2026-05-16
"""

from alembic import op

revision = "20260516_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Keep the original schema here so later revisions can add their own columns and tables.
    op.execute("CREATE TYPE user_role AS ENUM ('student', 'instructor', 'admin')")
    op.execute("CREATE TYPE course_level AS ENUM ('basic', 'intermediate', 'advanced')")
    op.execute("CREATE TYPE course_status AS ENUM ('draft', 'pending', 'approved', 'rejected', 'hidden', 'archived')")
    op.execute("CREATE TYPE enrollment_status AS ENUM ('active', 'cancelled', 'completed')")
    op.execute("CREATE TYPE answer_option AS ENUM ('A', 'B', 'C', 'D')")
    op.execute(
        """
        CREATE TABLE users (
            id SERIAL NOT NULL,
            email VARCHAR(255) NOT NULL,
            username VARCHAR(80) NOT NULL,
            full_name VARCHAR(255),
            phone VARCHAR(30),
            hashed_password VARCHAR(255) NOT NULL,
            role user_role NOT NULL,
            is_active BOOLEAN NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            PRIMARY KEY (id)
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX ix_users_email ON users (email)")
    op.execute("CREATE INDEX ix_users_id ON users (id)")
    op.execute("CREATE UNIQUE INDEX ix_users_username ON users (username)")
    op.execute(
        """
        CREATE TABLE courses (
            id SERIAL NOT NULL,
            title VARCHAR(255) NOT NULL,
            category VARCHAR(120) NOT NULL,
            description TEXT,
            price NUMERIC(12, 2) NOT NULL,
            thumbnail_url VARCHAR(600),
            level course_level NOT NULL,
            status course_status NOT NULL,
            instructor_id INTEGER NOT NULL,
            is_deleted BOOLEAN NOT NULL,
            rejection_reason TEXT,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            PRIMARY KEY (id),
            FOREIGN KEY(instructor_id) REFERENCES users (id) ON DELETE RESTRICT
        )
        """
    )
    op.execute("CREATE INDEX ix_courses_category ON courses (category)")
    op.execute("CREATE INDEX ix_courses_title ON courses (title)")
    op.execute("CREATE INDEX ix_courses_id ON courses (id)")
    op.execute(
        """
        CREATE TABLE lessons (
            id SERIAL NOT NULL,
            course_id INTEGER NOT NULL,
            title VARCHAR(255) NOT NULL,
            video_url VARCHAR(600),
            document_url VARCHAR(600),
            order_index INTEGER NOT NULL,
            duration_seconds INTEGER NOT NULL,
            is_visible BOOLEAN NOT NULL,
            is_deleted BOOLEAN NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT uq_lesson_course_order UNIQUE (course_id, order_index),
            FOREIGN KEY(course_id) REFERENCES courses (id) ON DELETE CASCADE
        )
        """
    )
    op.execute("CREATE INDEX ix_lessons_id ON lessons (id)")
    op.execute(
        """
        CREATE TABLE enrollments (
            id SERIAL NOT NULL,
            student_id INTEGER NOT NULL,
            course_id INTEGER NOT NULL,
            status enrollment_status NOT NULL,
            enrolled_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT uq_enrollment_student_course UNIQUE (student_id, course_id),
            FOREIGN KEY(student_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY(course_id) REFERENCES courses (id) ON DELETE CASCADE
        )
        """
    )
    op.execute("CREATE INDEX ix_enrollments_id ON enrollments (id)")
    op.execute(
        """
        CREATE TABLE certificates (
            id SERIAL NOT NULL,
            certificate_code VARCHAR(80) NOT NULL,
            student_id INTEGER NOT NULL,
            course_id INTEGER NOT NULL,
            issued_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT uq_certificate_student_course UNIQUE (student_id, course_id),
            FOREIGN KEY(student_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY(course_id) REFERENCES courses (id) ON DELETE CASCADE
        )
        """
    )
    op.execute("CREATE INDEX ix_certificates_id ON certificates (id)")
    op.execute("CREATE UNIQUE INDEX ix_certificates_certificate_code ON certificates (certificate_code)")
    op.execute(
        """
        CREATE TABLE reviews (
            id SERIAL NOT NULL,
            student_id INTEGER NOT NULL,
            course_id INTEGER NOT NULL,
            rating INTEGER NOT NULL,
            comment TEXT,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT uq_review_student_course UNIQUE (student_id, course_id),
            CONSTRAINT ck_review_rating_range CHECK (rating >= 1 AND rating <= 5),
            FOREIGN KEY(student_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY(course_id) REFERENCES courses (id) ON DELETE CASCADE
        )
        """
    )
    op.execute("CREATE INDEX ix_reviews_id ON reviews (id)")
    op.execute(
        """
        CREATE TABLE learning_progress (
            id SERIAL NOT NULL,
            student_id INTEGER NOT NULL,
            course_id INTEGER NOT NULL,
            lesson_id INTEGER NOT NULL,
            watched_seconds INTEGER NOT NULL,
            is_completed BOOLEAN NOT NULL,
            completed_at TIMESTAMP WITH TIME ZONE,
            PRIMARY KEY (id),
            CONSTRAINT uq_progress_student_lesson UNIQUE (student_id, lesson_id),
            FOREIGN KEY(student_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY(course_id) REFERENCES courses (id) ON DELETE CASCADE,
            FOREIGN KEY(lesson_id) REFERENCES lessons (id) ON DELETE CASCADE
        )
        """
    )
    op.execute("CREATE INDEX ix_learning_progress_id ON learning_progress (id)")
    op.execute(
        """
        CREATE TABLE questions (
            id SERIAL NOT NULL,
            lesson_id INTEGER NOT NULL,
            content TEXT NOT NULL,
            option_a VARCHAR(500) NOT NULL,
            option_b VARCHAR(500) NOT NULL,
            option_c VARCHAR(500) NOT NULL,
            option_d VARCHAR(500) NOT NULL,
            correct_option answer_option NOT NULL,
            is_active BOOLEAN NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            PRIMARY KEY (id),
            FOREIGN KEY(lesson_id) REFERENCES lessons (id) ON DELETE CASCADE
        )
        """
    )
    op.execute("CREATE INDEX ix_questions_id ON questions (id)")
    op.execute(
        """
        CREATE TABLE quiz_attempts (
            id SERIAL NOT NULL,
            student_id INTEGER NOT NULL,
            course_id INTEGER NOT NULL,
            lesson_id INTEGER NOT NULL,
            score FLOAT NOT NULL,
            total_questions INTEGER NOT NULL,
            correct_count INTEGER NOT NULL,
            passed BOOLEAN NOT NULL,
            submitted_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            PRIMARY KEY (id),
            FOREIGN KEY(student_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY(course_id) REFERENCES courses (id) ON DELETE CASCADE,
            FOREIGN KEY(lesson_id) REFERENCES lessons (id) ON DELETE CASCADE
        )
        """
    )
    op.execute("CREATE INDEX ix_quiz_attempts_id ON quiz_attempts (id)")
    op.execute(
        """
        CREATE TABLE quiz_answers (
            id SERIAL NOT NULL,
            attempt_id INTEGER NOT NULL,
            question_id INTEGER NOT NULL,
            selected_option answer_option NOT NULL,
            is_correct BOOLEAN NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT uq_answer_attempt_question UNIQUE (attempt_id, question_id),
            FOREIGN KEY(attempt_id) REFERENCES quiz_attempts (id) ON DELETE CASCADE,
            FOREIGN KEY(question_id) REFERENCES questions (id) ON DELETE CASCADE
        )
        """
    )
    op.execute("CREATE INDEX ix_quiz_answers_id ON quiz_answers (id)")


def downgrade() -> None:
    op.execute("DROP TABLE quiz_answers")
    op.execute("DROP TABLE quiz_attempts")
    op.execute("DROP TABLE questions")
    op.execute("DROP TABLE learning_progress")
    op.execute("DROP TABLE reviews")
    op.execute("DROP TABLE certificates")
    op.execute("DROP TABLE enrollments")
    op.execute("DROP TABLE lessons")
    op.execute("DROP TABLE courses")
    op.execute("DROP TABLE users")
    op.execute("DROP TYPE user_role")
    op.execute("DROP TYPE course_level")
    op.execute("DROP TYPE course_status")
    op.execute("DROP TYPE enrollment_status")
    op.execute("DROP TYPE answer_option")
