"""领域模型。

设计原则：
- 构建、测试结果、安装事实都是**只增不可变**的证据；状态变化通过新行 + 事件日志表达。
- 不保存任何“缺陷已解决”布尔标签；缺陷是否可放行完全由当前有效证据推导。
- 支持配置集合按生效时间版本化，构建快照其创建时的必验集合，二者不一致即阻断批准。
"""
from __future__ import annotations

from sqlalchemy import (
    Integer, String, Text, ForeignKey, Boolean, JSON, Index, UniqueConstraint
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from datetime import datetime, timezone

from .db import Base


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


# --- 角色与组织 -------------------------------------------------------------

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(128))
    # reporter | developer | qa | release | support
    role: Mapped[str] = mapped_column(String(32))
    customer: Mapped[str | None] = mapped_column(String(128), nullable=True)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    current_version: Mapped[str] = mapped_column(String(32))


class ProductConfig(Base):
    """产品的支持配置目录（如 Chrome/Win、Safari/macOS、移动端）。"""
    __tablename__ = "product_configs"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (UniqueConstraint("product_id", "key"),)


class SupportConfigRevision(Base):
    """支持配置集合的版本化修订；current = effective_from 最大的一行。"""
    __tablename__ = "support_config_revisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    effective_from: Mapped[int] = mapped_column(Integer)  # 模拟分钟
    config_keys: Mapped[list] = mapped_column(JSON, default=list)
    reason: Mapped[str] = mapped_column(Text, default="")
    changed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


# --- 缺陷报告 ---------------------------------------------------------------

class Defect(Base):
    __tablename__ = "defects"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(16), unique=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    title: Mapped[str] = mapped_column(String(256))
    affected_versions: Mapped[list] = mapped_column(JSON, default=list)
    reporter_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    config: Mapped[str] = mapped_column(Text, default="")
    # 结构化错误码：重复候选的对照维度之一（标题相似不等于同根因）
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    repro_steps: Mapped[str] = mapped_column(Text)
    expected_result: Mapped[str] = mapped_column(Text)
    actual_result: Mapped[str] = mapped_column(Text)
    # OPEN | NEED_INFO | REPRODUCED | IN_FIX | QA_REJECTED | CANDIDATE_APPROVED |
    # PARTIALLY_CLOSED | CLOSED | WITHDRAWN
    status: Mapped[str] = mapped_column(String(32), default="OPEN")
    created_at: Mapped[int] = mapped_column(Integer)  # 模拟分钟
    closed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    close_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    withdraw_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class DefectClosure(Base):
    """一次经安装事实证实的版本范围关闭。只覆盖 [version_from, version_to]。"""
    __tablename__ = "defect_closures"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    version_from: Mapped[str] = mapped_column(String(32))
    version_to: Mapped[str] = mapped_column(String(32))
    installation_id: Mapped[int] = mapped_column(ForeignKey("installations.id"))
    created_at: Mapped[int] = mapped_column(Integer)


class ReproAttempt(Base):
    __tablename__ = "repro_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    triager_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # reproduced | failed_pending_info
    verdict: Mapped[str] = mapped_column(String(32))
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[int] = mapped_column(Integer)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # internal = 内部技术讨论（报告人不可见）；public = 对报告人公开回复
    kind: Mapped[str] = mapped_column(String(16))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(Integer)


class Attachment(Base):
    __tablename__ = "attachments"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    filename: Mapped[str] = mapped_column(String(256))
    content: Mapped[str] = mapped_column(Text, default="")
    owner_customer: Mapped[str] = mapped_column(String(128))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)


