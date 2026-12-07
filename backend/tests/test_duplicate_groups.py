"""重复缺陷关联与拆分办理（集中式内部修复主项）。

覆盖题目要求的六类验证：
1. 同文不同根因（标题相似、错误码不同 → 候选只建议，负责人 reject/保未定）
2. 同根因不同配置（A/B 配置1、C 配置2；构建只过配置1时 C 必须阻塞）
3. 两个处理人给出相反合组意见（均留痕，负责人仍按证据判定）
4. 附件跨租户查询（同组不互见，逐人授权，报告人看不到组）
5. 迟到验收（配置2 先阻塞，后补通过证据才放行 C）
6. 组内一报告改判另因（迁出、建新内部工作、公共证据保引用、错误回告只追加更正）
另含：去敏摘要审批/披露/标记、后补版本重判、撤回不联动关闭、主项不能一键关全部。
"""
from .conftest import auth, tick, CONFIGS  # noqa: F401

TITLE = "点击保存按钮没有反应"


def _defect(client, user, *, error_code, config, versions=("2.4.0",),
            repro="1.打开编辑页 2.修改内容 3.点击保存", actual="保存无任何反应"):
    r = client.post("/api/defects", headers=auth(user), json={
        "product_id": 1, "title": TITLE, "affected_versions": list(versions),
        "config": config, "error_code": error_code,
        "repro_steps": repro, "expected_result": "提示保存成功",
        "actual_result": actual})
    assert r.status_code == 201, r.text
    return r.json()


def _propose_and_confirm(client, defect_ids, notes=None):
    r = client.post("/api/groups", headers=auth("sam"),
                    json={"title": "保存无反应合并排查", "member_defect_ids": defect_ids})
    assert r.status_code == 201, r.text
    g = r.json()
    assert g["state"] == "proposed"
    assert all(m["membership_state"] == "pending" for m in g["memberships"])
    notes = notes or {}
    for did in defect_ids:
        r = client.post(f"/api/groups/{g['id']}/members/{did}/review",
                        headers=auth("quinn"),
                        json={"verdict": "confirmed",
                              "note": notes.get(did, "复现稳定：同栈同调用链，构建与配置证据一致")})
        assert r.status_code == 200, r.text
    return client.get(f"/api/groups/{g['id']}", headers=auth("quinn")).json()


def _change_build(client, defect_id, edition, by="devlin"):
    chg = client.post("/api/changes", headers=auth(by),
                      json={"defect_id": defect_id, "description": "保存链路集中修复"})
    assert chg.status_code == 201, chg.text
    b = client.post("/api/builds", headers=auth(by), json={
        "change_id": chg.json()["id"], "code_edition": edition,
        "config_summary": {k: "saver=2.1.0" for k in CONFIGS}})
    assert b.status_code == 201, b.text
    return b.json()


def _cases(client, defect_id, passing):
    """passing: {config_key: (input, expected)}；为给定配置建用例。"""
    for k, (inp, exp) in passing.items():
        r = client.post("/api/test-cases", headers=auth("quinn"), json={
            "defect_id": defect_id, "title": f"验收 {k}", "config_key": k,
            "test_input": inp, "expected_output": exp})
        assert r.status_code == 201, r.text


def _edition(pass_map, fail_map=None):
    ed = {}
    for k, (inp, exp) in pass_map.items():
        ed.setdefault(k, {})[inp] = exp
    for k, (inp, bad) in (fail_map or {}).items():
        ed.setdefault(k, {})[inp] = bad
    return ed


# --- 1. 同文不同根因 -----------------------------------------------------------

