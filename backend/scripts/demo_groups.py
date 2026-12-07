"""重复缺陷关联与拆分端到端演示（集中式内部修复主项组织，通过真实 HTTP 驱动）。

用法（独立演示库 + 慢节拍）：
  APP_DB_PATH=/workspace/165/data/demo-groups.db APP_TICK_SECONDS=1000000 \
    python -m uvicorn app.main:app --port 8000
  python scripts/demo_groups.py

主线：三客户“点保存没反应”
  A(Acme)/B(Globex) 配置 web-chrome、C(Initech) 配置 web-safari，内部核同根因；
  另有 D 同文但错误码不同（权限路径）。演示候选只建议、负责人按证据确认/保未定、
  去敏摘要审批与披露、附件跨租户隔离、一个主项+两个配置验收+三报告映射、
  构建只过配置1 时 A/B 可装而 C 必须阻塞、C 改判另因迁出并建新内部工作、
  错误回告只追加更正、撤回不联动关闭。
"""
from __future__ import annotations

import sys
import time

import os

import httpx

BASE = os.environ.get("APP_BASE", "http://127.0.0.1:8000")
CONFIGS = ["web-chrome", "web-safari", "mobile-ios"]


class Client:
    def __init__(self, name: str):
        self.name = name
        self.h = {"X-User-Name": name}

    def call(self, method: str, path: str, **kw):
        r = httpx.request(method, BASE + path, headers=self.h, timeout=20, **kw)
        if r.status_code >= 400:
            raise AssertionError(f"{self.name} {method} {path} -> {r.status_code} {r.text}")
        return r.json()

    def get(self, p): return self.call("GET", p)
    def post(self, p, body=None): return self.call("POST", p, json=body or {})


def must_4xx(c: Client, method: str, path: str, body, needle: str):
    r = httpx.request(method, BASE + path, headers=c.h, json=body, timeout=20)
    assert r.status_code in (400, 403, 404), f"期望 4xx，实际 {r.status_code}: {r.text}"
    assert needle in r.text, f"错误信息未包含「{needle}」：{r.text}"
    print(f"    ✓ 被拒({r.status_code})：{r.json()['detail'][:70]}")


def tick(c: Client, minutes: int):
    return c.post("/api/clock/tick", {"minutes": minutes})["sim_minute"]


def section(t: str):
    print("\n" + "=" * 72 + f"\n{t}\n" + "=" * 72)


def report(c: Client, user, *, error_code, config, title="点击保存按钮没有反应",
           repro="1.打开编辑页 2.修改内容 3.点击保存", actual="点击保存无任何反应"):
    return c.post("/api/defects", {
        "product_id": 1, "title": title, "affected_versions": ["2.4.0"],
        "config": config, "error_code": error_code,
        "repro_steps": repro, "expected_result": "提示保存成功",
        "actual_result": actual})


