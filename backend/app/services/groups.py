"""重复缺陷关联与拆分办理（集中式内部修复主项组织）。

角色边界：
- 客服/QA 可依据系统候选**提议**关联组（成员一律 pending）；
- 只有技术负责人（QA）按明确复现/构建/配置证据才能 confirm，
  证据不足时保 undetermined，发现不同根因时 reject，一律留痕；
- 开发者在确认组上建立**一个**内部修复主项（FM-n），成员报告保持隔离的
  子验收（ConfigAcceptance）、配置映射（ReportConfigMapping）与回告；
- 主项绿灯不会一键关闭任何报告：每个客户的关闭只来自其自身配置验收通过 +
  证据明确采用 + 目标机匹配安装。

租户边界：组与主项都是内部对象，报告人（customer 非空）不可见；
跨客户共享只走经批准的去敏摘要，原附件仍逐人授权，不随同组互见。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import clock
from .. import models as m
from .common import log, next_no

INTERNAL_ROLES = ("developer", "qa", "release", "support")
LEAD_ROLES = ("qa",)  # 技术负责人：合组确认/保未定/改判/去敏审批


# --- 候选打分（标题 / 错误码 / 复现片段，只提建议） ----------------------------

def _bigrams(text: str) -> set[str]:
    clean = "".join((text or "").split())
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i:i + 2] for i in range(len(clean) - 1)}


def _jaccard(a: str, b: str) -> float:
    sa, sb = _bigrams(a), _bigrams(b)
    if not sa or not sb:
        return 0.0
    return round(len(sa & sb) / len(sa | sb), 4)


def score_pair(d1: m.Defect, d2: m.Defect) -> dict:
    title_s = _jaccard(d1.title, d2.title)
    repro_s = _jaccard(d1.repro_steps, d2.repro_steps)
    if d1.error_code and d2.error_code:
        error_s = 1.0 if d1.error_code == d2.error_code else 0.0
        error_note = "错误码一致" if error_s else f"错误码不同：{d1.error_code} vs {d2.error_code}"
        overall = round(0.4 * title_s + 0.35 * error_s + 0.25 * repro_s, 4)
    else:
        error_s = 0.0
        missing = [d.key for d in (d1, d2) if not d.error_code]
        error_note = f"错误码缺失（{', '.join(missing)}），该维度不参与定性"
        overall = round(0.6 * title_s + 0.4 * repro_s, 4)
    return {
        "title_score": title_s, "error_code_score": error_s, "repro_score": repro_s,
        "overall_score": overall,
        "match_detail": {
            "title": {"a": d1.title, "b": d2.title, "score": title_s},
            "error_code": {"a": d1.error_code, "b": d2.error_code, "note": error_note},
            "repro": {"a_excerpt": (d1.repro_steps or "")[:80],
                      "b_excerpt": (d2.repro_steps or "")[:80], "score": repro_s},
        },
    }


def suggest_candidates(db: Session, user: m.User, defect: m.Defect) -> list[dict]:
    """对照候选：同产品、排除自己；只返回维度分数与可读对照，不含任何附件内容。"""
    if user.customer is not None:
        raise PermissionError("重复候选对照仅内部角色可用")
    others = db.execute(select(m.Defect).where(
        m.Defect.product_id == defect.product_id,
        m.Defect.id != defect.id).order_by(m.Defect.id)).scalars().all()
    out = []
    for other in others:
        scores = score_pair(defect, other)
        reporter = db.get(m.User, other.reporter_id)
        out.append({
            "defect_id": defect.id, "other_defect_id": other.id,
            "other_key": other.key, "other_title": other.title,
            "other_status": other.status,
            "other_customer": reporter.customer if reporter else None,
            "other_error_code": other.error_code,
            **scores,
            "hint": "仅为候选建议：标题相似不等于同根因，须负责人按复现/构建/配置证据确认",
        })
    out.sort(key=lambda x: x["overall_score"], reverse=True)
    return out


# --- 关联组：提议 / 意见 / 负责人判定 -----------------------------------------

def _assert_internal(user: m.User) -> None:
    if user.customer is not None:
        raise PermissionError("关联组是内部协作对象，报告人不可见/不可操作")


def _assert_lead(user: m.User) -> None:
    if user.role not in LEAD_ROLES:
        raise PermissionError("只有技术负责人（QA）可按证据确认同根因、保未定或改判")


def get_group(db: Session, group_id: int) -> m.DefectGroup:
    g = db.get(m.DefectGroup, group_id)
    if g is None:
        raise LookupError("关联组不存在")
    return g


def active_membership(db: Session, group_id: int, defect_id: int) -> m.GroupMembership | None:
    """当前仍在组内的成员行（pending/confirmed/undetermined/rejected 均算在组，removed 不算）。"""
    return db.execute(select(m.GroupMembership).where(
        m.GroupMembership.group_id == group_id,
        m.GroupMembership.defect_id == defect_id,
        m.GroupMembership.state != "removed"
    )).scalar_one_or_none()


def create_group(db: Session, user: m.User, data) -> m.DefectGroup:
    """客服/QA 提议关联组：成员一律 pending，绝不自动合组。"""
    _assert_internal(user)
    defect_ids = list(dict.fromkeys(data.member_defect_ids))
    if len(defect_ids) < 2:
        raise ValueError("关联组至少需要两份报告")
    defects = [db.get(m.Defect, i) for i in defect_ids]
    if any(d is None for d in defects):
        raise LookupError("存在不存在的报告")
    products = {d.product_id for d in defects}
    if len(products) != 1:
        raise ValueError("仅同一产品的报告可提议关联")
    group = m.DefectGroup(
        group_no=next_no(db, m.DefectGroup, "group_no", "GRP"),
        product_id=defects[0].product_id, title=data.title or defects[0].title,
        state="proposed", owner_id=user.id if user.role in LEAD_ROLES else None,
        created_by=user.id, created_at=clock.now(),
    )
    db.add(group)
    db.flush()
    anchor = defects[0]
    for d in defects:
        db.add(m.GroupMembership(
            group_id=group.id, defect_id=d.id, state="pending",
            version_scope=list(d.affected_versions), config_scope=d.config or "",
        ))
        if d.id != anchor.id:
            scores = score_pair(anchor, d)
            db.add(m.DuplicateCandidate(
                defect_id=anchor.id, other_defect_id=d.id, group_id=group.id,
                created_by=user.id, created_at=clock.now(), **scores,
            ))
    log(db, "group",
        f"{group.group_no} 由 {user.name} 提议，{len(defect_ids)} 份报告全部待负责人判定"
        "（候选只按标题/错误码/复现片段打分，未自动合组）",
        user.id, {"group_id": group.id, "defect_ids": defect_ids})
    db.commit()
    return group


def add_opinion(db: Session, user: m.User, group_id: int, data) -> m.GroupReviewOpinion:
    _assert_internal(user)
    g = get_group(db, group_id)
    if data.opinion not in ("merge", "keep_separate"):
        raise ValueError("opinion 必须是 merge 或 keep_separate")
    if data.defect_id is not None:
        if active_membership(db, g.id, data.defect_id) is None:
            raise LookupError("该报告不在此组内")
    op = m.GroupReviewOpinion(
        group_id=g.id, defect_id=data.defect_id, author_id=user.id,
        opinion=data.opinion, reason=data.reason or "", created_at=clock.now(),
    )
    db.add(op)
    log(db, "group", f"{g.group_no} 收到 {user.name} 的{'合组' if data.opinion == 'merge' else '保未定/拆分'}意见：{op.reason}",
        user.id, {"group_id": g.id, "opinion": op.opinion})
    db.commit()
    return op


def review_membership(db: Session, user: m.User, group_id: int, defect_id: int,
                      verdict: str, note: str) -> m.GroupMembership:
    """负责人判定：confirmed（同根因）/ undetermined（保未定）/ rejected（不同根因）。"""
    _assert_lead(user)
    g = get_group(db, group_id)
    ms = active_membership(db, g.id, defect_id)
    if ms is None:
        raise LookupError("该报告不在此组内（可能已改判迁出）")
    if verdict not in ("confirmed", "undetermined", "rejected"):
        raise ValueError("verdict 必须是 confirmed / undetermined / rejected")
    if verdict == "confirmed" and not note:
        raise ValueError("确认同根因必须写明依据的复现/构建/配置证据")
    defect = db.get(m.Defect, defect_id)
    ms.state = verdict
    ms.decided_by = user.id
    ms.decided_at = clock.now()
    ms.decide_note = note
    ms.version_scope = list(defect.affected_versions)
    ms.config_scope = defect.config or ""
    if verdict == "confirmed":
        g.state = "active"
    log(db, "group",
        f"{g.group_no} 负责人 {user.name} 判定 {defect.key} = {verdict}：{note or '证据不足，保未定'}",
        user.id, {"group_id": g.id, "defect_id": defect_id, "verdict": verdict})
    db.commit()
    return ms


# --- 去敏复现摘要：审批 / 共享披露 / 标记停用 ----------------------------------

def create_summary(db: Session, user: m.User, group_id: int, data) -> m.SanitizedSummary:
    _assert_internal(user)
    g = get_group(db, group_id)
    defect = db.get(m.Defect, data.source_defect_id)
    if defect is None:
        raise LookupError("来源报告不存在")
    if active_membership(db, g.id, defect.id) is None:
        raise ValueError("摘要来源必须是本组报告")
    s = m.SanitizedSummary(
        group_id=g.id, source_defect_id=defect.id, body=data.body,
        state="pending", created_by=user.id, created_at=clock.now(),
    )
    db.add(s)
    log(db, "summary", f"{g.group_no} 新增待审批去敏摘要（来源 {defect.key}），跨客户共享前须负责人审批",
        user.id, {"group_id": g.id, "summary_id": s.id})
    db.commit()
    return s


def approve_summary(db: Session, user: m.User, summary_id: int) -> m.SanitizedSummary:
    _assert_lead(user)
    s = db.get(m.SanitizedSummary, summary_id)
    if s is None:
        raise LookupError("摘要不存在")
    if s.state == "flagged":
        raise PermissionError("该摘要已被标记残留客户标记并停用，不得审批共享")
    s.state = "approved"
    s.approved_by = user.id
    s.approved_at = clock.now()
    log(db, "summary", f"去敏摘要 #{s.id} 经负责人批准可跨客户共享；原附件仍不随组互见",
        user.id, {"summary_id": s.id, "group_id": s.group_id})
    db.commit()
    return s


def disclose_summary(db: Session, user: m.User, summary_id: int,
                     shared_with_customer: str) -> m.SummaryDisclosure:
    _assert_internal(user)
    s = db.get(m.SanitizedSummary, summary_id)
    if s is None:
        raise LookupError("摘要不存在")
    if s.state == "flagged":
        raise PermissionError(
            "该去敏摘要已被标记残留客户标记并停止后续共享；历史披露保留为事实，无法撤回")
    if s.state != "approved":
        raise PermissionError("只能共享已批准去敏的摘要；待定摘要不得共享")
    source = db.get(m.Defect, s.source_defect_id)
    reporter = db.get(m.User, source.reporter_id)
    if reporter.customer == shared_with_customer:
        raise ValueError("共享对象是来源客户自身，无需跨客户披露")
    d = m.SummaryDisclosure(
        summary_id=s.id, group_id=s.group_id,
        shared_with_customer=shared_with_customer, shared_by=user.id,
        created_at=clock.now(),
    )
    db.add(d)
    log(db, "summary",
        f"去敏摘要 #{s.id} 实际披露给 {shared_with_customer}（每次共享落账）",
        user.id, {"summary_id": s.id, "customer": shared_with_customer})
    db.commit()
    return d


def flag_summary(db: Session, user: m.User, summary_id: int, reason: str) -> m.SummaryFlag:
    """发现残留客户标记：停后续共享并记录实际披露；不声称删除能消除对方记忆。"""
    _assert_lead(user)
    if not reason:
        raise ValueError("标记必须写明发现的客户标记与来源")
    s = db.get(m.SanitizedSummary, summary_id)
    if s is None:
        raise LookupError("摘要不存在")
    s.state = "flagged"
    flag = m.SummaryFlag(summary_id=s.id, reason=reason,
                         flagged_by=user.id, created_at=clock.now())
    db.add(flag)
    disclosed = db.execute(select(m.SummaryDisclosure).where(
        m.SummaryDisclosure.summary_id == s.id)).scalars().all()
    log(db, "summary",
        f"去敏摘要 #{s.id} 发现残留客户标记，立即停止后续共享；历史实际披露 "
        f"{[x.shared_with_customer for x in disclosed]} 保留为事实（无法撤回对方已见内容）",
        user.id, {"summary_id": s.id, "disclosed_to": [x.shared_with_customer for x in disclosed]})
    db.commit()
    return flag


# --- 内部修复主项：集中开发 + 隔离子验收 + 配置映射 ----------------------------

def _confirmed_members(db: Session, group_id: int) -> list[m.GroupMembership]:
    return list(db.execute(select(m.GroupMembership).where(
        m.GroupMembership.group_id == group_id,
        m.GroupMembership.state == "confirmed"
    ).order_by(m.GroupMembership.id)).scalars().all())


def create_master(db: Session, user: m.User, data) -> m.FixMaster:
    """开发者在确认组上建立一个内部修复主项，并逐报告建立配置映射。"""
    if user.role != "developer":
        raise PermissionError("内部修复主项由开发者建立")
    g = get_group(db, data.group_id)
    confirmed = _confirmed_members(db, g.id)
    if not confirmed:
        raise PermissionError("组内尚无负责人确认同根因的报告，不能建立修复主项")
    mappings = [mp if isinstance(mp, dict) else mp.model_dump() for mp in data.mappings]
    member_ids = {ms.defect_id for ms in confirmed}
    for mp in mappings:
        if mp["defect_id"] not in member_ids:
            raise PermissionError(f"报告 #{mp['defect_id']} 尚未确认同根因，不能纳入主项映射")
    if {mp["defect_id"] for mp in mappings} != member_ids:
        raise ValueError("每个已确认成员都必须给出配置映射")
    anchor = db.get(m.Defect, data.anchor_defect_id)
    if anchor is None or anchor.id not in member_ids:
        raise ValueError("锚点报告必须是已确认成员")
    master = m.FixMaster(
        master_no=next_no(db, m.FixMaster, "master_no", "FM"),
        group_id=g.id, anchor_defect_id=anchor.id,
        title=data.title or g.title, owner_id=user.id,
        state="open", created_at=clock.now(),
    )
    db.add(master)
    db.flush()
    for mp in mappings:
        db.add(m.ReportConfigMapping(
            master_id=master.id, defect_id=mp["defect_id"],
            config_key=mp["config_key"], active=True, created_at=clock.now(),
        ))
    for key in sorted({mp["config_key"] for mp in mappings}):
        db.add(m.ConfigAcceptance(
            master_id=master.id, config_key=key, state="blocked"))
    log(db, "master",
        f"{master.master_no} 建立于 {g.group_no}：锚点 {anchor.key}，"
        f"{len(mappings)} 份客户报告保持隔离子验收，主项不会一键关闭任何报告",
        user.id, {"master_id": master.id, "group_id": g.id,
                  "mappings": mappings})
    db.commit()
    return master


def _get_master(db: Session, master_id: int) -> m.FixMaster:
    obj = db.get(m.FixMaster, master_id)
    if obj is None:
        raise LookupError("修复主项不存在")
    return obj


def add_mapping(db: Session, user: m.User, master_id: int,
                defect_id: int, config_key: str) -> m.ReportConfigMapping:
    """为已确认成员新增/重新激活配置映射（后补版本重判后恢复协作时使用）。"""
    if user.role not in ("developer", "qa"):
        raise PermissionError("仅开发/QA 可维护配置映射")
    master = _get_master(db, master_id)
    g = get_group(db, master.group_id)
    ms = active_membership(db, g.id, defect_id)
    if ms is None or ms.state != "confirmed":
        raise PermissionError("只能为当前已确认同根因的报告建立映射")
    existing = db.execute(select(m.ReportConfigMapping).where(
        m.ReportConfigMapping.master_id == master.id,
        m.ReportConfigMapping.defect_id == defect_id,
        m.ReportConfigMapping.config_key == config_key,
    )).scalar_one_or_none()
    if existing is not None:
        existing.active = True
        mp = existing
    else:
        mp = m.ReportConfigMapping(master_id=master.id, defect_id=defect_id,
                                   config_key=config_key, active=True,
                                   created_at=clock.now())
        db.add(mp)
    db.flush()
    acc = db.execute(select(m.ConfigAcceptance).where(
        m.ConfigAcceptance.master_id == master.id,
        m.ConfigAcceptance.config_key == config_key,
    )).scalar_one_or_none()
    if acc is None:
        db.add(m.ConfigAcceptance(master_id=master.id, config_key=config_key,
                                  state="blocked"))
    _refresh_master_state(db, master)
    defect = db.get(m.Defect, defect_id)
    log(db, "master",
        f"{master.master_no} 维护映射：{defect.key} → {config_key}（active=True）",
        user.id, {"master_id": master.id, "defect_id": defect_id,
                  "config_key": config_key})
    db.commit()
    return mp


def adopt_evidence(db: Session, user: m.User, data) -> m.EvidenceAdoption:
    """成员报告明确采用某构建/运行在某配置上的证据；不采用即不继承。"""
    if user.role not in ("developer", "qa"):
        raise PermissionError("仅开发/QA 可登记证据采用")
    master = _get_master(db, data.master_id)
    mapping = db.execute(select(m.ReportConfigMapping).where(
        m.ReportConfigMapping.master_id == master.id,
        m.ReportConfigMapping.defect_id == data.defect_id,
        m.ReportConfigMapping.config_key == data.config_key,
        m.ReportConfigMapping.active.is_(True),
    )).scalar_one_or_none()
    if mapping is None:
        raise LookupError("该报告与配置不存在有效映射，不能采用证据")
    build = db.get(m.Build, data.build_id)
    if build is None:
        raise LookupError("构建不存在")
    exists = db.execute(select(m.EvidenceAdoption).where(
        m.EvidenceAdoption.master_id == master.id,
        m.EvidenceAdoption.defect_id == data.defect_id,
        m.EvidenceAdoption.build_id == build.id,
        m.EvidenceAdoption.config_key == data.config_key,
    )).scalar_one_or_none()
    if exists:
        return exists
    adoption = m.EvidenceAdoption(
        master_id=master.id, defect_id=data.defect_id, build_id=build.id,
        run_id=data.run_id, config_key=data.config_key, adopted_by=user.id,
        note=data.note or "明确采用主项构建/QA 证据", created_at=clock.now(),
    )
    db.add(adoption)
    defect = db.get(m.Defect, data.defect_id)
    log(db, "master",
        f"{defect.key} 明确采用 {build.build_no} 在 {data.config_key} 的证据"
        "（采用须逐报告显式登记，不因子验收通过自动继承）",
        user.id, {"master_id": master.id, "defect_id": data.defect_id,
                  "build_id": build.id, "config_key": data.config_key})
    db.commit()
    return adoption


def accept_config(db: Session, user: m.User, data) -> m.ConfigAcceptance:
    """QA 按配置验收：该构建在此配置上有通过的运行证据，且至少一份报告已采用。"""
    if user.role != "qa":
        raise PermissionError("仅 QA 可给出配置验收结论")
    master = _get_master(db, data.master_id)
    acc = db.execute(select(m.ConfigAcceptance).where(
        m.ConfigAcceptance.master_id == master.id,
        m.ConfigAcceptance.config_key == data.config_key,
    )).scalar_one_or_none()
    if acc is None:
        raise LookupError("主项没有该配置的验收项")
    build = db.get(m.Build, data.build_id)
    if build is None:
        raise LookupError("构建不存在")
    run = db.get(m.EnvironmentRun, data.run_id) if data.run_id else None
    if run is not None and run.build_id != build.id:
        raise ValueError("运行与构建不匹配")
    # 证据必须来自该构建本配置的通过结果（不可借用别的构建/配置）
    passed = False
    if run is not None:
        rcr = next((x for x in run.config_results
                    if x.config_key == data.config_key and x.state == "passed"), None)
        passed = rcr is not None
    if not passed:
        raise PermissionError(
            f"构建 {build.build_no} 在 {data.config_key} 上没有同一运行的通过证据，不能验收")
    adopters = db.execute(select(m.EvidenceAdoption).where(
        m.EvidenceAdoption.master_id == master.id,
        m.EvidenceAdoption.build_id == build.id,
        m.EvidenceAdoption.config_key == data.config_key,
    )).scalars().all()
    if not adopters:
        raise PermissionError("尚无任何成员报告明确采用该证据；先登记采用再做配置验收")
    acc.state = "accepted"
    acc.build_id = build.id
    acc.run_id = run.id
    acc.accepted_by = user.id
    acc.accepted_at = clock.now()
    acc.note = data.note or f"{data.config_key} 配置验收通过"
    _refresh_master_state(db, master)
    defect_ids = [a.defect_id for a in adopters]
    log(db, "master",
        f"{master.master_no} 配置 {data.config_key} 验收通过；仅放行映射到该配置且已采用证据的报告 {defect_ids}",
        user.id, {"master_id": master.id, "config": data.config_key,
                  "build_id": build.id, "defect_ids": defect_ids})
    db.commit()
    return acc


def _refresh_master_state(db: Session, master: m.FixMaster) -> None:
    accs = db.execute(select(m.ConfigAcceptance).where(
        m.ConfigAcceptance.master_id == master.id)).scalars().all()
    active_mappings = db.execute(select(m.ReportConfigMapping).where(
        m.ReportConfigMapping.master_id == master.id,
        m.ReportConfigMapping.active.is_(True),
    )).scalars().all()
    needed = {mp.config_key for mp in active_mappings}
    accepted = {a.config_key for a in accs if a.state == "accepted"}
    if not needed:
        master.state = "split"
    elif needed <= accepted:
        master.state = "ready"
    elif accepted:
        master.state = "ready_partial"
    else:
        master.state = "qa_blocked"


def report_install_gate(db: Session, build: m.Build, defect: m.Defect,
                        config_key: str) -> None:
    """成员报告能否凭该构建+配置进入安装关闭：映射有效、配置验收通过、证据已采用。

    不满足即抛 PermissionError——主项在其他配置绿灯不能让本报告跳过阻塞。
    """
    mapping = db.execute(select(m.ReportConfigMapping).join(
        m.FixMaster, m.FixMaster.id == m.ReportConfigMapping.master_id
    ).where(
        m.ReportConfigMapping.defect_id == defect.id,
        m.ReportConfigMapping.config_key == config_key,
        m.ReportConfigMapping.active.is_(True),
    )).scalar_one_or_none()
    if mapping is None:
        return  # 非主项流程（无映射）→ 走单缺陷旧链路
    master = db.get(m.FixMaster, mapping.master_id)
    acc = db.execute(select(m.ConfigAcceptance).where(
        m.ConfigAcceptance.master_id == master.id,
        m.ConfigAcceptance.config_key == config_key,
    )).scalar_one_or_none()
    if acc is None or acc.state != "accepted":
        raise PermissionError(
            f"{defect.key} 的配置 {config_key} 验收仍阻塞：主项在其他配置通过不代表本客户已解决，"
            "禁止登记可关闭该报告的安装/回告")
    adopted = db.execute(select(m.EvidenceAdoption).where(
        m.EvidenceAdoption.master_id == master.id,
        m.EvidenceAdoption.defect_id == defect.id,
        m.EvidenceAdoption.build_id == build.id,
        m.EvidenceAdoption.config_key == config_key,
    )).scalar_one_or_none()
    if adopted is None:
        raise PermissionError(
            f"{defect.key} 尚未明确采用 {build.build_no} 在 {config_key} 的证据，不能据此关闭")


# --- 改判拆分 / 撤回 / 版本范围重判 -------------------------------------------

def rejudge_membership(db: Session, user: m.User, group_id: int, defect_id: int,
                       data) -> dict:
    """负责人有理由改判另因：迁出成员、停用其映射、建新内部工作，公共证据保引用。"""
    _assert_lead(user)
    if not data.reason:
        raise ValueError("改判必须写明新证据与另因理由")
    g = get_group(db, group_id)
    ms = active_membership(db, g.id, defect_id)
    if ms is None:
        raise LookupError("该报告不在此组内")
    defect = db.get(m.Defect, defect_id)

    mappings = db.execute(select(m.ReportConfigMapping).join(
        m.FixMaster, m.FixMaster.id == m.ReportConfigMapping.master_id
    ).where(
        m.ReportConfigMapping.defect_id == defect_id,
        m.ReportConfigMapping.active.is_(True),
        m.FixMaster.group_id == g.id,
    )).scalars().all()
    old_master = db.get(m.FixMaster, mappings[0].master_id) if mappings else None
    old_configs = sorted({mp.config_key for mp in mappings})
    for mp in mappings:
        mp.active = False

    # 成员行改判迁出但保留（不删历史，不伪装从未合组）
    ms.state = "removed"
    ms.remove_reason = data.reason
    ms.removed_by = user.id
    ms.removed_at = clock.now()

    # 公共证据：其他成员仍需使用的配置验收保留引用，只迁出该报告专属责任
    new_master = None
    if old_master is not None:
        new_master = m.FixMaster(
            master_no=next_no(db, m.FixMaster, "master_no", "FM"),
            group_id=g.id, anchor_defect_id=defect.id,
            title=data.new_work_title or f"{defect.key} 改判另因的独立内部工作",
            owner_id=old_master.owner_id, state="open", created_at=clock.now(),
        )
        db.add(new_master)
        db.flush()
        db.add(m.ReportConfigMapping(
            master_id=new_master.id, defect_id=defect.id,
            config_key=old_configs[0] if old_configs else (ms.config_scope or "web-chrome"),
            active=True, created_at=clock.now()))
        db.add(m.ConfigAcceptance(
            master_id=new_master.id,
            config_key=old_configs[0] if old_configs else (ms.config_scope or "web-chrome"),
            state="blocked", note="改判另因：原主项证据不适用，验收从零开始"))
        if old_master is not None:
            _refresh_master_state(db, old_master)

    still_confirmed = _confirmed_members(db, g.id)
    if not still_confirmed:
        g.state = "dissolved"

    log(db, "group",
        f"{g.group_no} 改判：{defect.key} 迁出（理由：{data.reason}）。"
        + (f"新内部工作 {new_master.master_no} 承接专属责任；" if new_master else "")
        + "原组公共构建/QA 证据保留引用，不剪走导致其他客户历史无法解释",
        user.id, {"group_id": g.id, "defect_id": defect_id,
                  "new_master_id": new_master.id if new_master else None,
                  "old_master_id": old_master.id if old_master else None})
    db.commit()
    return {"membership": ms, "new_master": new_master}


def withdraw_report(db: Session, user: m.User, defect: m.Defect, note: str) -> m.Defect:
    """报告人撤回自己的报告：不关闭组内任何其他客户，映射停用但组与主项保留。"""
    if user.role != "reporter" or user.id != defect.reporter_id:
        raise PermissionError("只能由报告人本人撤回自己的报告")
    if defect.status == "CLOSED":
        raise PermissionError("已关闭报告不能撤回")
    defect.status = "WITHDRAWN"
    defect.withdraw_note = note or "报告人撤回"
    for mp in db.execute(select(m.ReportConfigMapping).where(
        m.ReportConfigMapping.defect_id == defect.id,
        m.ReportConfigMapping.active.is_(True),
    )).scalars().all():
        mp.active = False
        master = db.get(m.FixMaster, mp.master_id)
        _refresh_master_state(db, master)
    log(db, "group",
        f"{defect.key} 由报告人撤回；组内其他客户报告与主项不受影响，不联动关闭",
        user.id, {"defect_id": defect.id})
    db.commit()
    return defect


def add_affected_version(db: Session, user: m.User, defect: m.Defect,
                         new_versions: list[str]) -> m.Defect:
    """后补受影响版本：按新范围重新判定，旧组号不自动覆盖未来版本。"""
    if user.customer is not None and user.id != defect.reporter_id:
        raise PermissionError("只能由报告人本人或内部角色补登该报告的受影响版本")
    if defect.status == "WITHDRAWN":
        raise PermissionError("报告已撤回，不能再补登受影响版本")
    added = [v for v in new_versions if v not in defect.affected_versions]
    if not added:
        raise ValueError("没有新的版本号")
    defect.affected_versions = list(defect.affected_versions) + added
    # 若已在某组确认过，打回 pending 重判，并停用映射待重新确认
    rows = db.execute(select(m.GroupMembership).where(
        m.GroupMembership.defect_id == defect.id,
        m.GroupMembership.state != "removed",
    )).scalars().all()
    for ms in rows:
        previous = ms.state
        ms.state = "pending"
        ms.version_scope = list(defect.affected_versions)
        ms.decide_note = (ms.decide_note or "") + \
            f" | 新增受影响版本 {added}：按新范围重新判定同根因与适用证据"
        for mp in db.execute(select(m.ReportConfigMapping).where(
            m.ReportConfigMapping.defect_id == defect.id,
            m.ReportConfigMapping.active.is_(True),
        )).scalars().all():
            mp.active = False
            master = db.get(m.FixMaster, mp.master_id)
            _refresh_master_state(db, master)
        log(db, "group",
            f"{defect.key} 后补版本 {added}，合组判定 {previous}→pending："
            "旧组号不覆盖新版本，须负责人按新范围重判，映射暂停至重判完成",
            user.id, {"defect_id": defect.id, "group_id": ms.group_id})
    db.commit()
    return defect


def add_correction_notice(db: Session, user: m.User, defect: m.Defect,
                          data) -> m.CorrectionNotice:
    """错误回告后只追加更正并建跟进任务；原公开回复保留不删。"""
    if user.role != "support":
        raise PermissionError("更正说明由客服发出")
    if data.original_message_id is not None:
        original = db.get(m.Message, data.original_message_id)
        if original is None or original.defect_id != defect.id or original.kind != "public":
            raise LookupError("原回复不存在或不是本报告的公开回复")
    if not data.body or not data.follow_up_task:
        raise ValueError("更正说明与跟进任务都不能为空")
    notice = m.CorrectionNotice(
        defect_id=defect.id, original_message_id=data.original_message_id,
        body=data.body, follow_up_task=data.follow_up_task,
        created_by=user.id, created_at=clock.now(),
    )
    db.add(notice)
    # 同时追加一条新的公开回复（不删除/不改写原回复）
    msg = m.Message(defect_id=defect.id, author_id=user.id, kind="public",
                    body=f"【更正】{data.body}（跟进任务：{data.follow_up_task}）",
                    created_at=clock.now())
    db.add(msg)
    log(db, "support",
        f"{defect.key} 追加更正说明并建立跟进任务；原回告保留可查，不伪装从未误告",
        user.id, {"defect_id": defect.id, "original_message_id": data.original_message_id})
    db.commit()
    return notice