def test_same_text_different_root_cause_candidate_is_only_suggestion(client):
    a = _defect(client, "alice", error_code="E-503-SAVE", config="web-chrome")
    c = _defect(client, "carol", error_code="E-PERM-DENIED", config="web-safari",
                repro="1.打开编辑页 2.无写权限账号点击保存", actual="静默失败无反应")
    # 候选对照：标题高度相似，但错误码维度为 0
    cand = client.get(f"/api/defects/{a['id']}/duplicate-candidates",
                      headers=auth("sam")).json()
    row = next(x for x in cand if x["other_defect_id"] == c["id"])
    assert row["title_score"] > 0.3
    assert row["error_code_score"] == 0.0
    assert "候选建议" in row["hint"]

    g = client.post("/api/groups", headers=auth("sam"),
                    json={"member_defect_ids": [a["id"], c["id"]]}).json()
    # 客服不能自己确认合组
    r = client.post(f"/api/groups/{g['id']}/members/{c['id']}/review",
                    headers=auth("sam"),
                    json={"verdict": "confirmed", "note": "标题一样就合并"})
    assert r.status_code == 403
    # 负责人按复现证据判定不同根因
    r = client.post(f"/api/groups/{g['id']}/members/{c['id']}/review",
                    headers=auth("quinn"), json={
                        "verdict": "rejected",
                        "note": "C 复现走权限校验路径 E-PERM-DENIED，与 A 的保存通道 503 不同根因"})
    assert r.status_code == 200
    detail = client.get(f"/api/groups/{g['id']}", headers=auth("quinn")).json()
    c_ms = next(m for m in detail["memberships"] if m["defect_id"] == c["id"])
    assert c_ms["membership_state"] == "rejected"
    # 被 reject 的报告不能纳入修复主项（只有 confirmed 可以）
    r = client.post("/api/fix-masters", headers=auth("devlin"), json={
        "group_id": g["id"], "anchor_defect_id": a["id"],
        "mappings": [{"defect_id": a["id"], "config_key": "web-chrome"},
                     {"defect_id": c["id"], "config_key": "web-safari"}]})
    assert r.status_code == 403 and "确认同根因" in r.json()["detail"]


def test_undetermined_keeps_report_out_of_master(client):
    a = _defect(client, "alice", error_code="E-503-SAVE", config="web-chrome")
    b = _defect(client, "bob", error_code=None, config="web-chrome")
    g = client.post("/api/groups", headers=auth("sam"),
                    json={"member_defect_ids": [a["id"], b["id"]]}).json()
    client.post(f"/api/groups/{g['id']}/members/{a['id']}/review",
                headers=auth("quinn"),
                json={"verdict": "confirmed", "note": "复现+构建证据一致"})
    r = client.post(f"/api/groups/{g['id']}/members/{b['id']}/review",
                    headers=auth("quinn"),
                    json={"verdict": "undetermined", "note": "资料不足，先保未定"})
    assert r.status_code == 200
    # 主项只收已确认成员；保未定者不被偷偷合组
    fm = client.post("/api/fix-masters", headers=auth("devlin"), json={
        "group_id": g["id"], "anchor_defect_id": a["id"],
        "mappings": [{"defect_id": a["id"], "config_key": "web-chrome"}]}).json()
    assert {m["defect_id"] for m in fm["mappings"]} == {a["id"]}


# --- 2. 同根因不同配置：配置1 通过不代表配置2 解决 ------------------------------

def _abc_confirmed(client):
    a = _defect(client, "alice", error_code="E-503-SAVE", config="web-chrome 桌面")
    b = _defect(client, "bob", error_code="E-503-SAVE", config="web-chrome 桌面")
    c = _defect(client, "carol", error_code="E-503-SAVE", config="web-safari 桌面")
    g = _propose_and_confirm(client, [a["id"], b["id"], c["id"]])
    fm = client.post("/api/fix-masters", headers=auth("devlin"), json={
        "group_id": g["id"], "anchor_defect_id": a["id"],
        "mappings": [
            {"defect_id": a["id"], "config_key": "web-chrome"},
            {"defect_id": b["id"], "config_key": "web-chrome"},
            {"defect_id": c["id"], "config_key": "web-safari"}],
    }).json()
    assert {x["config_key"] for x in fm["acceptances"]} == {"web-chrome", "web-safari"}
    assert all(x["state"] == "blocked" for x in fm["acceptances"])
    return a, b, c, g, fm


