CREATE TABLE instance_events (
    seq INTEGER PRIMARY KEY,
    lineage_id TEXT NOT NULL,
    instance_id TEXT NOT NULL,
    parent_instance_id TEXT,
    status TEXT NOT NULL CHECK(status IN ('ACTIVE','QUARANTINED','RETIRED')),
    detail TEXT NOT NULL,
    at TEXT NOT NULL
);
CREATE TABLE qualification_events (
    seq INTEGER PRIMARY KEY,
    admission_seq INTEGER NOT NULL REFERENCES admissions(seq),
    status TEXT NOT NULL CHECK(status IN ('ACTIVE','SUSPENDED','REVOKED','EXPIRED')),
    trigger_event_seq INTEGER NOT NULL REFERENCES events(seq),
    actor TEXT NOT NULL REFERENCES actors(id),
    at TEXT NOT NULL
);
CREATE INDEX qualification_history ON qualification_events(admission_seq,seq);
CREATE TABLE qualification_components (
    admission_seq INTEGER NOT NULL REFERENCES admissions(seq),
    component_admission_seq INTEGER NOT NULL REFERENCES admissions(seq),
    PRIMARY KEY(admission_seq,component_admission_seq),
    CHECK(admission_seq<>component_admission_seq)
);
CREATE INDEX qualification_dependents ON qualification_components(component_admission_seq,admission_seq);
