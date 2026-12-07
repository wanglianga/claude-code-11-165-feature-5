"""候选批准、模拟安装、版本范围关闭与客服回告门禁。"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import clock
from .. import models as m
from .common import log, next_no, current_support_revision
from .builds import build_qa_summary
from . import groups as svc_groups


def approve_candidate(db: Session, user: m.User, build_id: int, note: str,
                      scope_configs: list[str] | None = None) -> m.Build:
    """全部必验项对**同一构建**通过、且支持配置集合未在批准前变化，发布员才可批准。

    scope_configs 非空时为**按配置范围批准**（集中式主项：配置 1 绿灯不流到
    配置 2）：只要求范围内配置在本构建通过，并在构建上冻结批准范围；
    不产生“整构建全配置通过”的语义。
    """
    if user.role != "release":
        raise PermissionError("只有发布员可以批准修复候选")
    build = db.get(m.Build, build_id)
    if build is None:
        raise LookupError("构建不存在")
    if build.candidate_state == "approved":
        raise ValueError("该构建已批准，不可重复批准")

    summary = build_qa_summary(db, build)

    if scope_configs:
        scope = list(dict.fromkeys(scope_configs))
        unknown = [k for k in scope if k not in build.required_configs]
        if unknown:
            raise ValueError(f"批准范围含构建快照外配置：{unknown}")
        blocking = [k for k in scope
                    if summary["per_config"].get(k, {}).get("state") != "passed"]
        if blocking:
            raise PermissionError(
                f"按范围批准被拒：配置 {blocking} 在 {build.build_no} 上没有同构建通过证据；"
                "未通过配置保持阻塞，不能借其他配置的绿灯放行")
        build.candidate_state = "approved"
        build.scope_configs = scope
        build.candidate_note = note or f"按配置范围批准：{scope}（其余配置未放行）"
        build.approved_at = clock.now()
        log(db, "release",
            f"{build.build_no} 按范围 {scope} 批准：仅这些配置可用于成员报告安装，"
            "范围外配置（及其客户）保持阻塞，主项绿灯不会一键关全部",
            user.id, {"build_id": build.id, "scope": scope})
        db.commit()
        return build

    if not summary["all_passed"]:
        raise PermissionError(
            "存在未通过/缺失/待查的必验配置，不能批准："
            f"阻塞配置 {summary['blocking_configs']}，缺失 {summary['missing_configs']}")

    # 批准前支持配置变化：构建快照必须与当前有效集合完全一致
    product_id = db.get(m.Defect, build.defect_id).product_id
    rev = current_support_revision(db, product_id)
    if list(rev.config_keys) != list(build.required_configs):
        raise PermissionError(
            "支持配置集合在批准前发生变化：构建快照 "
            f"{build.required_configs} ≠ 当前有效 {rev.config_keys}；"
            "旧构建不得放行，需按新集合重新出构建并全量复验")

    build.candidate_state = "approved"
    build.candidate_note = note or "全部必验配置对同一构建通过，批准为候选"
    build.approved_at = clock.now()
    build.scope_configs = list(build.required_configs)
    defect = db.get(m.Defect, build.defect_id)
    defect.status = "CANDIDATE_APPROVED"
    log(db, "release",
        f"{build.build_no} 批准为修复候选（证据全部来自本构建，未借用其他构建的 QA 结果）",
        user.id, {"build_id": build.id, "defect_id": defect.id})
    db.commit()
    return build


def simulate_install(db: Session, user: m.User, data) -> m.Installation:
    """模拟目标机安装，回传真实构建号与配置；不操作任何真实机器/仓库。

    defect_id 指定本次安装要回证的**成员报告**（集中式主项下每个客户各自登记）。
    未指定时回证构建挂靠的锚点报告（兼容单缺陷旧链路）。无论哪条链路，
    关闭前都过 report_install_gate：配置验收未通过/证据未采用一律拒绝。
    """
    if user.role != "release":
        raise PermissionError("只有发布员可以登记目标安装")
    build = db.get(m.Build, data.build_id)
    if build is None:
        raise LookupError("构建不存在")
    if build.candidate_state != "approved":
        raise PermissionError("只能安装已批准候选；未批准构建不得部署")

    target_defect = (db.get(m.Defect, data.defect_id)
                     if getattr(data, "defect_id", None)
                     else db.get(m.Defect, build.defect_id))
    if target_defect is None:
        raise LookupError("安装回证的目标报告不存在")
    # 先过主项门禁：该报告在此配置上的验收必须已通过且证据已被明确采用
    # （配置 2 未验收时，客户 C 在此即被拦下，而不是被泛化的范围提示挡回）
    svc_groups.report_install_gate(db, build, target_defect, data.requested_config)
    if build.scope_configs is not None and data.requested_config not in build.scope_configs:
        raise PermissionError(
            f"{build.build_no} 仅按范围 {build.scope_configs} 批准；"
            f"配置 {data.requested_config} 不在放行范围，不能据此安装回证")

    inst = m.Installation(
        install_no=next_no(db, m.Installation, "install_no", "INST"),
        build_id=build.id, target_customer=data.target_customer,
        target_version=data.target_version, requested_config=data.requested_config,
        created_at=clock.now(),
    )
    if data.force_fail:
        inst.state = "failed"
        inst.note = "模拟目标机报告安装失败（目标返回失败状态）"
    else:
        # 目标机“真实”回传：默认与请求一致；传入不同值即演示装错目标
        inst.returned_build_no = data.returned_build_no or build.build_no
        inst.returned_config = data.returned_config or data.requested_config
        ok_build = inst.returned_build_no == build.build_no
        ok_config = inst.returned_config == data.requested_config
        inst.matched = ok_build and ok_config
        if inst.matched:
            inst.state = "success"
            inst.note = "安装成功且回传构建号/配置与批准候选匹配"
        else:
            inst.state = "mismatch"
            inst.note = (
                f"安装回传不匹配：期望 {build.build_no}/{data.requested_config}，"
                f"实际 {inst.returned_build_no}/{inst.returned_config}；"
                "不得据此关闭任何报告")
    db.add(inst)
    db.flush()

    if inst.state == "success" and inst.matched:
        _apply_version_closure(db, build, inst, target_defect)
    log(db, "install",
        f"{inst.install_no} 目标 {data.target_customer}@{data.target_version} "
        f"状态 {inst.state}（匹配={inst.matched}，回证报告 {target_defect.key}）",
        user.id, {"installation_id": inst.id, "matched": inst.matched,
                  "defect_id": target_defect.id})
    db.commit()
    return inst


def _apply_version_closure(db: Session, build: m.Build, inst: m.Installation,
                           defect: m.Defect) -> None:
    """只关闭安装覆盖到的目标版本；其他旧版本继续显示为受影响。"""
    closure = m.DefectClosure(
        defect_id=defect.id, version_from=inst.target_version,
        version_to=inst.target_version, installation_id=inst.id,
        created_at=clock.now(),
    )
    db.add(closure)
    remaining = [v for v in defect.affected_versions if v != inst.target_version]
    defect.affected_versions = remaining
    if remaining:
        defect.status = "PARTIALLY_CLOSED"
        defect.close_note = (
            f"版本 {inst.target_version} 经 {inst.install_no} 证实修复并关闭；"
            f"仍受影响版本：{remaining}（不能一处安装当作所有客户都已更新）")
        log(db, "closure", f"{defect.key} 仅关闭版本 {inst.target_version}，剩余 {remaining}",
            None, {"defect_id": defect.id, "installation_id": inst.id})
    else:
        defect.status = "CLOSED"
        defect.closed_at = clock.now()
        defect.close_note = f"全部受影响版本均已有匹配安装；最后关闭由 {inst.install_no} 证实"
        log(db, "closure", f"{defect.key} 全部版本关闭", None,
            {"defect_id": defect.id, "installation_id": inst.id})


def coverage_for_support(db: Session, defect: m.Defect) -> list[dict]:
    """客服回告前的事实覆盖视图：每个受影响版本是否已有匹配安装。"""
    closures = db.execute(select(m.DefectClosure).where(
        m.DefectClosure.defect_id == defect.id)).scalars().all()
    covered = {c.version_to for c in closures}
    return [
        {"version": v, "covered": v in covered,
         "installation_id": next((c.installation_id for c in closures
                                  if c.version_to == v), None)}
        for v in defect.affected_versions
    ]


def support_close_attempt(db: Session, user: m.User, defect: m.Defect,
                          version: str) -> dict:
    """客服试图提前关报告：没有匹配安装事实必须被拒绝。"""
    if user.role != "support":
        raise PermissionError("该操作由客服角色触发")
    closures = db.execute(select(m.DefectClosure).where(
        m.DefectClosure.defect_id == defect.id,
        m.DefectClosure.version_to == version)).scalars().all()
    if not closures:
        raise PermissionError(
            f"版本 {version} 尚无匹配的成功安装事实：开发者点了“已修复”或 QA 通过"
            "都不等于用户版本已修好，禁止提前关闭或对外回告")
    log(db, "support",
        f"客服 {user.name} 依据安装事实 {[c.installation_id for c in closures]} "
        f"可就版本 {version} 对外回告",
        user.id, {"defect_id": defect.id, "version": version})
    db.commit()
    return {"version": version, "allowed": True,
            "installation_ids": [c.installation_id for c in closures]}
