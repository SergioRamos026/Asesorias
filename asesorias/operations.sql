CREATE TABLE students (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    phone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    institution TEXT NOT NULL DEFAULT '',
    grade TEXT NOT NULL DEFAULT '',
    school_group TEXT NOT NULL DEFAULT '',
    registered_on TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    notes TEXT NOT NULL DEFAULT ''
);
CREATE INDEX students_name_idx ON students(name COLLATE NOCASE);
CREATE INDEX students_active_idx ON students(active);

CREATE TABLE groups (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    kind TEXT NOT NULL DEFAULT 'permanent' CHECK (kind IN ('permanent', 'temporary')),
    created_on TEXT NOT NULL,
    usual_schedule TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    notes TEXT NOT NULL DEFAULT ''
);
CREATE INDEX groups_name_idx ON groups(name COLLATE NOCASE);

CREATE TABLE topics (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    parent_id INTEGER REFERENCES topics(id),
    description TEXT NOT NULL DEFAULT '',
    difficulty TEXT NOT NULL DEFAULT '',
    prerequisites TEXT NOT NULL DEFAULT '',
    objectives TEXT NOT NULL DEFAULT '',
    material TEXT NOT NULL DEFAULT '',
    teacher_notes TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    CHECK (parent_id IS NULL OR parent_id <> id)
);
CREATE INDEX topics_parent_idx ON topics(parent_id, name COLLATE NOCASE);

CREATE TABLE group_members (
    group_id INTEGER NOT NULL REFERENCES groups(id),
    student_id INTEGER NOT NULL REFERENCES students(id),
    PRIMARY KEY (group_id, student_id)
);
CREATE INDEX group_members_student_idx ON group_members(student_id);

CREATE TABLE group_topics (
    group_id INTEGER NOT NULL REFERENCES groups(id),
    topic_id INTEGER NOT NULL REFERENCES topics(id),
    PRIMARY KEY (group_id, topic_id)
);
CREATE INDEX group_topics_topic_idx ON group_topics(topic_id);

CREATE TABLE sessions (
    id INTEGER PRIMARY KEY,
    starts_at TEXT NOT NULL,
    ends_at TEXT NOT NULL CHECK (ends_at > starts_at),
    duration_minutes INTEGER NOT NULL CHECK (duration_minutes IN (60, 90, 120, 150, 180)),
    extended_minutes INTEGER NOT NULL DEFAULT 0
        CHECK (extended_minutes >= 0 AND extended_minutes % 30 = 0
               AND duration_minutes + extended_minutes <= 180),
    group_id INTEGER REFERENCES groups(id),
    location TEXT NOT NULL DEFAULT '',
    modality TEXT NOT NULL DEFAULT '',
    payment_mode TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (
        status IN ('pending', 'confirmed', 'in_progress', 'completed', 'cancelled', 'rescheduled', 'no_show')
    ),
    rate_version_id INTEGER NOT NULL REFERENCES rate_versions(id),
    participant_count INTEGER NOT NULL CHECK (participant_count > 0),
    tariff_participant_count INTEGER NOT NULL CHECK (tariff_participant_count > 0),
    agreed_price_cents INTEGER NOT NULL CHECK (agreed_price_cents >= 0),
    actual_start_at TEXT,
    actual_end_at TEXT,
    academic_notes TEXT NOT NULL DEFAULT '',
    incidents TEXT NOT NULL DEFAULT '',
    CHECK (actual_end_at IS NULL OR (actual_start_at IS NOT NULL AND actual_end_at >= actual_start_at))
);
CREATE INDEX sessions_schedule_idx ON sessions(starts_at, ends_at);
CREATE INDEX sessions_group_idx ON sessions(group_id, starts_at);
CREATE INDEX sessions_status_idx ON sessions(status, starts_at);

CREATE TABLE session_participants (
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    student_id INTEGER NOT NULL REFERENCES students(id),
    price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
    base_price_cents INTEGER NOT NULL CHECK (base_price_cents >= 0),
    confirmed INTEGER NOT NULL DEFAULT 1 CHECK (confirmed IN (0, 1)),
    attendance TEXT NOT NULL DEFAULT 'pending'
        CHECK (attendance IN ('pending', 'present', 'absent', 'late', 'excused', 'cancelled')),
    arrival_at TEXT,
    departure_at TEXT,
    extension_minutes INTEGER NOT NULL DEFAULT 0 CHECK (extension_minutes IN (0, 30, 60, 90, 120)),
    PRIMARY KEY (session_id, student_id),
    CHECK (departure_at IS NULL OR arrival_at IS NULL OR departure_at >= arrival_at)
);
CREATE INDEX session_participants_student_idx ON session_participants(student_id, session_id);

CREATE TABLE session_topics (
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    topic_id INTEGER NOT NULL REFERENCES topics(id),
    PRIMARY KEY (session_id, topic_id)
);
CREATE INDEX session_topics_topic_idx ON session_topics(topic_id, session_id);

CREATE TABLE session_exercises (
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    exercise_id INTEGER NOT NULL REFERENCES exercises(id),
    PRIMARY KEY (session_id, exercise_id)
);
CREATE INDEX session_exercises_exercise_idx ON session_exercises(exercise_id);

CREATE TABLE cancellations (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    student_id INTEGER NOT NULL REFERENCES students(id),
    occurred_at TEXT NOT NULL,
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    decision TEXT NOT NULL CHECK (decision IN ('full', 'partial', 'waive', 'refund', 'credit', 'reschedule')),
    advance_minutes INTEGER NOT NULL,
    is_advance INTEGER NOT NULL CHECK (is_advance IN (0, 1)),
    is_no_show INTEGER NOT NULL DEFAULT 0 CHECK (is_no_show IN (0, 1)),
    previous_cents INTEGER NOT NULL CHECK (previous_cents >= 0),
    resulting_cents INTEGER NOT NULL CHECK (resulting_cents >= 0),
    target_session_id INTEGER REFERENCES sessions(id),
    FOREIGN KEY (session_id, student_id) REFERENCES session_participants(session_id, student_id),
    CHECK (target_session_id IS NULL OR target_session_id <> session_id)
);
CREATE INDEX cancellations_session_idx ON cancellations(session_id, student_id);
CREATE INDEX cancellations_occurred_idx ON cancellations(occurred_at DESC);

CREATE TABLE session_adjustments (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL,
    student_id INTEGER NOT NULL,
    occurred_at TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('maintain', 'reduce', 'manual', 'credit', 'refund', 'extension')),
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    previous_cents INTEGER NOT NULL CHECK (previous_cents >= 0),
    resulting_cents INTEGER NOT NULL CHECK (resulting_cents >= 0),
    FOREIGN KEY (session_id, student_id) REFERENCES session_participants(session_id, student_id)
);
CREATE INDEX session_adjustments_session_idx ON session_adjustments(session_id, student_id);
