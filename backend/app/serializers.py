"""只读序列化：把 ORM 事实转成 API 视图；派生状态来自当前有效证据。"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .services.common import user_ref
from .services.builds import build_qa_summary
from .services.release import coverage_for_support


def product_brief(db: Session, p: m.Product) -> dict:
    configs = db.execute(select(m.ProductConfig).where(
        m.ProductConfig.product_id == p.id).order_by(m.ProductConfig.id)).scalars().all()
    rev = db.execute(select(m.SupportConfigRevision).where(
        m.SupportConfigRevision.product_id == p.id).order_by(
        m.SupportConfigRevision.effective_from.desc(),
        m.SupportConfigRevision.id.desc())).scalars().first()
    return {
        "id": p.id, "name": p.name, "current_version": p.current_version,
        "configs": [{"key": c.key, "name": c.name, "description": c.description}
                    for c in configs],
        "current_support_configs": rev.config_keys if rev else [],
        "support_revision_id": rev.id if rev else None,
        "support_effective_from": rev.effective_from if rev else None,
    }


def defect_detail(db: Session, d: m.Defect) -> dict:
    reporter = db.get(m.User, d.reporter_id)
    product = db.get(m.Product, d.product_id)
    repro = db.execute(select(m.ReproAttempt).where(
        m.ReproAttempt.defect_id == d.id).order_by(m.ReproAttempt.id)).scalars().all()
    memberships = db.execute(select(m.GroupMembership).where(
        m.GroupMembership.defect_id == d.id,
        m.GroupMembership.state != "removed")).scalars().all()
    return {
        "id": d.id, "key": d.key, "title": d.title,
        "product_id": d.product_id, "product_name": product.name,
        "affected_versions": list(d.affected_versions),
        "status": d.status, "created_at": d.created_at,
        "closed_at": d.closed_at, "close_note": d.close_note,
        "config": d.config, "error_code": d.error_code,
        "repro_steps": d.repro_steps,
        "expected_result": d.expected_result, "actual_result": d.actual_result,
        "withdraw_note": d.withdraw_note,
        "reporter": user_ref(reporter),
        "group_memberships": [
            {"group_id": ms.group_id, "state": ms.state,
             "decide_note": ms.decide_note, "version_scope": list(ms.version_scope)}
            for ms in memberships
        ],
        "repro_attempts": [
            {"id": a.id, "verdict": a.verdict, "note": a.note,
             "created_at": a.created_at, "triager": user_ref(db.get(m.User, a.triager_id))}
            for a in repro
        ],
        "coverage": coverage_for_support(db, d),
    }


def message_dict(db: Session, x: m.Message) -> dict:
    return {"id": x.id, "kind": x.kind, "body": x.body,
            "created_at": x.created_at, "author": user_ref(db.get(m.User, x.author_id))}


def attachment_dict(a: m.Attachment, visible: bool = True) -> dict:
    return {"id": a.id, "filename": a.filename,
            "owner_customer": a.owner_customer, "created_at": a.created_at,
            "content": a.content if visible else None,
            "note": None if visible else "跨客户附件：未获授权，内容不可见"}


def change_dict(db: Session, c: m.Change) -> dict:
    return {"id": c.id, "change_no": c.change_no, "defect_id": c.defect_id,
            "description": c.description, "created_at": c.created_at,
            "developer": user_ref(db.get(m.User, c.developer_id))}


def build_dict(db: Session, b: m.Build) -> dict:
    change = db.get(m.Change, b.change_id)
    summary = build_qa_summary(db, b)
    return {
        "id": b.id, "build_no": b.build_no, "change_id": b.change_id,
        "change_no": change.change_no, "defect_id": b.defect_id,
        "developer": user_ref(db.get(m.User, b.developer_id)),
        "required_configs": list(b.required_configs),
        "config_summary": b.config_summary, "code_edition": b.code_edition,
        "created_at": b.created_at,
        "candidate_state": b.candidate_state, "candidate_note": b.candidate_note,
        "approved_at": b.approved_at, "scope_configs": b.scope_configs,
        "qa_summary": summary,
    }


def test_case_dict(t: m.TestCase) -> dict:
    return {"id": t.id, "defect_id": t.defect_id, "title": t.title,
            "config_key": t.config_key, "test_input": t.test_input,
            "expected_output": t.expected_output, "steps": t.steps,
            "version": t.version, "archived": t.archived,
            "edited_from_id": t.edited_from_id, "edit_reason": t.edit_reason,
            "created_at": t.created_at}


def slot_dict(db: Session, s: m.EnvironmentSlot) -> dict:
    run = db.get(m.EnvironmentRun, s.run_id) if s.run_id else None
    return {"id": s.id, "name": s.name, "state": s.state,
            "data_domain": s.data_domain, "occupied_since": s.occupied_since,
            "run_no": run.run_no if run else None}


def run_dict(db: Session, r: m.EnvironmentRun) -> dict:
    build = db.get(m.Build, r.build_id)
    slot = db.get(m.EnvironmentSlot, r.slot_id) if r.slot_id else None
    return {
        "id": r.id, "run_no": r.run_no, "build_id": r.build_id,
        "build_no": build.build_no, "state": r.state,
        "slot": slot.name if slot else None, "data_domain": r.data_domain,
        "created_at": r.created_at, "started_at": r.started_at,
        "finished_at": r.finished_at, "queued_note": r.queued_note,
        "delay_minutes": r.delay_minutes,
        "contamination_config": r.contamination_config,
        "timeout_config": r.timeout_config,
        "live_records": r.live_records,
        "config_results": [
            {
                "id": x.id, "config_key": x.config_key, "seq": x.seq,
                "state": x.state, "phase_entered_at": x.phase_entered_at,
                "install_clear_minutes": x.install_clear_minutes,
                "test_minutes": x.test_minutes,
                "records": x.records, "actual_output": x.actual_output,
                "failure_reason": x.failure_reason,
                "isolation_check": x.isolation_check,
                "resolved_note": x.resolved_note,
            } for x in sorted(r.config_results, key=lambda z: z.seq)
        ],
    }


def installation_dict(db: Session, i: m.Installation) -> dict:
    build = db.get(m.Build, i.build_id)
    return {"id": i.id, "install_no": i.install_no, "build_id": i.build_id,
            "build_no": build.build_no, "target_customer": i.target_customer,
            "target_version": i.target_version, "requested_config": i.requested_config,
            "returned_build_no": i.returned_build_no,
            "returned_config": i.returned_config, "state": i.state,
            "matched": i.matched, "note": i.note, "created_at": i.created_at}


def event_dict(db: Session, e: m.EventLog) -> dict:
    return {"id": e.id, "ts": e.ts, "category": e.category, "message": e.message,
            "payload": e.payload, "actor": user_ref(db.get(m.User, e.actor_id))
            if e.actor_id else None}


# --- 重复缺陷关联组与内部修复主项 ----------------------------------------------

def _membership_dict(db: Session, ms: m.GroupMembership) -> dict:
    d = db.get(m.Defect, ms.defect_id)
    reporter = db.get(m.User, d.reporter_id)
    decider = db.get(m.User, ms.decided_by) if ms.decided_by else None
    return {
        "membership_id": ms.id, "defect_id": d.id, "defect_key": d.key,
        "title": d.title, "status": d.status, "error_code": d.error_code,
        "customer": reporter.customer, "reporter": user_ref(reporter),
        "config": d.config, "affected_versions": list(d.affected_versions),
        "membership_state": ms.state,
        "version_scope": list(ms.version_scope), "config_scope": ms.config_scope,
        "decide_note": ms.decide_note, "remove_reason": ms.remove_reason,
        "decided_by": user_ref(decider), "decided_at": ms.decided_at,
        "coverage": coverage_for_support(db, d),
    }


def group_brief(db: Session, g: m.DefectGroup) -> dict:
    members = db.execute(select(m.GroupMembership).where(
        m.GroupMembership.group_id == g.id,
        m.GroupMembership.state != "removed")).scalars().all()
    counts: dict[str, int] = {}
    for ms in members:
        counts[ms.state] = counts.get(ms.state, 0) + 1
    return {"id": g.id, "group_no": g.group_no, "title": g.title,
            "state": g.state, "member_counts": counts,
            "total_members": len(members)}


def group_detail(db: Session, g: m.DefectGroup) -> dict:
    memberships = db.execute(select(m.GroupMembership).where(
        m.GroupMembership.group_id == g.id).order_by(
        m.GroupMembership.id)).scalars().all()
    candidates = db.execute(select(m.DuplicateCandidate).where(
        m.DuplicateCandidate.group_id == g.id)).scalars().all()
    opinions = db.execute(select(m.GroupReviewOpinion).where(
        m.GroupReviewOpinion.group_id == g.id).order_by(
        m.GroupReviewOpinion.id)).scalars().all()
    summaries = db.execute(select(m.SanitizedSummary).where(
        m.SanitizedSummary.group_id == g.id)).scalars().all()
    masters = db.execute(select(m.FixMaster).where(
        m.FixMaster.group_id == g.id).order_by(m.FixMaster.id)).scalars().all()

    return {
        **group_brief(db, g),
        "product_id": g.product_id,
        "owner": user_ref(db.get(m.User, g.owner_id)) if g.owner_id else None,
        "created_at": g.created_at,
        "memberships": [_membership_dict(db, ms) for ms in memberships],
        "candidates": [
            {"id": c.id, "defect_id": c.defect_id, "other_defect_id": c.other_defect_id,
             "title_score": c.title_score, "error_code_score": c.error_code_score,
             "repro_score": c.repro_score, "overall_score": c.overall_score,
             "match_detail": c.match_detail}
            for c in candidates
        ],
        "opinions": [
            {"id": o.id, "defect_id": o.defect_id, "opinion": o.opinion,
             "reason": o.reason, "created_at": o.created_at,
             "author": user_ref(db.get(m.User, o.author_id))}
            for o in opinions
        ],
        "summaries": [_summary_dict(db, s) for s in summaries],
        "masters": [master_detail(db, fm) for fm in masters],
        "split_preview": _split_preview(db, g),
    }


def _summary_dict(db: Session, s: m.SanitizedSummary) -> dict:
    disclosures = db.execute(select(m.SummaryDisclosure).where(
        m.SummaryDisclosure.summary_id == s.id)).scalars().all()
    flags = db.execute(select(m.SummaryFlag).where(
        m.SummaryFlag.summary_id == s.id)).scalars().all()
    source = db.get(m.Defect, s.source_defect_id)
    return {
        "id": s.id, "source_defect_id": s.source_defect_id,
        "source_defect_key": source.key, "body": s.body, "state": s.state,
        "approved_at": s.approved_at, "created_at": s.created_at,
        "disclosures": [
            {"customer": x.shared_with_customer, "created_at": x.created_at}
            for x in disclosures],
        "flags": [{"reason": f.reason, "created_at": f.created_at} for f in flags],
    }


def master_detail(db: Session, fm: m.FixMaster) -> dict:
    acceptances = db.execute(select(m.ConfigAcceptance).where(
        m.ConfigAcceptance.master_id == fm.id).order_by(
        m.ConfigAcceptance.config_key)).scalars().all()
    mappings = db.execute(select(m.ReportConfigMapping).where(
        m.ReportConfigMapping.master_id == fm.id).order_by(
        m.ReportConfigMapping.id)).scalars().all()
    adoptions = db.execute(select(m.EvidenceAdoption).where(
        m.EvidenceAdoption.master_id == fm.id)).scalars().all()
    anchor = db.get(m.Defect, fm.anchor_defect_id)
    return {
        "id": fm.id, "master_no": fm.master_no, "group_id": fm.group_id,
        "title": fm.title, "state": fm.state, "created_at": fm.created_at,
        "anchor_defect_id": fm.anchor_defect_id, "anchor_defect_key": anchor.key,
        "owner": user_ref(db.get(m.User, fm.owner_id)),
        "acceptances": [
            {"id": a.id, "config_key": a.config_key, "state": a.state,
             "build_id": a.build_id,
             "build_no": db.get(m.Build, a.build_id).build_no if a.build_id else None,
             "run_id": a.run_id, "accepted_at": a.accepted_at, "note": a.note}
            for a in acceptances],
        "mappings": [
            {"id": mp.id, "defect_id": mp.defect_id,
             "defect_key": db.get(m.Defect, mp.defect_id).key,
             "config_key": mp.config_key, "active": mp.active}
            for mp in mappings],
        "adoptions": [
            {"id": a.id, "defect_id": a.defect_id,
             "defect_key": db.get(m.Defect, a.defect_id).key,
             "build_id": a.build_id,
             "build_no": db.get(m.Build, a.build_id).build_no,
             "config_key": a.config_key, "run_id": a.run_id,
             "adopted_by": user_ref(db.get(m.User, a.adopted_by)),
             "created_at": a.created_at}
            for a in adoptions],
        "report_progress": _report_progress(db, fm, mappings, acceptances, adoptions),
    }


def _report_progress(db: Session, fm: m.FixMaster, mappings, acceptances,
                     adoptions) -> list[dict]:
    """每个客户报告的独立进度：映射配置是否验收通过、证据是否采用、安装关闭事实。"""
    acc_by_cfg = {a.config_key: a for a in acceptances}
    out = []
    for mp in mappings:
        d = db.get(m.Defect, mp.defect_id)
        reporter = db.get(m.User, d.reporter_id)
        acc = acc_by_cfg.get(mp.config_key)
        adopted = next((a for a in adoptions
                        if a.defect_id == d.id and a.config_key == mp.config_key
                        and mp.active), None)
        out.append({
            "defect_id": d.id, "defect_key": d.key, "customer": reporter.customer,
            "defect_status": d.status, "config_key": mp.config_key,
            "mapping_active": mp.active,
            "config_accepted": bool(acc and acc.state == "accepted"),
            "evidence_adopted": adopted is not None,
            "coverage": coverage_for_support(db, d),
            "install_blocked": not (mp.active and acc and acc.state == "accepted"
                                    and adopted is not None),
        })
    return out


def _split_preview(db: Session, g: m.DefectGroup) -> dict:
    """拆组预览：若现在改判迁出，各成员的映射/证据/责任会如何变化（不执行）。"""
    memberships = db.execute(select(m.GroupMembership).where(
        m.GroupMembership.group_id == g.id,
        m.GroupMembership.state == "confirmed")).scalars().all()
    rows = []
    for ms in memberships:
        d = db.get(m.Defect, ms.defect_id)
        mappings = db.execute(select(m.ReportConfigMapping).join(
            m.FixMaster, m.FixMaster.id == m.ReportConfigMapping.master_id
        ).where(m.ReportConfigMapping.defect_id == d.id,
                m.FixMaster.group_id == g.id)).scalars().all()
        own_adoptions = db.execute(select(m.EvidenceAdoption).where(
            m.EvidenceAdoption.defect_id == d.id)).scalars().all()
        shared_cfgs = sorted({a.config_key for a in acceptances_of_group(db, g)})
        rows.append({
            "defect_id": d.id, "defect_key": d.key,
            "would_deactivate_mappings": [
                {"master_id": mp.master_id, "config_key": mp.config_key,
                 "active": mp.active} for mp in mappings],
            "exclusive_evidence_to_move": [
                {"build_no": db.get(m.Build, a.build_id).build_no,
                 "config_key": a.config_key} for a in own_adoptions],
            "shared_evidence_kept": shared_cfgs,
            "note": "改判将停用其映射并建新内部工作；公共配置验收保留引用，不剪走",
        })
    return {"confirmed_reports": len(rows), "items": rows}


def acceptances_of_group(db: Session, g: m.DefectGroup) -> list[m.ConfigAcceptance]:
    masters = db.execute(select(m.FixMaster).where(
        m.FixMaster.group_id == g.id)).scalars().all()
    if not masters:
        return []
    return list(db.execute(select(m.ConfigAcceptance).where(
        m.ConfigAcceptance.master_id.in_([fm.id for fm in masters]))).scalars().all())


def correction_dict(db: Session, n: m.CorrectionNotice) -> dict:
    return {"id": n.id, "defect_id": n.defect_id,
            "original_message_id": n.original_message_id,
            "body": n.body, "follow_up_task": n.follow_up_task,
            "created_at": n.created_at,
            "created_by": user_ref(db.get(m.User, n.created_by))}