class AttachmentGrant(Base):
    """跨客户附件仅对获授权处理人可见。"""
    __tablename__ = "attachment_grants"
    id: Mapped[int] = mapped_column(primary_key=True)
    attachment_id: Mapped[int] = mapped_column(ForeignKey("attachments.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    granted_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("attachment_id", "user_id"),)


# --- 修复改动与不可变构建 ----------------------------------------------------

class Change(Base):
    __tablename__ = "changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    change_no: Mapped[str] = mapped_column(String(16), unique=True)  # CHG-n
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    developer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    description: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(Integer)


class Build(Base):
    __tablename__ = "builds"
    id: Mapped[int] = mapped_column(primary_key=True)
    build_no: Mapped[str] = mapped_column(String(16), unique=True)  # B-n
    change_id: Mapped[int] = mapped_column(ForeignKey("changes.id"))
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    developer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # 不可变快照：必验配置集合 + 虚构组件版本摘要
    required_configs: Mapped[list] = mapped_column(JSON, default=list)
    config_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    # 代码行为清单（虚构二进制）：{config_key: {input: output}}
    code_edition: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[int] = mapped_column(Integer)
    # none | approved | rejected
    candidate_state: Mapped[str] = mapped_column(String(16), default="none")
    candidate_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 集中式主项场景：按配置范围批准。null = 全部必验配置（单缺陷旧链路语义不变）
    scope_configs: Mapped[list | None] = mapped_column(JSON, nullable=True)


# --- QA 测试用例（可执行虚构步骤） -------------------------------------------

class TestCase(Base):
    __tablename__ = "test_cases"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(256))
    config_key: Mapped[str] = mapped_column(String(64))
    test_input: Mapped[str] = mapped_column(Text)
    expected_output: Mapped[str] = mapped_column(Text)
    # 可执行 DSL：[{"op":"prepare"|"send_input"|"invoke"|"read", ...}]
    steps: Mapped[list] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    edited_from_id: Mapped[int | None] = mapped_column(ForeignKey("test_cases.id"), nullable=True)
    edit_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[int] = mapped_column(Integer)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


# --- 环境槽位与执行（共享环境串行协议） ---------------------------------------

class EnvironmentSlot(Base):
    __tablename__ = "environment_slots"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(32), unique=True)
    # free | occupied
    state: Mapped[str] = mapped_column(String(16), default="free")
    run_id: Mapped[int | None] = mapped_column(ForeignKey("environment_runs.id"), nullable=True)
    data_domain: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occupied_since: Mapped[int | None] = mapped_column(Integer, nullable=True)


class EnvironmentRun(Base):
    """一个候选构建独占一个槽位、内部逐配置串行的一次运行。"""
    __tablename__ = "environment_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_no: Mapped[str] = mapped_column(String(16), unique=True)  # RUN-n
    build_id: Mapped[int] = mapped_column(ForeignKey("builds.id"))
    slot_id: Mapped[int | None] = mapped_column(ForeignKey("environment_slots.id"), nullable=True)
    data_domain: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # queued | running | passed | failed | timeout_pending | isolation_failed
    state: Mapped[str] = mapped_column(String(32), default="queued")
    created_at: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    finished_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    queued_note: Mapped[str] = mapped_column(Text, default="")
    # 演示注入：迟回分钟数 / 下一配置清场污染 / 超时配置
    delay_minutes: Mapped[int] = mapped_column(Integer, default=0)
    contamination_config: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timeout_config: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 该运行独占数据域内的“实时”环境记录（可变）；证据快照落在各 RunConfigResult
    live_records: Mapped[list] = mapped_column(JSON, default=list)

    config_results: Mapped[list["RunConfigResult"]] = relationship(
        back_populates="run", order_by="RunConfigResult.seq")


class RunConfigResult(Base):
    __tablename__ = "run_config_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("environment_runs.id"))
    config_key: Mapped[str] = mapped_column(String(64))
    seq: Mapped[int] = mapped_column(Integer)  # 串行序号，从 0 开始
    # pending | clearing_installing | testing | passed | failed |
    # timeout_pending | isolation_failed
    state: Mapped[str] = mapped_column(String(32), default="pending")
    phase_entered_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    install_clear_minutes: Mapped[int] = mapped_column(Integer, default=2)
    test_minutes: Mapped[int] = mapped_column(Integer, default=4)
    test_case_id: Mapped[int | None] = mapped_column(ForeignKey("test_cases.id"), nullable=True)
    # 本环境本配置留下的记录（含数据域标记）
    records: Mapped[list] = mapped_column(JSON, default=list)
    actual_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    isolation_check: Mapped[dict] = mapped_column(JSON, default=dict)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolved_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    __table_args__ = (UniqueConstraint("run_id", "config_key"),)

    run: Mapped["EnvironmentRun"] = relationship(back_populates="config_results")


# --- 模拟安装 ---------------------------------------------------------------