def _build_only_chrome_passes(client, anchor_id):
    inputs = {k: f"save@{k}" for k in CONFIGS}
    _cases(client, anchor_id, {
        "web-chrome": (inputs["web-chrome"], inputs["web-chrome"] + "::OK"),
        "web-safari": (inputs["web-safari"], inputs["web-safari"] + "::OK")})
    # safari 产出错误行为 → 运行在 safari 失败，mobile 不再执行
    build = _change_build(client, anchor_id, _edition(
        {"web-chrome": (inputs["web-chrome"], inputs["web-chrome"] + "::OK")},
        {"web-safari": (inputs["web-safari"], "WRONG-BEHAVIOR")}))
    run = client.post("/api/runs", headers=auth("quinn"),
                      json={"build_id": build["id"]}).json()
    tick(client, 18)
    return build, run


def test_same_root_diff_config_build_passes_only_config1_c_stays_blocked(client):
    a, b, c, g, fm = _abc_confirmed(client)
    build, run = _build_only_chrome_passes(client, a["id"])
    bv = client.get(f"/api/builds/{build['id']}", headers=auth("quinn")).json()
    assert bv["qa_summary"]["passed_configs"] == ["web-chrome"]
    assert "web-safari" in bv["qa_summary"]["blocking_configs"]

    # 全量批准必须被拒（有阻塞/缺失配置）
    r = client.post(f"/api/builds/{build['id']}/approve", headers=auth("rita"),
                    json={"note": ""})
    assert r.status_code == 403
    # 把未通过的 safari 纳入范围批准也必须被拒
    r = client.post(f"/api/builds/{build['id']}/approve", headers=auth("rita"),
                    json={"scope_configs": ["web-chrome", "web-safari"]})
    assert r.status_code == 403 and "绿灯放行" in r.json()["detail"]

    # A/B 明确采用证据后，QA 才能验收 web-chrome
    for did in (a["id"], b["id"]):
        r = client.post("/api/fix-masters/adopt-evidence", headers=auth("devlin"), json={
            "master_id": fm["id"], "defect_id": did, "build_id": build["id"],
            "run_id": run["id"], "config_key": "web-chrome"})
        assert r.status_code == 201, r.text
    # 无采用时验收被拒
    r = client.post("/api/fix-masters/accept-config", headers=auth("quinn"), json={
        "master_id": fm["id"], "build_id": build["id"], "run_id": run["id"],
        "config_key": "web-safari"})
    assert r.status_code == 403
    acc = client.post("/api/fix-masters/accept-config", headers=auth("quinn"), json={
        "master_id": fm["id"], "build_id": build["id"], "run_id": run["id"],
        "config_key": "web-chrome"}).json()
    assert next(x for x in acc["acceptances"] if x["config_key"] == "web-chrome")["state"] == "accepted"

    # 发布员按配置1 范围批准（仅放行 chrome）
    approved = client.post(f"/api/builds/{build['id']}/approve", headers=auth("rita"),
                           json={"scope_configs": ["web-chrome"]}).json()
    assert approved["scope_configs"] == ["web-chrome"]

    # C 在 safari 上的安装必须被拒：主项部分绿灯不能告诉 C 已解决
    r = client.post("/api/installations", headers=auth("rita"), json={
        "build_id": build["id"], "defect_id": c["id"], "target_customer": "Initech",
        "target_version": "2.4.0", "requested_config": "web-safari"})
    assert r.status_code == 403 and "阻塞" in r.json()["detail"]

    # A/B 各自登记安装，独立关闭，互不影响
    for d, cust in ((a, "Acme"), (b, "Globex")):
        r = client.post("/api/installations", headers=auth("rita"), json={
            "build_id": build["id"], "defect_id": d["id"], "target_customer": cust,
            "target_version": "2.4.0", "requested_config": "web-chrome"})
        assert r.status_code == 201, r.text
    a_view = client.get(f"/api/defects/{a['id']}", headers=auth("alice")).json()
    b_view = client.get(f"/api/defects/{b['id']}", headers=auth("bob")).json()
    c_view = client.get(f"/api/defects/{c['id']}", headers=auth("carol")).json()
    assert a_view["status"] == "CLOSED" and b_view["status"] == "CLOSED"
    assert c_view["status"] != "CLOSED" and c_view["affected_versions"] == ["2.4.0"]

    # 主项视图：每客户独立进度，C 仍阻塞
    fm_view = client.get(f"/api/fix-masters/{fm['id']}", headers=auth("quinn")).json()
    progress = {p["defect_id"]: p for p in fm_view["report_progress"]}
    assert progress[a["id"]]["install_blocked"] is False
    assert progress[b["id"]]["install_blocked"] is False
    assert progress[c["id"]]["install_blocked"] is True
    assert fm_view["state"] == "ready_partial"


