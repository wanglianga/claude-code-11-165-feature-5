import { useEffect, useState } from "react";
import {
  api, Defect, DefectGroup, DuplicateCandidate, FixMaster,
} from "../api";
import { PlatformData } from "../store";
import { Badge, Card, Field, Row } from "../ui";

type Ctx = { data: PlatformData; refresh: () => Promise<void>; notify: (m: string) => void };

async function act(ctx: Ctx, fn: () => Promise<unknown>, ok?: string) {
  try {
    await fn();
    if (ok) ctx.notify(ok);
    await ctx.refresh();
  } catch (e) {
    alert((e as Error).message);
  }
}

const MEMBER_BADGE: Record<string, string> = {
  pending: "warn", confirmed: "ok", undetermined: "warn",
  rejected: "bad", removed: "bad",
};

export function GroupsPage({ ctx }: { ctx: Ctx }) {
  const { data } = ctx;
  const [openId, setOpenId] = useState<number | null>(null);
  const [picked, setPicked] = useState<number[]>([]);
  const [title, setTitle] = useState("");
  const internal = data.me.customer === null;

  if (!internal) {
    return <Card><p className="muted">关联组与内部修复主项仅内部角色可见；报告人只查看自己报告的公开回复与安装进度。</p></Card>;
  }
  const open = data.groups.find((g) => g.id === openId) ?? null;

  return (
    <div className="grid">
      {open ? (
        <GroupDetail ctx={ctx} group={open} onBack={() => setOpenId(null)} />
      ) : (
        <>
          <Card title="重复缺陷关联组（候选只建议，合组须技术负责人按证据确认）"
            extra={<button className="secondary" onClick={() => ctx.refresh()}>刷新</button>}>
            <table>
              <thead><tr><th>组号</th><th>标题</th><th>状态</th><th>成员判定分布</th></tr></thead>
              <tbody>
                {data.groups.map((g) => (
                  <tr key={g.id} className="clickable" onClick={() => setOpenId(g.id)}>
                    <td className="mono">{g.group_no}</td>
                    <td>{g.title}</td>
                    <td><Badge value={g.state} /></td>
                    <td className="small">{JSON.stringify(g.member_counts)}</td>
                  </tr>
                ))}
                {data.groups.length === 0 ? (
                  <tr><td colSpan={4} className="muted">暂无关联组。</td></tr>
                ) : null}
              </tbody>
            </table>
          </Card>

          <Card title="提议关联组（成员一律待判定，不会自动合组/暴露他人附件）">
            <Field label="组标题"><input value={title} onChange={(e) => setTitle(e.target.value)}
              placeholder="留空则取首份报告标题" /></Field>
            <table>
              <thead><tr><th>选</th><th>单号</th><th>客户</th><th>标题</th><th>错误码</th><th>状态</th></tr></thead>
              <tbody>
                {data.defects.filter((d) => d.status !== "WITHDRAWN").map((d) => (
                  <tr key={d.id}>
                    <td><input type="checkbox" style={{ width: "auto" }}
                      checked={picked.includes(d.id)}
                      onChange={() => setPicked((p) => p.includes(d.id)
                        ? p.filter((x) => x !== d.id) : [...p, d.id])} /></td>
                    <td className="mono">{d.key}</td>
                    <td>{d.reporter.customer}</td>
                    <td className="small">{d.title}</td>
                    <td className="mono small">{d.error_code ?? "—"}</td>
                    <td><Badge value={d.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <button onClick={() => act(ctx, async () => {
              const g = await api.post<DefectGroup>("/api/groups",
                { title, member_defect_ids: picked });
              setOpenId(g.id); setPicked([]); setTitle("");
            }, "关联组已提议，等待负责人判定")}>提议关联组（≥2 份报告）</button>
          </Card>

          <CandidateExplorer ctx={ctx} />
        </>
      )}
    </div>
  );
}

function CandidateExplorer({ ctx }: { ctx: Ctx }) {
  const [defectId, setDefectId] = useState(ctx.data.defects[0]?.id ?? 0);
  const [rows, setRows] = useState<DuplicateCandidate[] | null>(null);
  const load = (id: number) => id && api.get<DuplicateCandidate[]>(
    `/api/defects/${id}/duplicate-candidates`).then(setRows).catch((e) => alert(e.message));
  useEffect(() => { defectId && load(defectId); }, [defectId]);
  return (
    <Card title="客服候选对照（标题 / 错误码 / 复现片段三维度打分，仅建议）">
      <Field label="基准报告">
        <select value={defectId} onChange={(e) => setDefectId(Number(e.target.value))}>
          {ctx.data.defects.map((d) => <option key={d.id} value={d.id}>{d.key} · {d.title}</option>)}
        </select>
      </Field>
      <table>
        <thead><tr><th>对照报告</th><th>客户</th><th>标题分</th><th>错误码分</th>
          <th>复现分</th><th>综合分</th></tr></thead>
        <tbody>
          {(rows ?? []).map((r) => (
            <tr key={r.other_defect_id}>
              <td className="mono small">{r.other_key} {r.other_title}</td>
              <td>{r.other_customer}</td>
              <td>{r.title_score}</td>
              <td className={r.error_code_score === 0 ? "muted" : ""}>{r.error_code_score}</td>
              <td>{r.repro_score}</td>
              <td><strong>{r.overall_score}</strong></td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="small muted">
        标题相似不等于同根因；错误码缺失/不同会拉低或清零该维度。候选不含任何附件内容。
      </p>
    </Card>
  );
}

// ============================== 组详情 ========================================

function GroupDetail({ ctx, group, onBack }: {
  ctx: Ctx; group: DefectGroup; onBack: () => void;
}) {
  return (
    <div className="grid">
      <Card title={`${group.group_no} · ${group.title}`}
        extra={<><Badge value={group.state} />
          <button className="secondary" onClick={onBack}>返回组列表</button></>}>
        <MembersTable ctx={ctx} group={group} />
      </Card>

      <div className="grid two">
        <OpinionsCard ctx={ctx} group={group} />
        <SummaryCard ctx={ctx} group={group} />
      </div>

      <MasterCard ctx={ctx} group={group} />
      <SplitPreviewCard ctx={ctx} group={group} />
    </div>
  );
}

function MembersTable({ ctx, group }: { ctx: Ctx; group: DefectGroup }) {
  const me = ctx.data.me;
  const isLead = me.role === "qa";
  const [note, setNote] = useState("");
  return (
    <>
      <table>
        <thead><tr><th>报告</th><th>客户</th><th>配置</th><th>受影响版本/安装事实</th>
          <th>合组判定</th><th>判定依据</th></tr></thead>
        <tbody>
          {(group.memberships ?? []).map((m) => (
            <tr key={m.membership_id}>
              <td className="mono">{m.defect_key}<br /><span className="small">{m.title}</span>
                <br /><span className="small muted">错误码 {m.error_code ?? "缺失"}</span></td>
              <td>{m.customer}</td>
              <td className="small">{m.config || "—"}</td>
              <td className="small">
                {m.affected_versions.join(", ") || "（已全部关闭）"}
                {m.coverage.map((c) => (
                  <div key={c.version} className={c.covered ? "small" : "small muted"}>
                    {c.version}: {c.covered ? `✓ 安装 #${c.installation_id}` : "未安装回证"}
                  </div>
                ))}
              </td>
              <td><Badge value={MEMBER_BADGE[m.membership_state] ? m.membership_state : "muted"} />
                {m.remove_reason && <div className="small" style={{ color: "var(--bad)" }}>
                  改判：{m.remove_reason}</div>}</td>
              <td className="small">{m.decide_note ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {isLead && (
        <div className="row" style={{ marginTop: 10 }}>
          <select id="review-member">
            {(group.memberships ?? []).filter((m) => m.membership_state !== "removed").map(
              (m) => <option key={m.membership_id} value={m.defect_id}>
                {m.defect_key}（{m.membership_state}）</option>)}
          </select>
          <input placeholder="确认须写明复现/构建/配置证据；保未定可简述缺口"
            value={note} onChange={(e) => setNote(e.target.value)} style={{ flex: 1 }} />
          <button onClick={() => act(ctx, () => api.post(
            `/api/groups/${group.id}/members/${sel()}/review`,
            { verdict: "confirmed", note }), "已确认同根因")}>确认同根因</button>
          <button className="secondary" onClick={() => act(ctx, () => api.post(
            `/api/groups/${group.id}/members/${sel()}/review`,
            { verdict: "undetermined", note }), "已保未定")}>保未定</button>
          <button className="danger" onClick={() => act(ctx, () => api.post(
            `/api/groups/${group.id}/members/${sel()}/review`,
            { verdict: "rejected", note }), "已判定不同根因")}>不同根因</button>
        </div>
      )}
      <p className="small muted">每份报告保留独立客户、版本配置、公开回复与附件权限；同组不会让附件互见。</p>
    </>
  );
  function sel() {
    return Number((document.getElementById("review-member") as HTMLSelectElement).value);
  }
}

function OpinionsCard({ ctx, group }: { ctx: Ctx; group: DefectGroup }) {
  const [reason, setReason] = useState("");
  const [defectId, setDefectId] = useState<number | "">("");
  return (
    <Card title="内部合组意见（可相反，全部留痕，不替代负责人判定）">
      <table>
        <thead><tr><th>人</th><th>意见</th><th>理由</th></tr></thead>
        <tbody>
          {(group.opinions ?? []).map((o) => (
            <tr key={o.id}><td>{o.author.display_name}</td>
              <td><Badge value={o.opinion} /></td><td className="small">{o.reason}</td></tr>
          ))}
        </tbody>
      </table>
      <Field label="针对报告（可空=整组）">
        <select value={defectId} onChange={(e) => setDefectId(
          e.target.value === "" ? "" : Number(e.target.value))}>
          <option value="">整组</option>
          {(group.memberships ?? []).map((m) => <option key={m.defect_id}
            value={m.defect_id}>{m.defect_key}</option>)}
        </select>
      </Field>
      <Field label="理由"><input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
      <Row>
        <button onClick={() => act(ctx, () => api.post(
          `/api/groups/${group.id}/opinions`,
          { defect_id: defectId || null, opinion: "merge", reason }), "合组意见已留痕")}>
          建议合组</button>
        <button className="secondary" onClick={() => act(ctx, () => api.post(
          `/api/groups/${group.id}/opinions`,
          { defect_id: defectId || null, opinion: "keep_separate", reason }), "保未定意见已留痕")}>
          建议保未定/拆分</button>
      </Row>
    </Card>
  );
}

function SummaryCard({ ctx, group }: { ctx: Ctx; group: DefectGroup }) {
  const [body, setBody] = useState("");
  const [sourceId, setSourceId] = useState(group.memberships?.[0]?.defect_id ?? 0);
  const isLead = ctx.data.me.role === "qa";
  return (
    <Card title="跨客户去敏复现摘要（唯一共享载体，审批后才能共享）">
      {(group.summaries ?? []).map((s) => (
        <div key={s.id} className="msg">
          <div className="row" style={{ alignItems: "center" }}>
            <strong>#{s.id} 来源 {s.source_defect_key}</strong> <Badge value={s.state} />
          </div>
          <div className="small">{s.body}</div>
          <div className="small muted">
            已披露：{s.disclosures.map((d) => d.customer).join(", ") || "无"}
            {s.flags.map((f) => <div key={f.created_at} style={{ color: "var(--bad)" }}>
              ⛔ 标记停用：{f.reason}（历史披露保留为事实，无法撤回对方记忆）</div>)}
          </div>
          <div className="row">
            {s.state === "pending" && isLead && (
              <button onClick={() => act(ctx, () => api.post(
                `/api/summaries/${s.id}/approve`), "摘要已批准去敏")}>负责人批准</button>)}
            {s.state === "approved" && (
              <>
                <button className="secondary" onClick={() => {
                  const cust = prompt("共享给哪个客户（非来源客户）？");
                  if (cust) act(ctx, () => api.post(`/api/summaries/${s.id}/disclose`,
                    { shared_with_customer: cust }), "披露已落账");
                }}>登记跨客户披露</button>
                {isLead && <button className="danger" onClick={() => {
                  const reason = prompt("发现的客户标记是什么？");
                  if (reason) act(ctx, () => api.post(`/api/summaries/${s.id}/flag`,
                    { reason }), "已停用并记录实际披露");
                }}>标记残留客户信息</button>}
              </>
            )}
          </div>
        </div>
      ))}
      <Field label="来源报告">
        <select value={sourceId} onChange={(e) => setSourceId(Number(e.target.value))}>
          {(group.memberships ?? []).map((m) => <option key={m.defect_id}
            value={m.defect_id}>{m.defect_key}</option>)}
        </select>
      </Field>
      <Field label="去敏摘要正文（不得含客户名/主机/账号）">
        <textarea value={body} onChange={(e) => setBody(e.target.value)} /></Field>
      <button onClick={() => act(ctx, () => api.post(`/api/groups/${group.id}/summaries`,
        { source_defect_id: sourceId, body }), "摘要已提交，待负责人审批")}>
        提交待审批摘要</button>
    </Card>
  );
}

// ============================== 修复主项 ======================================

function MasterCard({ ctx, group }: { ctx: Ctx; group: DefectGroup }) {
  const confirmed = (group.memberships ?? []).filter((m) => m.membership_state === "confirmed");
  const [mappingCfg, setMappingCfg] = useState<Record<number, string>>({});
  const cfg = (id: number) => mappingCfg[id] ?? "web-chrome";
  return (
    <Card title="内部修复主项（集中开发一处；各客户报告保持隔离子验收，主项不能一键关全部）">
      {ctx.data.me.role === "developer" && confirmed.length > 0 && (
        <div className="msg">
          <strong>建立主项（每个已确认成员须指定其适用配置）</strong>
          <table>
            <thead><tr><th>报告/客户</th><th>映射配置</th></tr></thead>
            <tbody>
              {confirmed.map((m) => (
                <tr key={m.defect_id}>
                  <td className="small">{m.defect_key} · {m.customer}</td>
                  <td><select value={cfg(m.defect_id)}
                    onChange={(e) => setMappingCfg((s) => ({ ...s, [m.defect_id]: e.target.value }))}>
                    {ctx.data.products[0]?.configs.map((c) => <option key={c.key}
                      value={c.key}>{c.name}</option>)}
                  </select></td>
                </tr>
              ))}
            </tbody>
          </table>
          <button onClick={() => act(ctx, async () => {
            await api.post("/api/fix-masters", {
              group_id: group.id, anchor_defect_id: confirmed[0].defect_id,
              mappings: confirmed.map((m) => ({
                defect_id: m.defect_id, config_key: cfg(m.defect_id) })),
            });
          }, "修复主项已建立（含配置映射与按配置验收项）")}>建立修复主项 FM-n</button>
        </div>
      )}

      {(group.masters ?? []).map((fm) => <MasterDetail key={fm.id} ctx={ctx} fm={fm} />)}
      {(group.masters ?? []).length === 0 && (
        <p className="muted small">尚无主项；需负责人先确认同根因成员。</p>)}
    </Card>
  );
}

function MasterDetail({ ctx, fm }: { ctx: Ctx; fm: FixMaster }) {
  const builds = ctx.data.builds;
  const runs = ctx.data.runs;
  const [buildId, setBuildId] = useState(builds[0]?.id ?? 0);
  const [runId, setRunId] = useState<number | "">("");
  const [cfgKey, setCfgKey] = useState(fm.acceptances[0]?.config_key ?? "web-chrome");
  const [defectId, setDefectId] = useState(fm.mappings[0]?.defect_id ?? 0);
  return (
    <div className="msg">
      <div className="row" style={{ alignItems: "center" }}>
        <strong className="mono">{fm.master_no}</strong> <Badge value={fm.state} />
        <span className="small muted">锚点 {fm.anchor_defect_key}</span>
      </div>

      <table>
        <thead><tr><th>配置验收</th><th>状态</th><th>采用构建/运行</th></tr></thead>
        <tbody>
          {fm.acceptances.map((a) => (
            <tr key={a.id}>
              <td>{a.config_key}</td>
              <td><Badge value={a.state} /></td>
              <td className="small">{a.build_no ?? "—"} / {a.run_id ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <table>
        <thead><tr><th>客户报告</th><th>映射配置</th><th>映射有效</th>
          <th>配置验收</th><th>证据采用</th><th>安装门禁</th></tr></thead>
        <tbody>
          {fm.report_progress.map((p) => (
            <tr key={p.defect_id}>
              <td className="mono small">{p.defect_key}（{p.customer}）</td>
              <td className="small">{p.config_key}</td>
              <td>{p.mapping_active ? "是" : "停用"}</td>
              <td>{p.config_accepted ? "✓" : "—"}</td>
              <td>{p.evidence_adopted ? "✓" : "—"}</td>
              <td>{p.install_blocked
                ? <span style={{ color: "var(--bad)" }}>阻塞</span>
                : <span style={{ color: "var(--ok)" }}>可安装回证</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <div className="grid two">
        <div className="msg">
          <strong>明确采用证据（逐报告显式，不自动继承）</strong>
          <Row>
            <select value={defectId} onChange={(e) => setDefectId(Number(e.target.value))}>
              {fm.mappings.filter((m) => m.active).map((m) => <option key={m.defect_id}
                value={m.defect_id}>{m.defect_key} · {m.config_key}</option>)}
            </select>
            <select value={cfgKey} onChange={(e) => setCfgKey(e.target.value)}>
              {fm.acceptances.map((a) => <option key={a.config_key}
                value={a.config_key}>{a.config_key}</option>)}
            </select>
          </Row>
          <select value={buildId} onChange={(e) => setBuildId(Number(e.target.value))}>
            {builds.map((b) => <option key={b.id} value={b.id}>{b.build_no}</option>)}
          </select>
          <select value={runId} onChange={(e) => setRunId(
            e.target.value === "" ? "" : Number(e.target.value))}>
            <option value="">（不指定运行）</option>
            {runs.filter((r) => r.build_id === buildId).map((r) => <option key={r.id}
              value={r.id}>{r.run_no} · {r.state}</option>)}
          </select>
          <button onClick={() => act(ctx, () => api.post("/api/fix-masters/adopt-evidence", {
            master_id: fm.id, defect_id: defectId, build_id: buildId,
            run_id: runId || null, config_key: cfgKey,
          }), "证据采用已登记")}>登记采用</button>
        </div>

        <div className="msg">
          <strong>QA 按配置验收（须同构建通过证据 + 至少一份采用）</strong>
          <select value={cfgKey} onChange={(e) => setCfgKey(e.target.value)}>
            {fm.acceptances.map((a) => <option key={a.config_key}
              value={a.config_key}>{a.config_key}</option>)}
          </select>
          <select value={buildId} onChange={(e) => setBuildId(Number(e.target.value))}>
            {builds.map((b) => <option key={b.id} value={b.id}>{b.build_no}</option>)}
          </select>
          <select value={runId} onChange={(e) => setRunId(
            e.target.value === "" ? "" : Number(e.target.value))}>
            <option value="">（不指定运行）</option>
            {runs.filter((r) => r.build_id === buildId).map((r) => <option key={r.id}
              value={r.id}>{r.run_no} · {r.state}</option>)}
          </select>
          <button onClick={() => act(ctx, () => api.post("/api/fix-masters/accept-config", {
            master_id: fm.id, build_id: buildId, run_id: runId || null, config_key: cfgKey,
          }), "配置验收通过（仅放行映射该配置的报告）")}>验收该配置</button>
          <p className="small muted">发布员随后可在「候选与目标安装」按配置范围批准构建。</p>
        </div>
      </div>
    </div>
  );
}

// ============================== 拆组预览/改判 ==================================

function SplitPreviewCard({ ctx, group }: { ctx: Ctx; group: DefectGroup }) {
  const isLead = ctx.data.me.role === "qa";
  const [defectId, setDefectId] = useState(
    group.split_preview?.items[0]?.defect_id ?? 0);
  return (
    <Card title="拆组预览与改判另因（公共证据保引用，不剪走致他人历史失效）">
      <table>
        <thead><tr><th>若迁出报告</th><th>将停用映射</th><th>专属证据迁出</th>
          <th>公共证据保留</th></tr></thead>
        <tbody>
          {(group.split_preview?.items ?? []).map((p) => (
            <tr key={p.defect_id}>
              <td className="mono">{p.defect_key}</td>
              <td className="small">{p.would_deactivate_mappings.map(
                (m) => `FM#${m.master_id}:${m.config_key}`).join(", ")}</td>
              <td className="small">{p.exclusive_evidence_to_move.map(
                (e) => e.build_no).join(", ") || "无"}</td>
              <td className="small">{p.shared_evidence_kept.join(", ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {isLead && (
        <div className="row">
          <select value={defectId} onChange={(e) => setDefectId(Number(e.target.value))}>
            {(group.split_preview?.items ?? []).map((p) => <option key={p.defect_id}
              value={p.defect_id}>{p.defect_key}</option>)}
          </select>
          <button className="danger" onClick={() => {
            const reason = prompt("改判另因的新证据与理由（必填）？");
            if (!reason) return;
            const title = prompt("新内部工作标题（可空）") ?? "";
            act(ctx, () => api.post(
              `/api/groups/${group.id}/members/${defectId}/rejudge`,
              { reason, new_work_title: title }),
              "已改判迁出并建立独立内部工作");
          }}>有理由改判另因并迁出</button>
        </div>
      )}
    </Card>
  );
}

// 供缺陷详情页复用：显示该报告所属组与撤回/后补版本入口
export function DefectGroupLinks({ ctx, defect }: { ctx: Ctx; defect: Defect }) {
  const [versions, setVersions] = useState("");
  return (
    <Card title="关联组与报告自助（撤回 / 后补受影响版本）">
      {defect.group_memberships.length === 0
        ? <p className="muted small">当前不在任何关联组（已迁出的历史组不在此显示）。</p>
        : <table>
          <thead><tr><th>组</th><th>判定</th><th>判定依据</th></tr></thead>
          <tbody>
            {defect.group_memberships.map((m) => {
              const g = ctx.data.groups.find((x) => x.id === m.group_id);
              return <tr key={m.group_id}>
                <td className="mono">{g?.group_no ?? `GRP#${m.group_id}`}</td>
                <td><Badge value={m.state} /></td>
                <td className="small">{m.decide_note ?? "待负责人判定"}</td>
              </tr>;
            })}
          </tbody>
        </table>}
      {ctx.data.me.id === defect.reporter.id && defect.status !== "CLOSED" && (
        <div className="row">
          <button className="danger" onClick={() => {
            const note = prompt("撤回原因？") ?? "";
            act(ctx, () => api.post(`/api/defects/${defect.id}/withdraw`, { note }),
              "报告已撤回（不影响组内其他客户）");
          }}>撤回我的报告</button>
          <input placeholder="后补受影响版本，逗号分隔（会触发按新范围重判）"
            value={versions} onChange={(e) => setVersions(e.target.value)} />
          <button className="secondary" onClick={() => act(ctx, () => api.post(
            `/api/defects/${defect.id}/affected-versions`,
            { versions: versions.split(",").map((s) => s.trim()).filter(Boolean) }),
            "已后补版本，合组判定打回重判")}>后补版本</button>
        </div>
      )}
    </Card>
  );
}