class Installation(Base):
    __tablename__ = "installations"
    id: Mapped[int] = mapped_column(primary_key=True)
    install_no: Mapped[str] = mapped_column(String(16), unique=True)  # INST-n
    build_id: Mapped[int] = mapped_column(ForeignKey("builds.id"))
    target_customer: Mapped[str] = mapped_column(String(128))
    target_version: Mapped[str] = mapped_column(String(32))
    requested_config: Mapped[str] = mapped_column(String(64))
    # 模拟目标机回传的“真实”构建号与配置
    returned_build_no: Mapped[str | None] = mapped_column(String(16), nullable=True)
    returned_config: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # pending | success | mismatch | failed
    state: Mapped[str] = mapped_column(String(32), default="pending")
    matched: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[int] = mapped_column(Integer)


# --- 全局事件日志（历史解释） -------------------------------------------------

class EventLog(Base):
    __tablename__ = "event_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[int] = mapped_column(Integer)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    category: Mapped[str] = mapped_column(String(48))
    message: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)


# --- 重复缺陷关联与拆分（集中式内部修复主项组织） ------------------------------
#
# 边界原则：
# - 组（DefectGroup）只持有**关联关系与判定留痕**；客户报告、公开回复、附件、
#   受影响版本、安装关闭事实仍各自挂在 Defect 上，绝不因同组而合并。
# - 候选（DuplicateCandidate）只是机器/客服依据标题、错误码、复现片段给出的
#   **建议与对照**，不产生任何关联生效；只有技术负责人按明确复现/构建/配置
#   证据确认（GroupMembership.confirmed）才算同根因，也可一直保未定。
# - 跨客户共享只允许使用经批准去敏的复现摘要（SanitizedSummary）；原附件不随
#   同组自动互见，仍走逐人 AttachmentGrant。

class DefectGroup(Base):
    """同根因缺陷关联组。只表达内部协作关系，不吞并成员报告。"""
    __tablename__ = "defect_groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    group_no: Mapped[str] = mapped_column(String(16), unique=True)  # GRP-n
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    title: Mapped[str] = mapped_column(String(256))
    # proposed = 仅候选/未定成员；active = 至少一个确认同根因；
    # dissolved = 全部确认成员改判迁出（历史组保留解释）
    state: Mapped[str] = mapped_column(String(24), default="proposed")
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)


class GroupMembership(Base):
    """报告 ↔ 组 的关联行；判定与版本范围都留痕，可改判迁出但不删行。"""
    __tablename__ = "group_memberships"
    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("defect_groups.id"))
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    # pending = 候选待负责人判定；confirmed = 确认同根因；
    # undetermined = 负责人保未定（证据不足，不否也不合）；
    # rejected = 明确不同根因（同文不同因）；removed = 改判另因迁出
    state: Mapped[str] = mapped_column(String(24), default="pending")
    # 确认/改判时冻结的受影响版本与配置快照；后补版本要按新范围重判
    version_scope: Mapped[list] = mapped_column(JSON, default=list)
    config_scope: Mapped[str] = mapped_column(Text, default="")
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decide_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 改判迁出时填写理由；原关联行保留（不伪装从未合组）
    remove_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    removed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    removed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    __table_args__ = (UniqueConstraint("group_id", "defect_id"),)


class DuplicateCandidate(Base):
    """标题/错误码/复现片段的机器对照候选；只建议，不定性。"""
    __tablename__ = "duplicate_candidates"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    other_defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    group_id: Mapped[int | None] = mapped_column(ForeignKey("defect_groups.id"), nullable=True)
    title_score: Mapped[float] = mapped_column(default=0.0)
    error_code_score: Mapped[float] = mapped_column(default=0.0)
    repro_score: Mapped[float] = mapped_column(default=0.0)
    overall_score: Mapped[float] = mapped_column(default=0.0)
    # 各维度的可读对照（命中的词/片段），供客服与负责人核对，不暴露他方私密附件
    match_detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("defect_id", "other_defect_id", "group_id"),)


class GroupReviewOpinion(Base):
    """两个内部处理人可给出相反合组意见；负责人判定前全部留痕可查。"""
    __tablename__ = "group_review_opinions"
    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("defect_groups.id"))
    defect_id: Mapped[int | None] = mapped_column(ForeignKey("defects.id"), nullable=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # merge = 建议同根因合组；keep_separate = 建议保未定/拆分
    opinion: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[int] = mapped_column(Integer)


class SanitizedSummary(Base):
    """跨客户共享唯一载体：经负责人批准去敏的复现摘要。"""
    __tablename__ = "sanitized_summaries"
    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("defect_groups.id"))
    source_defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    body: Mapped[str] = mapped_column(Text)
    # pending = 待审批去敏；approved = 可跨客户共享；
    # flagged = 事后发现残留客户标记，停止后续共享
    state: Mapped[str] = mapped_column(String(16), default="pending")
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)