# --- 3. 两个处理人相反合组意见 --------------------------------------------------

def test_two_reviewers_opposite_opinions_are_all_recorded(client):
    a = _defect(client, "alice", error_code="E-503-SAVE", config="web-chrome")
    b = _defect(client, "bob", error_code="E-503-SAVE", config="web-chrome")
    g = client.post("/api/groups", headers=auth("sam"),
                    json={"member_defect_ids": [a["id"], b["id"]]}).json()
    client.post(f"/api/groups/{g['id']}/opinions", headers=auth("devlin"), json={
        "defect_id": b["id"], "opinion": "merge", "reason": "日志栈完全一致，建议合组"})
    client.post(f"/api/groups/{g['id']}/opinions", headers=auth("devra"), json={
        "defect_id": b["id"], "opinion": "keep_separate",
        "reason": "两客户配置补丁级别不同，先保未定"})
    detail = client.get(f"/api/groups/{g['id']}", headers=auth("quinn")).json()
    opinions = {(o["author"]["name"], o["opinion"]) for o in detail["opinions"]}
    assert ("devlin", "merge") in opinions
    assert ("devra", "keep_separate") in opinions
    # 意见不替代判定：成员仍 pending，负责人按证据确认
    assert all(m["membership_state"] == "pending" for m in detail["memberships"])
    client.post(f"/api/groups/{g['id']}/members/{b['id']}/review",
                headers=auth("quinn"),
                json={"verdict": "confirmed", "note": "补齐复现后确认同调用链"})
    detail = client.get(f"/api/groups/{g['id']}", headers=auth("quinn")).json()
    assert next(m for m in detail["memberships"]
                if m["defect_id"] == b["id"])["membership_state"] == "confirmed"


# --- 4. 附件跨租户：同组不互见 --------------------------------------------------

def test_attachment_never_visible_across_tenant_by_group(client):
    a = _defect(client, "alice", error_code="E-503-SAVE", config="web-chrome")
    b = _defect(client, "bob", error_code="E-503-SAVE", config="web-chrome")
    c = _defect(client, "carol", error_code="E-503-SAVE", config="web-safari")
    _propose_and_confirm(client, [a["id"], b["id"], c["id"]])

    # B 上传 Globex 私密截图到自己的报告
    att = client.post(f"/api/defects/{b['id']}/attachments", headers=auth("bob"), json={
        "filename": "globex-private.png", "content": "PRIVATE-SCREENSHOT",
        "owner_customer": "Globex"}).json()
    # 其他客户、未授权内部人都看不到
    assert client.get(f"/api/defects/{b['id']}/attachments",
                      headers=auth("carol")).json() == []
    assert client.get(f"/api/defects/{b['id']}/attachments",
                      headers=auth("devlin")).json() == []
    # 组详情不含任何附件内容，报告人整体无权访问关联组
    r = client.get("/api/groups", headers=auth("alice"))
    assert r.json() == []
    r = client.get("/api/groups/1", headers=auth("alice"))
    assert r.status_code == 403
    r = client.get(f"/api/defects/{a['id']}/duplicate-candidates",
                   headers=auth("alice"))
    assert r.status_code == 403
    # 逐人授权后仅该内部处理人可见
    client.post("/api/attachments/grant", headers=auth("quinn"),
                json={"attachment_id": att["id"], "user_id": 3})  # 3=devlin
    seen = client.get(f"/api/defects/{b['id']}/attachments",
                      headers=auth("devlin")).json()
    assert len(seen) == 1 and seen[0]["content"] == "PRIVATE-SCREENSHOT"
    # 授权不扩散：devra 仍不可见
    assert client.get(f"/api/defects/{b['id']}/attachments",
                      headers=auth("devra")).json() == []


