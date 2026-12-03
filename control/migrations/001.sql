CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE actors (
    id TEXT PRIMARY KEY, uid INTEGER NOT NULL UNIQUE,
    role TEXT NOT NULL CHECK(role IN ('COMMANDER','RESEARCH','AUDIT'))
);
CREATE TABLE tasks (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, payload TEXT NOT NULL, sha256 TEXT NOT NULL);
CREATE TABLE records (
    id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
    kind TEXT NOT NULL, owner TEXT NOT NULL REFERENCES actors(id),
    parent_id TEXT REFERENCES records(id), created_at TEXT NOT NULL, body TEXT NOT NULL, sha256 TEXT NOT NULL
);
CREATE TABLE record_links (
    record_id TEXT NOT NULL REFERENCES records(id), related_id TEXT NOT NULL REFERENCES records(id),
    relation TEXT NOT NULL, PRIMARY KEY(record_id, related_id, relation)
);
CREATE TABLE authorizations (
    id TEXT PRIMARY KEY, actor TEXT NOT NULL REFERENCES actors(id), task_id TEXT NOT NULL REFERENCES tasks(id),
    granted_by TEXT NOT NULL REFERENCES actors(id), action TEXT NOT NULL, scope TEXT NOT NULL,
    created_at TEXT NOT NULL, expires_at TEXT NOT NULL, reason TEXT NOT NULL
);
CREATE TABLE revocations (
    authorization_id TEXT PRIMARY KEY REFERENCES authorizations(id), actor TEXT NOT NULL REFERENCES actors(id),
    created_at TEXT NOT NULL, reason TEXT NOT NULL
);
CREATE TABLE limits (
    seq INTEGER PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), resource TEXT NOT NULL,
    new_limit INTEGER NOT NULL CHECK(new_limit>=0), approval TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE attempts (
    id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), actor TEXT NOT NULL REFERENCES actors(id),
    request_id TEXT NOT NULL, request_sha TEXT NOT NULL, recipe TEXT NOT NULL, scope TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE(task_id, request_id)
);
CREATE TABLE attempt_experiments (
    attempt_id TEXT NOT NULL REFERENCES attempts(id), experiment_id TEXT NOT NULL REFERENCES records(id),
    PRIMARY KEY(attempt_id,experiment_id)
);
CREATE TABLE budget_events (
    seq INTEGER PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
    attempt_id TEXT REFERENCES attempts(id), resource TEXT NOT NULL, reserved_delta INTEGER NOT NULL,
    used_delta INTEGER NOT NULL CHECK(used_delta>=0), event TEXT NOT NULL, reason TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE state_transitions (
    seq INTEGER PRIMARY KEY, object_type TEXT NOT NULL, object_id TEXT NOT NULL,
    previous TEXT, next TEXT NOT NULL, actor TEXT NOT NULL REFERENCES actors(id), at TEXT NOT NULL, reason TEXT NOT NULL
);
CREATE TABLE remote_runs (
    attempt_id TEXT PRIMARY KEY REFERENCES attempts(id), provider TEXT NOT NULL,
    run_id TEXT NOT NULL UNIQUE, recorded_at TEXT NOT NULL
);
CREATE TABLE artifacts (
    id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), owner TEXT NOT NULL REFERENCES actors(id),
    attempt_id TEXT REFERENCES attempts(id), purpose TEXT NOT NULL, visibility TEXT NOT NULL,
    sha256 TEXT NOT NULL, size INTEGER NOT NULL CHECK(size>=0), created_at TEXT NOT NULL
);
CREATE TABLE freezes (
    candidate_id TEXT PRIMARY KEY REFERENCES records(id), subject_id TEXT NOT NULL REFERENCES records(id),
    version INTEGER NOT NULL CHECK(version>=1), supersedes_id TEXT REFERENCES freezes(candidate_id),
    index_sha TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE freeze_files (
    candidate_id TEXT NOT NULL REFERENCES freezes(candidate_id), role TEXT NOT NULL,
    path TEXT NOT NULL, artifact_id TEXT NOT NULL REFERENCES artifacts(id), PRIMARY KEY(candidate_id,path)
);
CREATE TABLE samples (
    id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), dataset_identity TEXT NOT NULL,
    version TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('DEVELOPMENT','VALIDATION','FINAL_TEST','FORWARD')),
    start_date TEXT NOT NULL, end_date TEXT NOT NULL, artifact_id TEXT NOT NULL REFERENCES artifacts(id)
);
CREATE TABLE sample_events (
    seq INTEGER PRIMARY KEY, sample_id TEXT NOT NULL REFERENCES samples(id),
    actor TEXT NOT NULL REFERENCES actors(id), candidate_id TEXT REFERENCES freezes(candidate_id),
    plan_id TEXT REFERENCES records(id), authorization_id TEXT REFERENCES authorizations(id),
    action TEXT NOT NULL, scope TEXT NOT NULL, at TEXT NOT NULL
);
CREATE UNIQUE INDEX one_final_execution_per_sample ON sample_events(sample_id) WHERE action='FINAL_EXECUTED';
CREATE UNIQUE INDEX one_disclosure_per_sample ON sample_events(sample_id) WHERE action='DISCLOSED';
CREATE TABLE audit_plans (
    plan_id TEXT PRIMARY KEY REFERENCES records(id), candidate_id TEXT NOT NULL REFERENCES freezes(candidate_id),
    sample_id TEXT NOT NULL REFERENCES samples(id), auditor TEXT NOT NULL REFERENCES actors(id),
    locked_at TEXT NOT NULL, plan_sha TEXT NOT NULL
);
CREATE TABLE method_receipts (
    id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), plan_id TEXT NOT NULL REFERENCES audit_plans(plan_id),
    actor TEXT NOT NULL REFERENCES actors(id), evidence_id TEXT NOT NULL REFERENCES artifacts(id), body TEXT NOT NULL
);
CREATE TABLE audit_findings (
    plan_id TEXT NOT NULL REFERENCES audit_plans(plan_id), module TEXT NOT NULL, dimension TEXT NOT NULL,
    actor TEXT NOT NULL REFERENCES actors(id), check_record_id TEXT NOT NULL UNIQUE REFERENCES records(id),
    body TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY(plan_id,module,dimension)
);
CREATE TABLE admissions (
    seq INTEGER PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES freezes(candidate_id),
    plan_id TEXT NOT NULL REFERENCES audit_plans(plan_id), actor TEXT NOT NULL REFERENCES actors(id), body TEXT NOT NULL,
    at TEXT NOT NULL
);
CREATE TABLE events (
    seq INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL REFERENCES actors(id),
    action TEXT NOT NULL, entity TEXT NOT NULL, payload TEXT NOT NULL, prev_sha TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE
);
CREATE INDEX records_task_kind ON records(task_id,kind,id);
CREATE INDEX state_history ON state_transitions(object_type,object_id,seq);
CREATE INDEX budget_task ON budget_events(task_id,resource);
CREATE INDEX samples_source ON samples(dataset_identity,start_date,end_date);
