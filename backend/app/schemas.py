"""Pydantic 请求/响应模式。"""
from __future__ import annotations

from pydantic import BaseModel, Field
from typing import Any


# --- 认证 -------------------------------------------------------------------

class LoginIn(BaseModel):
    user_name: str


# --- 缺陷 -------------------------------------------------------------------

class DefectCreate(BaseModel):
    product_id: int
    title: str
    affected_versions: list[str]
    config: str = ""
    error_code: str | None = None
    repro_steps: str
    expected_result: str
    actual_result: str


class ReproIn(BaseModel):
    verdict: str  # reproduced | failed_pending_info
    note: str = ""


class MessageIn(BaseModel):
    kind: str  # internal | public
    body: str


class AttachmentIn(BaseModel):
    filename: str
    content: str = ""
    owner_customer: str


class GrantIn(BaseModel):
    attachment_id: int
    user_id: int


# --- 改动与构建 --------------------------------------------------------------

class ChangeIn(BaseModel):
    defect_id: int
    description: str


class BuildIn(BaseModel):
    change_id: int
    # 虚构代码行为：{config_key: {test_input: actual_output}}
    code_edition: dict[str, dict[str, str]] = Field(default_factory=dict)
    config_summary: dict[str, str] = Field(default_factory=dict)


# --- 支持配置修订 -------------------------------------------------------------

class SupportConfigIn(BaseModel):
    product_id: int
    config_keys: list[str]
    reason: str = ""


# --- QA 测试用例 --------------------------------------------------------------

class TestCaseIn(BaseModel):
    defect_id: int
    title: str
    config_key: str
    test_input: str
    expected_output: str
    steps: list[dict[str, Any]] = Field(default_factory=list)


class TestCaseEdit(BaseModel):
    test_input: str | None = None
    expected_output: str | None = None
    steps: list[dict[str, Any]] | None = None
    edit_reason: str = ""


# --- 运行与演示注入 -----------------------------------------------------------

class RunCreate(BaseModel):
    build_id: int
    delay_minutes: int = 0
    contamination_config: str | None = None
    timeout_config: str | None = None


class TimeoutResolveIn(BaseModel):
    result_id: int
    verdict: str  # passed | failed
    note: str = ""


# --- 候选批准与安装 -----------------------------------------------------------

class ApproveIn(BaseModel):
    note: str = ""
    # 按配置范围批准（集中式主项）；为空=全必验配置的整构建批准（旧链路）
    scope_configs: list[str] | None = None


class InstallIn(BaseModel):
    build_id: int
    target_customer: str
    target_version: str
    requested_config: str
    # 本次安装回证的成员报告；为空时回证构建挂靠的锚点报告
    defect_id: int | None = None
    # 模拟目标机实际回传（允许故意装错以演示 mismatch）
    returned_build_no: str | None = None
    returned_config: str | None = None
    force_fail: bool = False


class ClockTickIn(BaseModel):
    minutes: int = 1


# --- 重复缺陷关联与拆分 --------------------------------------------------------

class GroupCreateIn(BaseModel):
    title: str = ""
    member_defect_ids: list[int]


class GroupOpinionIn(BaseModel):
    defect_id: int | None = None
    opinion: str  # merge | keep_separate
    reason: str = ""


class GroupReviewIn(BaseModel):
    verdict: str  # confirmed | undetermined | rejected
    note: str = ""


class SummaryCreateIn(BaseModel):
    source_defect_id: int
    body: str


class SummaryDiscloseIn(BaseModel):
    shared_with_customer: str


class SummaryFlagIn(BaseModel):
    reason: str


class MasterMappingItem(BaseModel):
    defect_id: int
    config_key: str


class MasterCreateIn(BaseModel):
    group_id: int
    anchor_defect_id: int
    title: str = ""
    mappings: list[MasterMappingItem]


class MasterMappingIn(BaseModel):
    defect_id: int
    config_key: str


class EvidenceAdoptIn(BaseModel):
    master_id: int
    defect_id: int
    build_id: int
    run_id: int | None = None
    config_key: str
    note: str = ""


class ConfigAcceptIn(BaseModel):
    master_id: int
    build_id: int
    run_id: int | None = None
    config_key: str
    note: str = ""


class RejudgeIn(BaseModel):
    reason: str
    new_work_title: str = ""


class WithdrawIn(BaseModel):
    note: str = ""


class NewVersionsIn(BaseModel):
    versions: list[str]


class CorrectionIn(BaseModel):
    original_message_id: int | None = None
    body: str
    follow_up_task: str