# --- 5. 迟到验收：配置2 后补证据才放行 C ----------------------------------------

def test_late_acceptance_unblocks_c_only_after_real_evidence(client):
    a, b, c, g, fm = _abc_confirmed(client)
    build1, run1 = _build_only_chrome_passes(client, a["id"])
    for did in (a["id"], b["id"]):
        client.post("/api/fix-masters/adopt-evidence", headers=auth("devlin"), json={
            "master_id": fm["id"], "defect_id": did, "build_id": build1["id"],
            "run_id": run1["id"], "config_key": "web-chrome"})
    client.post("/api/fix-masters/accept-config", headers=auth("quinn"), json={
        "master_id": fm["id"], "build_id": build1["id"], "run_id": run1["id"],
        "config_key": "web-chrome"})
    client.post(f"/api/builds/{build1['id']}/approve", headers=auth("rita"),
                json={"scope_configs": ["web-chrome"]})
    # 此刻 C 阻塞
    r = client.post("/api/installations", headers=auth("rita"), json={
        "build_id": build1["id"], "defect_id": c["id"], "target_customer": "Initech",
        "target_version": "2.4.0", "requested_config": "web-safari"})
    assert r.status_code == 403

    # 新构建（不可变，QA 从零）在 chrome+safari 都通过、mobile 失败。
    # 复用已存在用例的输入（运行器按配置取当前用例），仅新构建的代码行为改变。
    inputs = {k: f"save@{k}" for k in CONFIGS}
    build2 = _change_build(client, a["id"], _edition({
        "web-chrome": (inputs["web-chrome"], inputs["web-chrome"] + "::OK"),
        "web-safari": (inputs["web-safari"], inputs["web-safari"] + "::OK")}))
    run2 = client.post("/api/runs", headers=auth("quinn"),
                       json={"build_id": build2["id"]}).json()
    tick(client, 18)
    r2 = client.get(f"/api/runs/{run2['id']}", headers=auth("quinn")).json()
    safari = next(x for x in r2["config_results"] if x["config_key"] == "web-safari")
    assert safari["state"] == "passed"  # 运行虽在 mobile 失败，safari 证据有效

    # 未采用/未验收前，凭 build2 装 C 仍被拒
    r = client.post("/api/installations", headers=auth("rita"), json={
        "build_id": build2["id"], "defect_id": c["id"], "target_customer": "Initech",
        "target_version": "2.4.0", "requested_config": "web-safari"})
    assert r.status_code == 403

    client.post("/api/fix-masters/adopt-evidence", headers=auth("devlin"), json={
        "master_id": fm["id"], "defect_id": c["id"], "build_id": build2["id"],
        "run_id": run2["id"], "config_key": "web-safari"})
    client.post("/api/fix-masters/accept-config", headers=auth("quinn"), json={
        "master_id": fm["id"], "build_id": build2["id"], "run_id": run2["id"],
        "config_key": "web-safari"})
    client.post(f"/api/builds/{build2['id']}/approve", headers=auth("rita"),
                json={"scope_configs": ["web-chrome", "web-safari"]})
    r = client.post("/api/installations", headers=auth("rita"), json={
        "build_id": build2["id"], "defect_id": c["id"], "target_customer": "Initech",
        "target_version": "2.4.0", "requested_config": "web-safari"})
    assert r.status_code == 201, r.text
    c_view = client.get(f"/api/defects/{c['id']}", headers=auth("carol")).json()
    assert c_view["status"] == "CLOSED"


# --- 6. 组内一报告改判另因 -----------------------------------------------------

