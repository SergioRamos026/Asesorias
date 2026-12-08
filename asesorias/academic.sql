CREATE TABLE IF NOT EXISTS exercise_templates (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    statement_pattern TEXT NOT NULL,
    answer_expression TEXT NOT NULL,
    parameters TEXT NOT NULL,
    constraints TEXT NOT NULL DEFAULT '',
    procedure TEXT NOT NULL DEFAULT '',
    topic_id INTEGER REFERENCES topics(id),
    subtopic_id INTEGER REFERENCES topics(id),
    difficulty TEXT NOT NULL DEFAULT '',
    points INTEGER NOT NULL DEFAULT 1 CHECK(points > 0),
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1))
);
CREATE TABLE IF NOT EXISTS exercises (
    id INTEGER PRIMARY KEY,
    statement TEXT NOT NULL,
    topic_id INTEGER REFERENCES topics(id),
    subtopic_id INTEGER REFERENCES topics(id),
    difficulty TEXT NOT NULL DEFAULT '',
    answer TEXT NOT NULL DEFAULT '',
    procedure TEXT NOT NULL DEFAULT '',
    points INTEGER NOT NULL DEFAULT 1 CHECK(points > 0),
    tags TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    template_id INTEGER REFERENCES exercise_templates(id),
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1))
);
CREATE INDEX IF NOT EXISTS idx_exercises_topic ON exercises(topic_id, subtopic_id, active, difficulty);
CREATE TABLE IF NOT EXISTS academic_assignments (
    id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES students(id),
    exercise_id INTEGER NOT NULL REFERENCES exercises(id),
    statement TEXT NOT NULL,
    answer TEXT NOT NULL,
    assigned_on TEXT NOT NULL,
    reviewed_on TEXT,
    outcome TEXT NOT NULL DEFAULT 'Asignado' CHECK(outcome IN ('Asignado', 'Correcto', 'Incorrecto')),
    notes TEXT NOT NULL DEFAULT '',
    CHECK((outcome = 'Asignado') = (reviewed_on IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_assignments_student ON academic_assignments(student_id, assigned_on);
CREATE TABLE IF NOT EXISTS assessments (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('examen', 'práctica')),
    instructions TEXT NOT NULL DEFAULT '',
    created_on TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assessment_exercises (
    assessment_id INTEGER NOT NULL REFERENCES assessments(id),
    variant TEXT NOT NULL,
    position INTEGER NOT NULL CHECK(position > 0),
    exercise_id INTEGER NOT NULL REFERENCES exercises(id),
    statement TEXT NOT NULL,
    answer TEXT NOT NULL,
    procedure TEXT NOT NULL,
    points INTEGER NOT NULL CHECK(points > 0),
    PRIMARY KEY(assessment_id, variant, position),
    UNIQUE(assessment_id, variant, exercise_id)
);
CREATE TABLE IF NOT EXISTS assessment_results (
    id INTEGER PRIMARY KEY,
    assessment_id INTEGER NOT NULL REFERENCES assessments(id),
    student_id INTEGER NOT NULL REFERENCES students(id),
    variant TEXT NOT NULL,
    recorded_on TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_assessment_results_student ON assessment_results(student_id, recorded_on);
CREATE TABLE IF NOT EXISTS assessment_answers (
    result_id INTEGER NOT NULL REFERENCES assessment_results(id),
    position INTEGER NOT NULL CHECK(position > 0),
    response TEXT NOT NULL DEFAULT '',
    score REAL NOT NULL CHECK(score >= 0),
    PRIMARY KEY(result_id, position)
);
CREATE TABLE IF NOT EXISTS academic_progress (
    id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES students(id),
    topic_id INTEGER NOT NULL REFERENCES topics(id),
    recorded_on TEXT NOT NULL,
    initial_level TEXT NOT NULL,
    current_level TEXT NOT NULL,
    level_index INTEGER NOT NULL CHECK(level_index >= 0),
    assigned INTEGER NOT NULL DEFAULT 0 CHECK(assigned >= 0),
    correct INTEGER NOT NULL DEFAULT 0 CHECK(correct >= 0),
    incorrect INTEGER NOT NULL DEFAULT 0 CHECK(incorrect >= 0),
    difficulties TEXT NOT NULL DEFAULT '',
    mistakes TEXT NOT NULL DEFAULT '',
    strengths TEXT NOT NULL DEFAULT '',
    recommendations TEXT NOT NULL DEFAULT '',
    objectives TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    CHECK(correct + incorrect <= assigned)
);
CREATE INDEX IF NOT EXISTS idx_academic_progress_student ON academic_progress(student_id, topic_id, recorded_on);
CREATE TABLE IF NOT EXISTS academic_notes (
    id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES students(id),
    topic_id INTEGER REFERENCES topics(id),
    session_id INTEGER REFERENCES sessions(id),
    recorded_on TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_academic_notes_student ON academic_notes(student_id, recorded_on);
