"""Current qualification projected from append-only events, separate from audit findings."""

from control import ledger
from control.canonical import now

INACTIVE = {"SUSPENDED", "REVOKED", "EXPIRED"}
EVIDENCE_CAUSES = {
    "FREEZE_INTEGRITY",
    "FUTURE_INFORMATION",
    "MATERIAL_EVIDENCE",
}


def current(db, candidate_id):
    row = db.execute(
        "SELECT q.status,a.seq AS admission_seq,a.plan_id FROM qualification_events q "
        "JOIN admissions a ON a.seq=q.admission_seq WHERE a.candidate_id=? ORDER BY q.seq DESC LIMIT 1",
        (candidate_id,),
    ).fetchone()
    return (
        dict(row)
        if row
        else {"status": "NOT_QUALIFIED", "admission_seq": None, "plan_id": None}
    )


def append(db, actor, admission_seq, status, trigger):
    db.execute(
        "INSERT INTO qualification_events(admission_seq,status,trigger_event_seq,actor,at) VALUES(?,?,?,?,?)",
        (admission_seq, status, trigger, actor, now()),
    )


def component_approvals(db, subject):
    if subject.get("portfolio_type") != "MULTI_STRATEGY":
        return []
    approvals = []
    for component in subject["components"]:
        verdict = db.execute(
            "SELECT q.status,q.admission_seq FROM freezes f JOIN admissions a ON a.candidate_id=f.candidate_id "
            "JOIN qualification_events q ON q.admission_seq=a.seq WHERE f.subject_id=? "
            "ORDER BY f.version DESC,q.seq DESC LIMIT 1",
            (component,),
        ).fetchone()
        if not verdict:
            continue  # Independent portfolio evidence need not inherit a component approval.
        if verdict["status"] != "ACTIVE":
            return None
        approvals.append(verdict["admission_seq"])
    return approvals


def invalidate(db, actor, admission_seq, status, cause, trigger, why):
    """Invalidate this approval and any qualification relying on that exact approval."""
    pending = [admission_seq]
    while pending:
        affected = pending.pop()
        latest = db.execute(
            "SELECT status FROM qualification_events WHERE admission_seq=? ORDER BY seq DESC LIMIT 1",
            (affected,),
        ).fetchone()
        if (
            not latest
            or latest["status"] not in {"ACTIVE", "SUSPENDED"}
            or latest["status"] == status
        ):
            continue
        approval = db.execute(
            "SELECT candidate_id,plan_id FROM admissions WHERE seq=?", (affected,)
        ).fetchone()
        event, _ = ledger.event(
            db,
            actor,
            "QUALIFICATION_INVALIDATED",
            approval["candidate_id"],
            {
                "admission_seq": affected,
                "plan_id": approval["plan_id"],
                "status": status,
                "cause": cause,
                "root_admission_seq": admission_seq,
                "trigger_event_seq": trigger,
                "reason": why,
            },
        )
        append(db, actor, affected, status, event)
        pending.extend(
            row[0]
            for row in db.execute(
                "SELECT admission_seq FROM qualification_components WHERE component_admission_seq=?",
                (affected,),
            )
        )