def test_rejudge_moves_c_keeps_shared_evidence_and_appends_correction(client):
    a, b, c, g, fm = _abc_confirmed(client)
    build, run = _build_only_chrome_passes(client, a["id"])
    for did in (a["id"], b["id"]):
        client.post("/api/fix-masters/adopt-evidence", headers=auth("devlin"), json={
            "master_id": fm["id"], "defect_id": did, "build_id": build["id"],
            "run_id": run["id"], "config_key": "web-chrome"})
    client.post("/api/fix-masters/accept-config", headers=auth("quinn"), json={
        "master_id": fm["id"], "build_id": build["id"], "run_id": run["id"],
        "config_key": "web-chrome"})

    # C 此前收到过错误的“已修复”公开回告
    wrong = client.post(f"/api/defects/{c['id']}/messages", headers=auth("sam"),
                        json={"kind": "public", "body": "问题已随本次版本修复，请升级"})
    assert wrong.status_code == 201

    # 改判前先看拆组预览：C 的专属责任将迁出、公共配置证据保留
    before = client.get(f"/api/groups/{g['id']}", headers=auth("quinn")).json()
    c_preview = next(p for p in before["split_preview"]["items"]
                     if p["defect_id"] == c["id"])
    assert "web-chrome" in c_preview["shared_evidence_kept"]
    assert c_preview["would_deactivate_mappings"]

    # 负责人有理由改判
    detail = client.post(f"/api/groups/{g['id']}/members/{c['id']}/rejudge",
                         headers=auth("quinn"), json={
        "reason": "C 的复现实际命中权限路径 E-PERM-DENIED，与保存通道缺陷不是同一根因",
        "new_work_title": "C 权限路径独立修复"}).json()
    c_ms = next(m for m in detail["memberships"] if m["defect_id"] == c["id"])
    assert c_ms["membership_state"] == "removed" and c_ms["remove_reason"]
    # 新内部工作承接 C，验收从零阻塞
    new_fm = next(f for f in detail["masters"] if f["anchor_defect_id"] == c["id"])
    assert new_fm["master_no"] != fm["master_no"]
    assert new_fm["acceptances"][0]["state"] == "blocked"
    # 旧主项：C 映射停用，A/B 映射与 chrome 公共证据保留
    old = next(f for f in detail["masters"] if f["id"] == fm["id"])
    assert all(mp["active"] for mp in old["mappings"] if mp["defect_id"] in (a["id"], b["id"]))
    assert not any(mp["active"] for mp in old["mappings"] if mp["defect_id"] == c["id"])
    assert next(x for x in old["acceptances"] if x["config_key"] == "web-chrome")["state"] == "accepted"

    # 错误回告只追加更正，不删除原回复
    client.post(f"/api/defects/{c['id']}/corrections", headers=auth("sam"), json={
        "original_message_id": wrong.json()["id"],
        "body": "此前“已修复”回告有误：您的问题属另一权限路径，旧修复不覆盖您的环境",
        "follow_up_task": "FU-14 为 Initech 权限路径补独立修复与验收"})
    msgs = client.get(f"/api/defects/{c['id']}/messages",
                      headers=auth("carol")).json()
    assert any(m["id"] == wrong.json()["id"] for m in msgs)  # 原回复仍在
    assert any("【更正】" in m["body"] and "FU-14" in m["body"] for m in msgs)


def test_withdraw_one_report_does_not_close_or_remove_others(client):
    a, b, c, g, fm = _abc_confirmed(client)
    r = client.post(f"/api/defects/{a['id']}/withdraw", headers=auth("alice"),
                    json={"note": "客户自行重启后无法复现，撤回报告"})
    assert r.status_code == 200 and r.json()["status"] == "WITHDRAWN"
    # 别人不能替 A 撤回
    r = client.post(f"/api/defects/{b['id']}/withdraw", headers=auth("alice"),
                    json={"note": "x"})
    assert r.status_code == 403
    detail = client.get(f"/api/groups/{g['id']}", headers=auth("quinn")).json()
    b_ms = next(m for m in detail["memberships"] if m["defect_id"] == b["id"])
    assert b_ms["membership_state"] == "confirmed"  # 组内其他客户不受影响
    assert detail["state"] == "active"