class SummaryDisclosure(Base):
    """去敏摘要的每次实际共享都落账；发现标记后如实记录已披露范围。"""
    __tablename__ = "summary_disclosures"
    id: Mapped[int] = mapped_column(primary_key=True)
    summary_id: Mapped[int] = mapped_column(ForeignKey("sanitized_summaries.id"))
    group_id: Mapped[int] = mapped_column(ForeignKey("defect_groups.id"))
    shared_with_customer: Mapped[str] = mapped_column(String(128))
    shared_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)


class SummaryFlag(Base):
    """去敏摘要事后发现残留客户标记：停后续共享并记录实际披露，不声称能删除记忆。"""
    __tablename__ = "summary_flags"
    id: Mapped[int] = mapped_column(primary_key=True)
    summary_id: Mapped[int] = mapped_column(ForeignKey("sanitized_summaries.id"))
    reason: Mapped[str] = mapped_column(Text)
    flagged_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)


class FixMaster(Base):
    """内部修复主项：集中开发一处，成员报告保持隔离的子验收与回告。

    主项挂靠一个锚点报告（anchor_defect_id），复用该报告下的 Change/Build/
    QA Run 不可变证据链；主项绿灯不会一键关闭任何成员报告。
    """
    __tablename__ = "fix_masters"
    id: Mapped[int] = mapped_column(primary_key=True)
    master_no: Mapped[str] = mapped_column(String(16), unique=True)  # FM-n
    group_id: Mapped[int] = mapped_column(ForeignKey("defect_groups.id"))
    anchor_defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    title: Mapped[str] = mapped_column(String(256))
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # open | in_fix | qa_blocked | ready_partial | ready | split
    state: Mapped[str] = mapped_column(String(24), default="open")
    created_at: Mapped[int] = mapped_column(Integer)


class ConfigAcceptance(Base):
    """主项的按配置验收：每个支持配置一条，独立阻塞/放行（2 个配置验收）。"""
    __tablename__ = "config_acceptances"
    id: Mapped[int] = mapped_column(primary_key=True)
    master_id: Mapped[int] = mapped_column(ForeignKey("fix_masters.id"))
    config_key: Mapped[str] = mapped_column(String(64))
    # blocked | accepted
    state: Mapped[str] = mapped_column(String(16), default="blocked")
    build_id: Mapped[int | None] = mapped_column(ForeignKey("builds.id"), nullable=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("environment_runs.id"), nullable=True)
    accepted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    accepted_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    __table_args__ = (UniqueConstraint("master_id", "config_key"),)


class ReportConfigMapping(Base):
    """成员报告 → 主项配置验收的映射（配置映射），决定该报告能否进入安装/回告。"""
    __tablename__ = "report_config_mappings"
    id: Mapped[int] = mapped_column(primary_key=True)
    master_id: Mapped[int] = mapped_column(ForeignKey("fix_masters.id"))
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    config_key: Mapped[str] = mapped_column(String(64))
    # 改判迁出时置 inactive；行保留以解释历史采用关系
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("master_id", "defect_id", "config_key"),)


class EvidenceAdoption(Base):
    """同一构建/QA 证据被某成员报告明确采用的记录（多处采用须显式，不自动继承）。"""
    __tablename__ = "evidence_adoptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    master_id: Mapped[int] = mapped_column(ForeignKey("fix_masters.id"))
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    build_id: Mapped[int] = mapped_column(ForeignKey("builds.id"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("environment_runs.id"), nullable=True)
    config_key: Mapped[str] = mapped_column(String(64))
    adopted_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[int] = mapped_column(Integer)


class CorrectionNotice(Base):
    """错误回告的追加更正：不删除原回复，另发更正并建跟进任务。"""
    __tablename__ = "correction_notices"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    original_message_id: Mapped[int | None] = mapped_column(ForeignKey("messages.id"), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    follow_up_task: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)