def main() -> None:
    alice, bob, carol = Client("alice"), Client("bob"), Client("carol")
    devlin, devra, quinn, rita, sam = (
        Client("devlin"), Client("devra"), Client("quinn"), Client("rita"), Client("sam"))

    section("1. 三客户报“点保存没反应”；D 同文但错误码是权限路径")
    a = report(alice, "alice", error_code="E-503-SAVE", config="web-chrome 桌面")
    b = report(bob, "bob", error_code="E-503-SAVE", config="web-chrome 桌面")
    c = report(carol, "carol", error_code="E-503-SAVE", config="web-safari 桌面")
    d = report(alice, "alice", error_code="E-PERM-DENIED",
               config="web-safari 桌面",
               repro="1.无写权限账号登录 2.编辑 3.点保存", actual="静默失败无反应")
    print(f"    A={a['key']}(Acme/chrome) B={b['key']}(Globex/chrome) "
          f"C={c['key']}(Initech/safari) D={d['key']}(权限路径)")

    section("2. 客服候选对照：标题都相似，但错误码维度把 D 区分开（仅建议）")
    cand = sam.get(f"/api/defects/{a['id']}/duplicate-candidates")
    for row in cand:
        print(f"    对照 {row['other_key']} 标题分={row['title_score']} "
              f"错误码分={row['error_code_score']} 综合={row['overall_score']} "
              f"客户={row['other_customer']}")
    d_row = next(x for x in cand if x["other_defect_id"] == d["id"])
    assert d_row["error_code_score"] == 0.0
    # 报告人看不到候选对照
    must_4xx(alice, "GET", f"/api/defects/{a['id']}/duplicate-candidates", None, "内部角色")

    section("3. 提议 A/B/C 关联组；两个处理人相反意见，负责人按证据确认")
    g = sam.post("/api/groups", {"title": "保存无反应合并排查",
                                 "member_defect_ids": [a["id"], b["id"], c["id"]]})
    gid = g["id"]
    assert all(m["membership_state"] == "pending" for m in g["memberships"])
    # 客服无权确认
    must_4xx(sam, "POST", f"/api/groups/{gid}/members/{b['id']}/review",
             {"verdict": "confirmed", "note": "标题一样"}, "技术负责人")
    devlin.post(f"/api/groups/{gid}/opinions",
                {"defect_id": b["id"], "opinion": "merge", "reason": "日志栈一致，建议合组"})
    devra.post(f"/api/groups/{gid}/opinions",
               {"defect_id": b["id"], "opinion": "keep_separate",
                "reason": "补丁级别不同，先保未定"})
    for did, note in (
        (a["id"], "复现稳定：保存通道 503，调用链与构建证据一致"),
        (b["id"], "补齐复现后确认同调用链，同根因"),
        (c["id"], "safari 复现同一 503 根因，仅配置不同"),
    ):
        quinn.post(f"/api/groups/{gid}/members/{did}/review",
                   {"verdict": "confirmed", "note": note})
    # D 由负责人判定不同根因，不进组
    gd = sam.post("/api/groups", {"member_defect_ids": [a["id"], d["id"]]})
    quinn.post(f"/api/groups/{gd['id']}/members/{d['id']}/review",
               {"verdict": "rejected",
                "note": "D 走权限校验 E-PERM-DENIED，与保存通道 503 不同根因"})
    gview = quinn.get(f"/api/groups/{gid}")
    print(f"    {gview['group_no']} 状态={gview['state']} "
          f"判定分布={gview['member_counts']}；D 组内判定="
          f"{quinn.get(f'/api/groups/{gd['id']}')['memberships'][-1]['membership_state']}")

    section("4. 附件跨租户：同组不互见，逐人授权；报告人整体看不到关联组")
    att = bob.post(f"/api/defects/{b['id']}/attachments", {
        "filename": "globex-private.png", "content": "PRIVATE-SCREENSHOT",
        "owner_customer": "Globex"})
    assert carol.get(f"/api/defects/{b['id']}/attachments") == []
    assert devlin.get(f"/api/defects/{b['id']}/attachments") == []
    assert alice.get("/api/groups") == []
    must_4xx(alice, "GET", f"/api/groups/{gid}", None, "报告人不可见")
    quinn.post("/api/attachments/grant",
               {"attachment_id": att["id"], "user_id": 3})  # 3=devlin
    seen = devlin.get(f"/api/defects/{b['id']}/attachments")
    print(f"    授权后仅 devlin 可见：{seen[0]['filename']}={seen[0]['content']}；"
          f"devra 仍不可见={devra.get(f'/api/defects/{b['id']}/attachments') == []}")

    section("5. 去敏复现摘要：审批后才能跨客户共享，标记后停后续共享并留披露事实")
    s = sam.post(f"/api/groups/{gid}/summaries", {
        "source_defect_id": a["id"],
        "body": "去敏：报表保存通道并发提交返回 503，步骤不含客户标识"})
    sid = next(x["id"] for x in quinn.get(f"/api/groups/{gid}")["summaries"])
    must_4xx(sam, "POST", f"/api/summaries/{sid}/disclose",
             {"shared_with_customer": "Globex"}, "已批准去敏")
    quinn.post(f"/api/summaries/{sid}/approve")
    sam.post(f"/api/summaries/{sid}/disclose", {"shared_with_customer": "Globex"})
    sam.post(f"/api/summaries/{sid}/disclose", {"shared_with_customer": "Initech"})
    quinn.post(f"/api/summaries/{sid}/flag",
               {"reason": "复核发现正文残留主机名 ACME-WS-07"})
    must_4xx(sam, "POST", f"/api/summaries/{sid}/disclose",
             {"shared_with_customer": "Umbrella"}, "停止后续共享")
    sview = next(x for x in quinn.get(f"/api/groups/{gid}")["summaries"] if x["id"] == sid)
    print(f"    摘要状态={sview['state']}，历史实际披露={[d['customer'] for d in sview['disclosures']]}（不伪装可撤回）")

    section("6. 开发者建一个内部修复主项：1 主项 + 2 配置验收 + 3 报告映射")
    fm = devlin.post("/api/fix-masters", {
        "group_id": gid, "anchor_defect_id": a["id"],
        "mappings": [
            {"defect_id": a["id"], "config_key": "web-chrome"},
            {"defect_id": b["id"], "config_key": "web-chrome"},
            {"defect_id": c["id"], "config_key": "web-safari"}]})
    print(f"    {fm['master_no']} 验收项={[(x['config_key'], x['state']) for x in fm['acceptances']]}")
    assert {x["config_key"] for x in fm["acceptances"]} == {"web-chrome", "web-safari"}

    section("7. 构建 B-1 只在配置1(web-chrome)通过，safari 失败；证据不可继承")
    inputs = {k: f"save@{k}" for k in CONFIGS}
    for k in ("web-chrome", "web-safari"):
        quinn.post("/api/test-cases", {
            "defect_id": a["id"], "title": f"验收 {k}", "config_key": k,
            "test_input": inputs[k], "expected_output": inputs[k] + "::OK"})
    chg = devlin.post("/api/changes",
                      {"defect_id": a["id"], "description": "保存通道集中修复"})
    b1 = devlin.post("/api/builds", {
        "change_id": chg["id"],
        "code_edition": {
            "web-chrome": {inputs["web-chrome"]: inputs["web-chrome"] + "::OK"},
            "web-safari": {inputs["web-safari"]: "WRONG-BEHAVIOR"}},
        "config_summary": {k: "saver=2.1.0" for k in CONFIGS}})
    run = quinn.post("/api/runs", {"build_id": b1["id"]})
    tick(quinn, 18)
    b1v = quinn.get(f"/api/builds/{b1['id']}")
    print(f"    {b1v['build_no']} 通过={b1v['qa_summary']['passed_configs']} "
          f"阻塞={b1v['qa_summary']['blocking_configs']}")
    assert b1v["qa_summary"]["passed_configs"] == ["web-chrome"]
    # 整构建批准与含 safari 的范围批准都被拒
    must_4xx(rita, "POST", f"/api/builds/{b1['id']}/approve", {"note": ""}, "必验配置")
    must_4xx(rita, "POST", f"/api/builds/{b1['id']}/approve",
             {"scope_configs": ["web-chrome", "web-safari"]}, "绿灯放行")

    section("8. A/B 明确采用证据 → QA 验收 chrome → 按范围批准；C 必须保持阻塞")
    for did in (a["id"], b["id"]):
        devlin.post("/api/fix-masters/adopt-evidence", {
            "master_id": fm["id"], "defect_id": did, "build_id": b1["id"],
            "run_id": run["id"], "config_key": "web-chrome"})
    # safari 无通过证据，验收被拒
    must_4xx(quinn, "POST", "/api/fix-masters/accept-config", {
        "master_id": fm["id"], "build_id": b1["id"], "run_id": run["id"],
        "config_key": "web-safari"}, "通过证据")
    quinn.post("/api/fix-masters/accept-config", {
        "master_id": fm["id"], "build_id": b1["id"], "run_id": run["id"],
        "config_key": "web-chrome"})
    rita.post(f"/api/builds/{b1['id']}/approve",
              {"scope_configs": ["web-chrome"]})
    # C 在 safari 安装被门禁拦下
    must_4xx(rita, "POST", "/api/installations", {
        "build_id": b1["id"], "defect_id": c["id"], "target_customer": "Initech",
        "target_version": "2.4.0", "requested_config": "web-safari"}, "验收仍阻塞")
    # A/B 各自安装，独立关闭
    for d, cust in ((a, "Acme"), (b, "Globex")):
        rita.post("/api/installations", {
            "build_id": b1["id"], "defect_id": d["id"], "target_customer": cust,
            "target_version": "2.4.0", "requested_config": "web-chrome"})
    av, bv, cv = (alice.get(f"/api/defects/{a['id']}"),
                  bob.get(f"/api/defects/{b['id']}"),
                  carol.get(f"/api/defects/{c['id']}"))
    print(f"    客户状态：A={av['status']} B={bv['status']} C={cv['status']}（C 未被错误告知已解决）")
    assert av["status"] == "CLOSED" and bv["status"] == "CLOSED"
    assert cv["status"] != "CLOSED"

    section("9. C 复现证实是另一权限路径：负责人改判，建新内部工作，公共证据保引用")
    # 客服此前曾过早向 C 发出“已修复”回告（消息可发，但与安装事实不符）
    wrong = sam.post(f"/api/defects/{c['id']}/messages",
                     {"kind": "public", "body": "问题已随本次版本修复，请升级"})
    preview = quinn.get(f"/api/groups/{gid}")["split_preview"]
    c_preview = next(p for p in preview["items"] if p["defect_id"] == c["id"])
    print(f"    拆组预览：C 将停用映射 {c_preview['would_deactivate_mappings']}，"
          f"公共证据保留 {c_preview['shared_evidence_kept']}")
    detail = quinn.post(f"/api/groups/{gid}/members/{c['id']}/rejudge", {
        "reason": "C 复现实际命中权限路径 E-PERM-DENIED，与保存通道缺陷不同根因",
        "new_work_title": "Initech 权限路径独立修复"})
    new_fm = next(f for f in detail["masters"] if f["anchor_defect_id"] == c["id"])
    old_fm = next(f for f in detail["masters"] if f["id"] == fm["id"])
    print(f"    新主项 {new_fm['master_no']} 验收={[(x['config_key'], x['state']) for x in new_fm['acceptances']]}")
    print(f"    旧主项 chrome 验收仍为="
          f"{next(x for x in old_fm['acceptances'] if x['config_key'] == 'web-chrome')['state']}（A/B 历史可解释）")
    assert new_fm["master_no"] != fm["master_no"]
    assert new_fm["acceptances"][0]["state"] == "blocked"

    section("10. 对 C 的错误回告只追加更正并建跟进任务，不删除原回复")
    sam.post(f"/api/defects/{c['id']}/corrections", {
        "original_message_id": wrong["id"],
        "body": "此前“已修复”回告有误：您的问题属另一权限路径，旧修复不覆盖您的环境",
        "follow_up_task": "FU-14 Initech 权限路径独立修复与验收"})
    msgs = carol.get(f"/api/defects/{c['id']}/messages")
    assert any(m["id"] == wrong["id"] for m in msgs)
    assert any("【更正】" in m["body"] and "FU-14" in m["body"] for m in msgs)
    print(f"    C 可见消息数={len(msgs)}：原回告保留 + 追加更正，无删除伪装")

    section("11. 报告人撤回自己的报告，不关闭/不影响组内其他客户")
    e = report(carol, "carol", error_code="E-503-SAVE", config="mobile-ios 桌面")
    r = carol.post(f"/api/defects/{e['id']}/withdraw", {"note": "重启后无法复现，撤回"})
    assert r["status"] == "WITHDRAWN"
    g_after = quinn.get(f"/api/groups/{gid}")
    print(f"    E 撤回后，{g_after['group_no']} 仍为 {g_after['state']}，"
          f"A/B 历史不受影响")

    section("最终事实：主项视图的每客户独立进度与环境槽位")
    final_fm = quinn.get(f"/api/fix-masters/{fm['id']}")
    for p in final_fm["report_progress"]:
        print(f"    {p['defect_key']} 客户={p['customer']} 配置={p['config_key']} "
              f"映射有效={p['mapping_active']} 验收={p['config_accepted']} "
              f"采用={p['evidence_adopted']} 安装阻塞={p['install_blocked']}")
    for s in quinn.get("/api/slots"):
        print(f"    {s['name']}: {s['state']} 运行={s['run_no']}")
    print("\n全部关联拆分演示场景通过。\n")


if __name__ == "__main__":
    for _ in range(20):
        try:
            httpx.get(BASE + "/api/clock", headers={"X-User-Name": "quinn"}, timeout=3)
            break
        except Exception:
            time.sleep(0.5)
    main()