# --- 去敏摘要：审批/披露/标记 ---------------------------------------------------

def test_sanitized_summary_approval_disclosure_and_flag(client):
    a = _defect(client, "alice", error_code="E-503-SAVE", config="web-chrome")
    b = _defect(client, "bob", error_code="E-503-SAVE", config="web-chrome")
    g = _propose_and_confirm(client, [a["id"], b["id"]])
    s = client.post(f"/api/groups/{g['id']}/summaries", headers=auth("sam"), json={
        "source_defect_id": a["id"],
        "body": "去敏：报表保存通道在并发提交时返回 503，步骤不含任何客户标识"}).json()
    sid = next(x["id"] for x in client.get(f"/api/groups/{g['id']}",
               headers=auth("quinn")).json()["summaries"])
    # 未批准不得共享
    r = client.post(f"/api/summaries/{sid}/disclose", headers=auth("sam"),
                    json={"shared_with_customer": "Globex"})
    assert r.status_code == 403
    client.post(f"/api/summaries/{sid}/approve", headers=auth("quinn"))
    r = client.post(f"/api/summaries/{sid}/disclose", headers=auth("sam"),
                    json={"shared_with_customer": "Globex"})
    assert r.status_code == 201
    # 发现残留客户标记：停用并保留实际披露记录
    detail = client.post(f"/api/summaries/{sid}/flag", headers=auth("quinn"), json={
        "reason": "复核发现摘要正文残留客户主机名 ACME-WS-07"}).json()
    sview = next(x for x in detail["summaries"] if x["id"] == sid)
    assert sview["state"] == "flagged"
    assert sview["disclosures"] == [{"customer": "Globex", "created_at": sview["disclosures"][0]["created_at"]}]
    r = client.post(f"/api/summaries/{sid}/disclose", headers=auth("sam"),
                    json={"shared_with_customer": "Initech"})
    assert r.status_code == 403  # 停后续共享，历史披露不伪装可撤回


# --- 后补受影响版本：按新范围重判 -----------------------------------------------

def test_new_affected_version_forces_rejudge_and_mapping_pause(client):
    a = _defect(client, "alice", error_code="E-503-SAVE", config="web-chrome")
    b = _defect(client, "bob", error_code="E-503-SAVE", config="web-chrome")
    g = _propose_and_confirm(client, [a["id"], b["id"]])
    fm = client.post("/api/fix-masters", headers=auth("devlin"), json={
        "group_id": g["id"], "anchor_defect_id": a["id"],
        "mappings": [
            {"defect_id": a["id"], "config_key": "web-chrome"},
            {"defect_id": b["id"], "config_key": "web-chrome"}]}).json()
    # B 后补新版本
    r = client.post(f"/api/defects/{b['id']}/affected-versions",
                    headers=auth("bob"), json={"versions": ["2.5.0"]})
    assert r.status_code == 200 and "2.5.0" in r.json()["affected_versions"]
    detail = client.get(f"/api/groups/{g['id']}", headers=auth("quinn")).json()
    b_ms = next(m for m in detail["memberships"] if m["defect_id"] == b["id"])
    assert b_ms["membership_state"] == "pending"  # 旧组号不覆盖新版本
    fm_view = next(f for f in detail["masters"] if f["id"] == fm["id"])
    assert not any(mp["active"] for mp in fm_view["mappings"] if mp["defect_id"] == b["id"])
    # 重判确认后重新维护映射，协作才恢复
    client.post(f"/api/groups/{g['id']}/members/{b['id']}/review",
                headers=auth("quinn"),
                json={"verdict": "confirmed", "note": "2.5.0 复现同一根因，证据适用"})
    client.post(f"/api/fix-masters/{fm['id']}/mappings", headers=auth("devlin"),
                json={"defect_id": b["id"], "config_key": "web-chrome"})
    detail = client.get(f"/api/groups/{g['id']}", headers=auth("quinn")).json()
    fm_view = next(f for f in detail["masters"] if f["id"] == fm["id"])
    assert any(mp["active"] and mp["defect_id"] == b["id"] for mp in fm_view["mappings"])
