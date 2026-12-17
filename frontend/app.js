/* LiDu RoadPlan V2.1 Windows Desktop Frontend · 开发者 misslsf */

const state = {
  meta: null,
  projects: [],
  prices: [],
  currentProject: null,
  selectedScenario: "pavement_wall",
  dirty: false,
  saveTimer: null,
  calcTimer: null,
  snippetIdx: 0,
};

// ---------- API Helpers ----------
async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `请求失败 (${res.status})`);
  }
  return data;
}

// 项目卡片线性图标（与导航栏图标同一风格）
const _svg = (body) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
const ICON_PIN = _svg('<path d="M12 21s-7-6.1-7-11.5A7 7 0 0 1 19 9.5C19 14.9 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/>');
const ICON_FUND = _svg('<circle cx="12" cy="12" r="9"/><path d="M8.5 7.5 12 12l3.5-4.5"/><path d="M12 12v5"/><path d="M9 12.5h6"/><path d="M9 15h6"/>');
const ICON_PHOTO = _svg('<path d="M4 8h3l2-3h6l2 3h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/><circle cx="12" cy="13" r="3.5"/>');

// ---------- 右键菜单 ----------
function hideCtxMenu() {
  document.getElementById("ctxMenu").classList.add("hidden");
}
function showCtxMenu(x, y, items) {
  const m = document.getElementById("ctxMenu");
  m.innerHTML = items
    .map((it, i) => (it === "-" ? `<div class="ctx-sep"></div>` : `<div class="ctx-item${it.danger ? " danger" : ""}${it.disabled ? " disabled" : ""}" data-i="${i}">${esc(it.label)}${it.hint ? `<span class="ctx-hint">${esc(it.hint)}</span>` : ""}</div>`))
    .join("");
  m.classList.remove("hidden");
  const w = m.offsetWidth, h = m.offsetHeight;
  m.style.left = Math.max(4, Math.min(x, window.innerWidth - w - 6)) + "px";
  m.style.top = Math.max(4, Math.min(y, window.innerHeight - h - 6)) + "px";
  m.onmousedown = (e) => e.preventDefault(); // 保持正文里的光标/选区
  m.onclick = (e) => {
    const el = e.target.closest(".ctx-item");
    if (!el || el.classList.contains("disabled")) return;
    hideCtxMenu();
    items[Number(el.dataset.i)].action();
  };
}
document.addEventListener("click", (e) => { if (!e.target.closest("#ctxMenu")) hideCtxMenu(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") hideCtxMenu(); });
window.addEventListener("blur", hideCtxMenu);
window.addEventListener("resize", hideCtxMenu);
document.addEventListener("scroll", hideCtxMenu, true);

// ---------- 请示/报告正文（V2.1：只有手工改过的正文才保存为草稿，预算变化后自动跟随最新数据） ----------
function autoParas(p) {
  return p.auto_report_paragraphs || [];
}
function draftParas(p) {
  const d = p.report_draft || {};
  return d.paragraphs && d.paragraphs.length ? d.paragraphs : null;
}
function reportParas(p) {
  return draftParas(p) || autoParas(p);
}
function sameParas(a, b) {
  const n = (x) => (x || []).map((t) => String(t).trim()).filter(Boolean).join("\n");
  return n(a) === n(b);
}
function isDraftStale(p) {
  return !!draftParas(p) && (p.report_draft || {}).fingerprint !== p.data_fingerprint;
}
function setReportParas(paras) {
  const p = state.currentProject;
  if (!p) return;
  if (sameParas(paras, autoParas(p))) p.report_draft = {};
  else {
    const old = p.report_draft || {};
    // 继续沿用旧的数据指纹：只要预算变了，就会提示“正文可能不是最新的”
    p.report_draft = { paragraphs: paras, fingerprint: draftParas(p) ? old.fingerprint : p.data_fingerprint };
  }
  document.getElementById("reportBodyEditor").value = paras.join("\n\n");
}
function collectPaperParas() {
  return [...document.querySelectorAll("#wpBody .wp-para")]
    .map((e) => e.innerText.replace(/\s*\n\s*/g, "").trim())
    .filter(Boolean);
}
function renderReportPaper() {
  const p = state.currentProject;
  if (!p) return;
  const paras = reportParas(p);
  document.getElementById("wpBody").innerHTML =
    (paras.length ? paras : [""]).map((t) => `<p class="wp-para" contenteditable="true" spellcheck="false">${esc(t)}</p>`).join("");
  document.getElementById("reportBodyEditor").value = paras.join("\n\n");
  updateStaleBanner();
}
function updateStaleBanner() {
  const p = state.currentProject;
  const el = document.getElementById("reportStaleBanner");
  if (!p || !isDraftStale(p)) {
    el.classList.add("hidden");
    return;
  }
  const imported = (p.report_draft || {}).fingerprint === "__imported__";
  el.classList.remove("hidden");
  el.innerHTML = `<div>⚠ ${imported ? "正文是导入的原方案文字，不是按软件里的工程量和金额自动生成的，请核对正文中的数字与附件预算清单是否一致" : "正文是之前手工修改并保存的文字，之后预算或工程量又改过，正文里的金额、工程量<strong>可能不是最新的</strong>"}（附件预算清单始终是最新的）。</div>
    <div class="btn-row mt-6"><button class="btn btn-primary btn-xs" id="btnStaleRefresh">用最新数据重新生成正文</button>
    <button class="btn btn-outline btn-xs" id="btnStaleKeep">正文已核对，保留现在的文字</button></div>`;
  document.getElementById("btnStaleRefresh").onclick = () => regenerateReportText();
  document.getElementById("btnStaleKeep").onclick = () => {
    p.report_draft = { paragraphs: draftParas(p), fingerprint: p.data_fingerprint };
    updateStaleBanner();
    scheduleRecalcAndSave(true);
  };
}
async function regenerateReportText() {
  const p = state.currentProject;
  if (!p) return;
  p.report_draft = {};
  clearTimeout(state.saveTimer);
  await saveCurrentProject(true);
  renderReportPaper();
  showToast("已按最新工程量和金额重新生成正文");
}
function insertParagraph(ref, where) {
  const np = document.createElement("p");
  np.className = "wp-para";
  np.contentEditable = "true";
  np.spellcheck = false;
  if (!ref) document.getElementById("wpBody").appendChild(np);
  else ref.insertAdjacentElement(where === "before" ? "beforebegin" : "afterend", np);
  np.focus();
  return np;
}
function onPaperEdited() {
  setReportParas(collectPaperParas());
  updateStaleBanner();
  clearTimeout(state.saveTimer);
  state.saveTimer = setTimeout(() => saveCurrentProject(true), 900);
}
function lastExportPath(kind) {
  const snaps = (state.currentProject && state.currentProject.snapshots) || [];
  const s = snaps.find((x) => x.doc_kind === kind);
  return s ? s.file_path : "";
}
window.openExportFile = async function (fpath) {
  try {
    await api("/api/open-file", { method: "POST", body: JSON.stringify({ path: fpath }) });
  } catch (e) {
    showToast("无法打开：" + e.message);
  }
};

function showToast(msg, duration = 2600) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.add("hidden"), duration);
}

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function setSaveBadge(text) {
  document.getElementById("saveStatus").textContent = text;
}

// ---------- Navigation & Modals ----------
function switchView(viewName) {
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === viewName);
  });
  document.querySelectorAll(".view").forEach((v) => {
    v.classList.toggle("active", v.id === `view-${viewName}`);
  });
  if (viewName === "projects") loadProjects();
  if (viewName === "docs" && state.currentProject) renderDocsView();
  if (viewName === "settings") {
    loadPrices();
    fillSettingsForm();
  }
}

function openModal(id) {
  document.getElementById(id).classList.remove("hidden");
}
function closeModal(id) {
  document.getElementById(id).classList.add("hidden");
}

// ---------- Initialization ----------
async function init() {
  state.meta = await api("/api/meta");
  populateFundingDropdowns();
  renderAtlasModal();
  renderScenarioPicker();
  await loadPrices();
  await loadProjects();
  bindStaticEvents();
  api("/api/health")
    .then((h) => {
      document.getElementById("aboutDataDir").textContent = "数据保存位置：" + (h.data_dir || "");
    })
    .catch(() => {});
}

function populateFundingDropdowns() {
  const sources = state.meta.funding_sources || [];
  ["projFunding", "newProjFunding"].forEach((id) => {
    const sel = document.getElementById(id);
    const cur = sel.value;
    sel.innerHTML =
      sources.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join("") +
      `<option value="__custom__">＋ 自定义资金来源…</option>`;
    if (cur && cur !== "__custom__") ensureFundingOption(sel, cur);
    if (!sel._customBound) {
      sel._customBound = true;
      // 捕获阶段先处理“自定义”，再让原有的 change/input 绑定拿到真实名称
      const handler = async (e) => {
        if (sel.value !== "__custom__") return;
        e.stopImmediatePropagation();
        const prev = sel.dataset.prev || sources[0] || "";
        const name = (prompt("请输入资金来源名称（如：2026年中央自然灾害应急资金）：", "") || "").trim();
        if (!name) {
          sel.value = prev;
          return;
        }
        const custom = ((state.meta.settings || {}).custom_funding_sources || "").split(/\n/).map((x) => x.trim()).filter(Boolean);
        if (!custom.includes(name) && !sources.includes(name)) custom.push(name);
        const res = await api("/api/settings", { method: "POST", body: JSON.stringify({ custom_funding_sources: custom.join("\n") }) });
        state.meta.settings = res.settings;
        if (!sources.includes(name)) sources.push(name);
        populateFundingDropdowns();
        sel.value = name;
        sel.dispatchEvent(new Event("input"));
        sel.dispatchEvent(new Event("change"));
        showToast("已添加资金来源：" + name);
      };
      sel.addEventListener("change", handler, true);
      sel.addEventListener("input", (e) => { if (sel.value === "__custom__") e.stopImmediatePropagation(); }, true);
      sel.addEventListener("focus", () => { sel.dataset.prev = sel.value; });
    }
  });
}

function ensureFundingOption(sel, value) {
  if (!value) return;
  if (![...sel.options].some((o) => o.value === value)) {
    const opt = document.createElement("option");
    opt.value = value;
    opt.textContent = value;
    sel.insertBefore(opt, sel.querySelector('option[value="__custom__"]'));
  }
  sel.value = value;
}

function renderScenarioPicker() {
  const presets = state.meta.scenario_presets || {};
  const wrap = document.getElementById("scenarioPicker");
  wrap.innerHTML = Object.entries(presets)
    .map(
      ([k, v]) => `
      <div class="scenario-opt ${k === state.selectedScenario ? "selected" : ""}" data-scenario="${k}">
        <strong>${esc(v.label)}</strong>
        <span>${esc(v.description)}</span>
      </div>`
    )
    .join("");
  wrap.querySelectorAll(".scenario-opt").forEach((el) => {
    el.addEventListener("click", () => {
      state.selectedScenario = el.dataset.scenario;
      wrap.querySelectorAll(".scenario-opt").forEach((o) => o.classList.toggle("selected", o === el));
    });
  });
}

function renderAtlasModal() {
  const tbody = document.getElementById("atlasTableBody");
  tbody.innerHTML = (state.meta.wall_sections || [])
    .map(
      (s) => `
      <tr>
        <td><span class="tag ${s.is_official ? "tag-comp" : "tag-mat"}">${esc(s.category)}</span></td>
        <td><strong>${esc(s.atlas)}</strong></td>
        <td>${esc(s.wall_type)}</td>
        <td class="num">${s.height_m ? s.height_m + " m" : "自定义"}</td>
        <td class="num"><strong>${s.code === "CUSTOM" ? "手工输入" : s.volume_per_m + " m³/m"}</strong></td>
        <td class="num">${esc(s.base_width_m)} m</td>
        <td class="xs">${esc(s.note)}</td>
      </tr>`
    )
    .join("");
  const notesBox = document.getElementById("atlasNotesBox");
  notesBox.innerHTML = (state.meta.atlas_notes || []).map((n) => `<div>• ${esc(n)}</div>`).join("");
}

// ---------- Project List ----------
async function loadProjects() {
  const res = await api("/api/projects");
  state.projects = res.projects || [];
  renderProjectList();
}

function renderProjectList() {
  const container = document.getElementById("projectListContainer");
  if (!state.projects.length) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19l4-14h8l4 14"/><line x1="12" y1="6" x2="12" y2="8"/><line x1="12" y1="11" x2="12" y2="13"/><line x1="12" y1="16" x2="12" y2="18"/></svg></div>
        <h3>还没有整治项目</h3>
        <p>新建一个项目，上传现场照片、填写尺寸，即可自动算量出文。</p>
        <button class="btn btn-primary btn-lg" onclick="document.getElementById('btnOpenNewProject').click()">＋ 新建整治项目</button>
      </div>`;
    return;
  }
  container.innerHTML = state.projects
    .map(
      (p) => `
      <div class="project-card">
        <div>
          <div class="pc-title">${esc(p.name)}</div>
          <div class="pc-meta">
            <span class="pc-chip" title="整治位置">${ICON_PIN}${esc(p.location || "未填位置")}</span>
            <span class="pc-chip" title="资金来源">${ICON_FUND}${esc(p.funding_source)}</span>
            <span class="pc-chip" title="现场照片">${ICON_PHOTO}${p.photo_count || 0} 张照片</span>
          </div>
        </div>
        <div class="pc-amount-row">
          <div>
            <div class="xs muted">最新概算（${esc(p.doc_type || "报告")}）</div>
            <div class="xs muted">${esc(p.rmb_uppercase || "")}</div>
          </div>
          <div class="pc-amount">¥${esc(p.final_total_formatted || "0.00")}</div>
        </div>
        <div class="xs muted">最后修改：${esc(p.updated_at)}</div>
        <div class="pc-actions">
          <button class="btn btn-primary btn-sm" data-open-proj="${p.id}">继续编辑</button>
          <button class="btn btn-outline btn-sm" data-copy-proj="${p.id}">复制项目</button>
          <button class="btn btn-outline btn-sm" data-copy-prices="${p.id}" title="仅复用该项目的综合单价，不复制照片与尺寸">仅复用单价</button>
          <button class="btn-danger-text" data-del-proj="${p.id}">删除</button>
        </div>
      </div>`
    )
    .join("");

  container.querySelectorAll("[data-open-proj]").forEach((b) =>
    b.addEventListener("click", () => openProject(b.dataset.openProj))
  );
  container.querySelectorAll(".project-card").forEach((card) => {
    const id = card.querySelector("[data-open-proj]").dataset.openProj;
    const proj = state.projects.find((x) => x.id === id) || {};
    card.addEventListener("dblclick", (e) => { if (!e.target.closest("button")) openProject(id); });
    card.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      const dt = proj.doc_type || "请示";
      showCtxMenu(e.clientX, e.clientY, [
        { label: "打开编辑（工程与预算）", action: () => openProject(id) },
        { label: `打开${dt}排版页面`, hint: "Word 样式", action: () => openReportPage(id) },
        { label: `直接导出${dt} Word`, action: async () => { await openReportPage(id); exportReport(); } },
        { label: "打开施工合同 / 验收单", action: async () => { await openProject(id); switchView("docs"); switchDocTab("companion"); } },
        "-",
        { label: "复制项目", action: () => card.querySelector("[data-copy-proj]").click() },
        { label: "仅复用单价新建", action: () => card.querySelector("[data-copy-prices]").click() },
        "-",
        { label: "删除项目", danger: true, action: () => card.querySelector("[data-del-proj]").click() },
      ]);
    });
  });
  container.querySelectorAll("[data-copy-proj]").forEach((b) =>
    b.addEventListener("click", async () => {
      const res = await api(`/api/projects/${b.dataset.copyProj}/copy`, {
        method: "POST",
        body: JSON.stringify({ prices_only: false }),
      });
      showToast("已复制项目");
      await loadProjects();
      openProject(res.project.id);
    })
  );
  container.querySelectorAll("[data-copy-prices]").forEach((b) =>
    b.addEventListener("click", async () => {
      const res = await api(`/api/projects/${b.dataset.copyPrices}/copy`, {
        method: "POST",
        body: JSON.stringify({ prices_only: true }),
      });
      showToast("已复用上个项目单价新建空白项目");
      await loadProjects();
      openProject(res.project.id);
    })
  );
  container.querySelectorAll("[data-del-proj]").forEach((b) =>
    b.addEventListener("click", async () => {
      if (!confirm("确定永久删除该项目及其照片吗？")) return;
      await api(`/api/projects/${b.dataset.delProj}`, { method: "DELETE" });
      if (state.currentProject && state.currentProject.id === b.dataset.delProj) {
        state.currentProject = null;
      }
      showToast("项目已删除");
      loadProjects();
    })
  );
}

async function openReportPage(projectId) {
  if (!state.currentProject || state.currentProject.id !== projectId) await openProject(projectId);
  switchView("docs");
  switchDocTab("report");
}

async function openProject(projectId) {
  const res = await api(`/api/projects/${projectId}`);
  state.currentProject = res.project;
  state.dirty = false;
  renderWorkspace();
  switchView("workspace");
}

// ---------- Workspace Rendering & Reactive Sync ----------
function renderWorkspace() {
  const p = state.currentProject;
  if (!p) return;

  document.getElementById("projNameInput").value = p.name || "";
  document.getElementById("projLocationInput").value = p.location || "";
  document.getElementById("projDocType").value = p.doc_type || "请示";
  ensureFundingOption(document.getElementById("projFunding"), p.funding_source || "农村公路养护资金");
  document.getElementById("projDateInput").value = p.doc_date || "";
  document.getElementById("projCapInput").value = p.budget_cap || "";
  document.getElementById("projProblemDesc").value = p.problem_desc || "";

  const org = p.construction_org || {};
  document.getElementById("orgTrafficMode").value = org.traffic_mode || "全封闭施工";
  document.getElementById("orgWorkDays").value = org.work_days || "";
  document.getElementById("orgCuringDays").value = org.curing_days || "";
  document.getElementById("orgDetour").value = org.detour || "";
  document.getElementById("orgOpenCond").value = org.open_condition || "";

  document.getElementById("agendaStaleBanner").classList.toggle("hidden", !p.agenda_stale);

  renderPhotos();
  renderMeasures();
  renderBudgetTable();
  renderFeeControls();
  renderRightSummary();
}

function scheduleRecalcAndSave(immediateSave = false) {
  state.dirty = true;
  state.editSeq = (state.editSeq || 0) + 1;
  setSaveBadge("计算中...");
  clearTimeout(state.calcTimer);
  state.calcTimer = setTimeout(async () => {
    const p = state.currentProject;
    if (!p) return;
    try {
      const res = await api("/api/calculate", { method: "POST", body: JSON.stringify(p) });
      p.cost_items = res.cost_items;
      p.totals = res.totals;
      p.measure_summary = res.measure_summary;
      p.warnings = res.warnings;
      p.data_fingerprint = res.data_fingerprint;
      p.auto_report_paragraphs = res.auto_report_paragraphs;
      p.auto_agenda = res.auto_agenda;
      const docsActive = document.getElementById("view-docs").classList.contains("active");
      if (docsActive && !draftParas(p) && !document.activeElement.closest?.("#wpBody")) renderReportPaper();
      else if (docsActive) updateStaleBanner();
      renderBudgetTable();
      renderFeeControls();
      renderRightSummary();
    } catch (e) {
      showToast("计算异常：" + e.message);
    }
  }, 120);

  clearTimeout(state.saveTimer);
  state.saveTimer = setTimeout(() => saveCurrentProject(true), immediateSave ? 250 : 900);
}

async function saveCurrentProject(silent = false) {
  const p = state.currentProject;
  if (!p) return;
  try {
    setSaveBadge("正在保存...");
    const seq = state.editSeq || 0;
    const res = await api(`/api/projects/${p.id}`, { method: "PUT", body: JSON.stringify(p) });
    if (state.currentProject !== p) return; // 已切换到其他项目
    // 保留本地 measures / cost_items 对象（界面事件绑定在这些对象上），其余字段用服务器返回值更新，
    // 避免自动保存后再修改的内容写到旧对象上而丢失。
    for (const [k, v] of Object.entries(res.project || {})) {
      if (k !== "measures" && k !== "cost_items") p[k] = v;
    }
    state.dirty = seq !== (state.editSeq || 0);
    setSaveBadge("已自动保存 " + new Date().toTimeString().slice(0, 8));
    document.getElementById("agendaStaleBanner").classList.toggle("hidden", !state.currentProject.agenda_stale);
    if (!silent) showToast("项目已保存");
  } catch (e) {
    setSaveBadge("保存失败");
    showToast("保存失败：" + e.message);
  }
}

// ---------- Photos ----------
function renderPhotos() {
  const p = state.currentProject;
  const list = document.getElementById("photoList");
  const photos = p.photos || [];
  if (!photos.length) {
    list.innerHTML = `<div class="xs muted" style="text-align:center;padding:8px">尚未导入现场照片</div>`;
    return;
  }
  list.innerHTML = photos
    .map(
      (ph, idx) => `
      <div class="photo-card" data-photo-id="${ph.id}">
        <div class="photo-thumb-wrap">
          <img class="photo-thumb" src="/api/photos/${ph.id}/thumb?r=${ph.rotation || 0}" style="transform:rotate(${ph.rotation || 0}deg)" alt="${esc(ph.caption)}" />
        </div>
        <div class="photo-controls">
          <div class="photo-bar">
            <label class="chk-inline xs">
              <input type="checkbox" class="ph-inc" ${ph.include_in_report ? "checked" : ""} /> 图${idx + 1} 入报告
            </label>
            <div class="photo-actions">
              <button class="btn-link ph-rot" title="顺时针旋转90°">旋转</button>
              <button class="btn-link ph-up" title="上移">↑</button>
              <button class="btn-link ph-down" title="下移">↓</button>
              <button class="btn-danger-text ph-del" title="删除">×</button>
            </div>
          </div>
          <input type="text" class="ph-cap" value="${esc(ph.caption)}" placeholder="输入照片说明（如：路面开裂、临空侧坍塌）" />
          <div class="photo-bar">
            <select class="ph-stage" style="width:82px;padding:2px 4px;font-size:11px">
              <option value="整治前" ${ph.stage === "整治前" ? "selected" : ""}>整治前</option>
              <option value="整治中" ${ph.stage === "整治中" ? "selected" : ""}>整治中</option>
              <option value="整治后" ${ph.stage === "整治后" ? "selected" : ""}>整治后</option>
            </select>
            <span class="xs muted">${esc(ph.filename.slice(0, 16))}</span>
          </div>
        </div>
      </div>`
    )
    .join("");

  list.querySelectorAll(".photo-card").forEach((card, idx) => {
    const pid = card.dataset.photoId;
    const ph = photos[idx];
    card.querySelector(".ph-inc").addEventListener("change", async (e) => {
      const res = await api(`/api/photos/${pid}`, {
        method: "PUT",
        body: JSON.stringify({ include_in_report: e.target.checked }),
      });
      photos[idx] = res.photo;
    });
    card.querySelector(".ph-cap").addEventListener("change", async (e) => {
      const res = await api(`/api/photos/${pid}`, {
        method: "PUT",
        body: JSON.stringify({ caption: e.target.value }),
      });
      photos[idx] = res.photo;
    });
    card.querySelector(".ph-stage").addEventListener("change", async (e) => {
      const res = await api(`/api/photos/${pid}`, {
        method: "PUT",
        body: JSON.stringify({ stage: e.target.value }),
      });
      photos[idx] = res.photo;
    });
    card.querySelector(".ph-rot").addEventListener("click", async () => {
      const nextRot = ((ph.rotation || 0) + 90) % 360;
      const res = await api(`/api/photos/${pid}`, { method: "PUT", body: JSON.stringify({ rotation: nextRot }) });
      photos[idx] = res.photo;
      renderPhotos();
    });
    card.querySelector(".ph-up").addEventListener("click", () => swapPhotos(idx, idx - 1));
    card.querySelector(".ph-down").addEventListener("click", () => swapPhotos(idx, idx + 1));
    card.querySelector(".ph-del").addEventListener("click", async () => {
      await api(`/api/photos/${pid}`, { method: "DELETE" });
      photos.splice(idx, 1);
      renderPhotos();
      showToast("已删除照片");
    });
  });
}

async function swapPhotos(i, j) {
  const photos = state.currentProject.photos;
  if (j < 0 || j >= photos.length) return;
  [photos[i], photos[j]] = [photos[j], photos[i]];
  await Promise.all(
    photos.map((ph, idx) => api(`/api/photos/${ph.id}`, { method: "PUT", body: JSON.stringify({ sort_order: idx + 1 }) }))
  );
  renderPhotos();
}

async function uploadFiles(fileList) {
  const p = state.currentProject;
  if (!p) return;
  for (const file of fileList) {
    const b64 = await new Promise((resolve, reject) => {
      const r = new FileReader();
      r.onload = () => resolve(r.result);
      r.onerror = reject;
      r.readAsDataURL(file);
    });
    try {
      const res = await api(`/api/projects/${p.id}/photos`, {
        method: "POST",
        body: JSON.stringify({ filename: file.name, data_base64: b64 }),
      });
      p.photos.push(res.photo);
    } catch (e) {
      showToast(`上传 ${file.name} 失败：${e.message}`);
    }
  }
  renderPhotos();
  showToast(`已导入 ${fileList.length} 张现场照片`);
}

// ---------- Measures ----------
function addMeasure(type) {
  const p = state.currentProject;
  if (!p) return;
  const id = "m_" + Math.random().toString(36).slice(2, 8);
  const templates = {
    concrete_pavement: {
      id, measure_type: "concrete_pavement", title: "水泥混凝土路面整治", enabled: true,
      config: { material: "C25普通", include_demolition: true, include_pouring: true, segments: [{ name: "整治段1", length_m: "20", width_m: "4.5", t_old_m: "0.20", t_new_m: "0.20" }] },
    },
    asphalt_pavement: {
      id, measure_type: "asphalt_pavement", title: "沥青路面＋水稳基层", enabled: true,
      config: { asphalt_spec: "7cm AC-16沥青混凝土面层", base_spec: "30cm水泥稳定碎石基层（5.5%水泥含量）", include_excavation: true, segments: [{ name: "K0+100", length_m: "10", width_m: "6.5", t_asphalt_m: "0.07", include_base: true, t_base_m: "0.30" }] },
    },
    retaining_wall: {
      id, measure_type: "retaining_wall", title: "路肩挡墙（TYS3-6）", enabled: true,
      config: { length_m: "10", section_code: "TYS3-6-3M", position: "临空外侧路肩墙", material: "C25片石混凝土", include_trench: false, trench_mode: "dims", trench_length_m: "10", trench_width_m: "", trench_depth_m: "", include_riprap: false, include_backfill: false, include_drain: false, include_rebar: false },
    },
    guardrail: {
      id, measure_type: "guardrail", title: "护栏工程", enabled: true,
      config: { rail_type: "P10", include_new: true, new_length_m: "12", wall_section_m2: "0.40", include_restore: false, restore_length_m: "0", include_posts: false, post_count: "6" },
    },
    culvert_well: {
      id, measure_type: "culvert_well", title: "圆管涵与沉砂井", enabled: true,
      config: { include_culvert: true, culvert_spec: "D1000", culvert_length_m: "8", include_bedding: false, include_culvert_exc: false, culvert_exc_m3: "", include_headwall: false, headwall_m3: "", include_well: true, well_mode: "qty", well_qty: "8", well_unit: "m³", well_l_m: "2.0", well_w_m: "1.8", well_h_m: "2.2", well_wall_m: "0.20", well_floor_m: "0.30" },
    },
    side_ditch: {
      id, measure_type: "side_ditch", title: "边沟/排水沟", enabled: true,
      config: { ditch_name: "边沟", ditch_type: "rect_c20", length_m: "30", b_m: "0.40", h_m: "0.40", t_m: "0.20", tb_m: "0.15", slope_m: "0", include_excavation: true, include_cover: false, cover_length_m: "", include_clean: false, clean_length_m: "" },
    },
    std_items: {
      id, measure_type: "std_items", title: "常用清单项（标准库）", enabled: true,
      config: { rows: [] },
    },
    emergency_slope: {
      id, measure_type: "emergency_slope", title: "边坡滑坡/危岩应急抢险", enabled: true,
      config: { excavator_shifts: "2", labor_days: "4", earth_vol_m3: "100", haul_distance_km: "5", traffic_fee: "2000", mobilization_fee: "2000" },
    },
  };
  p.measures.push(templates[type]);
  renderMeasures();
  scheduleRecalcAndSave();
}

function renderMeasures() {
  const p = state.currentProject;
  const wrap = document.getElementById("measuresContainer");
  const measures = p.measures || [];
  if (!measures.length) {
    wrap.innerHTML = `<div class="card xs muted" style="text-align:center">暂无工程措施卡片，请点击上方按钮按需添加（如 ＋水泥路面、＋挡墙），或在下方直接新增自定义费用项。</div>`;
    return;
  }

  wrap.innerHTML = measures.map((m, idx) => renderSingleMeasureCard(m, idx)).join("");
  bindMeasureEvents();
}

function renderSingleMeasureCard(m, idx) {
  const cfg = m.config || {};
  let bodyHtml = "";

  if (m.measure_type === "concrete_pavement") {
    const segs = cfg.segments || [];
    bodyHtml = `
      <div class="btn-row" style="justify-content:space-between;margin-bottom:6px">
        <div class="btn-row">
          <label class="xs muted">面层材料：</label>
          <select class="m-field" data-k="material" style="width:125px">
            ${["C25普通", "C25早强", "C30", "沥青", "自定义"].map((opt) => `<option value="${opt}" ${cfg.material === opt ? "selected" : ""}>${opt}</option>`).join("")}
          </select>
          <label class="chk-inline xs"><input type="checkbox" class="m-chk" data-k="include_demolition" ${cfg.include_demolition !== false ? "checked" : ""} /> 破除旧路面及清运</label>
          <label class="chk-inline xs"><input type="checkbox" class="m-chk" data-k="include_pouring" ${cfg.include_pouring !== false ? "checked" : ""} /> 新路面浇筑</label>
        </div>
        <button class="btn btn-outline btn-xs m-add-seg">＋ 添加一段</button>
      </div>
      <table class="seg-table">
        <thead><tr><th>段名/部位</th><th style="width:76px">长 L(m)</th><th style="width:72px">宽 W(m)</th><th style="width:76px">旧厚(m)</th><th style="width:76px">新厚(m)</th><th style="width:36px"></th></tr></thead>
        <tbody>
          ${segs.map((s, si) => `
            <tr data-seg="${si}">
              <td><input type="text" class="seg-inp" data-sk="name" value="${esc(s.name)}" placeholder="如花院子处" /></td>
              <td><input type="number" step="0.1" class="seg-inp num" data-sk="length_m" value="${esc(s.length_m)}" /></td>
              <td><input type="number" step="0.1" class="seg-inp num" data-sk="width_m" value="${esc(s.width_m)}" /></td>
              <td><input type="number" step="0.01" class="seg-inp num" data-sk="t_old_m" value="${esc(s.t_old_m ?? "0.20")}" /></td>
              <td><input type="number" step="0.01" class="seg-inp num" data-sk="t_new_m" value="${esc(s.t_new_m ?? "0.20")}" /></td>
              <td style="text-align:center"><button class="btn-danger-text m-del-seg" data-seg="${si}">×</button></td>
            </tr>`).join("")}
        </tbody>
      </table>
      <div class="wall-opt-row mt-6">
        <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_base" ${cfg.include_base ? "checked" : ""} /> 下设水泥稳定碎石基层</label>
        ${cfg.include_base ? `厚(m)<input type="number" step="0.05" class="m-field num" data-k="t_base_m" value="${esc(cfg.t_base_m || "0.20")}" />` : ""}
        <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_cushion" ${cfg.include_cushion ? "checked" : ""} /> 10cm级配碎石垫层</label>
      </div>`;
  } else if (m.measure_type === "asphalt_pavement") {
    const segs = cfg.segments || [];
    bodyHtml = `
      <div class="btn-row" style="justify-content:space-between;margin-bottom:6px">
        <div class="btn-row">
          <label class="chk-inline xs"><input type="checkbox" class="m-chk" data-k="include_excavation" ${cfg.include_excavation !== false ? "checked" : ""} /> 开挖清运</label>
          <input type="text" class="m-field" data-k="asphalt_spec" value="${esc(cfg.asphalt_spec || "7cm AC-16沥青混凝土面层")}" style="width:185px" />
          <input type="text" class="m-field" data-k="base_spec" value="${esc(cfg.base_spec || "30cm水泥稳定碎石基层（5.5%水泥含量）")}" style="width:210px" />
        </div>
        <button class="btn btn-outline btn-xs m-add-aseg">＋ 添加一处</button>
      </div>
      <table class="seg-table">
        <thead><tr><th>桩号/位置</th><th style="width:70px">长(m)</th><th style="width:70px">宽(m)</th><th style="width:74px">面层厚(m)</th><th style="width:72px">做水稳基层</th><th style="width:74px">基层厚(m)</th><th style="width:32px"></th></tr></thead>
        <tbody>
          ${segs.map((s, si) => `
            <tr data-seg="${si}">
              <td><input type="text" class="seg-inp" data-sk="name" value="${esc(s.name)}" placeholder="K4+230" /></td>
              <td><input type="number" step="0.1" class="seg-inp num" data-sk="length_m" value="${esc(s.length_m)}" /></td>
              <td><input type="number" step="0.1" class="seg-inp num" data-sk="width_m" value="${esc(s.width_m)}" /></td>
              <td><input type="number" step="0.01" class="seg-inp num" data-sk="t_asphalt_m" value="${esc(s.t_asphalt_m ?? "0.07")}" /></td>
              <td style="text-align:center"><input type="checkbox" class="seg-chk" data-sk="include_base" ${s.include_base ? "checked" : ""} /></td>
              <td><input type="number" step="0.05" class="seg-inp num" data-sk="t_base_m" value="${esc(s.t_base_m ?? "0.30")}" ${s.include_base ? "" : "disabled"} /></td>
              <td style="text-align:center"><button class="btn-danger-text m-del-seg" data-seg="${si}">×</button></td>
            </tr>`).join("")}
        </tbody>
      </table>`;
  } else if (m.measure_type === "retaining_wall") {
    const sections = state.meta.wall_sections || [];
    const curSec = sections.find((s) => s.code === cfg.section_code) || sections[0];
    const isCustom = cfg.section_code === "CUSTOM";
    bodyHtml = `
      <div class="wall-grid">
        <div>
          <span class="xs muted">挡墙长度 L(m)</span>
          <input type="number" step="0.1" class="m-field num" data-k="length_m" value="${esc(cfg.length_m)}" />
        </div>
        <div style="grid-column: span 2">
          <div style="display:flex;justify-content:space-between">
            <span class="xs muted">墙高与图集断面</span>
            <button class="btn-link m-view-atlas">查看断面原图</button>
          </div>
          <select class="m-field" data-k="section_code">
            ${sections.map((s) => `<option value="${s.code}" ${cfg.section_code === s.code ? "selected" : ""}>[${s.category}] ${s.atlas} · ${s.height_m ? s.height_m + "m" : "自定义"}（${s.code === "CUSTOM" ? "手填方量" : s.volume_per_m + " m³/m"}）</option>`).join("")}
          </select>
        </div>
        <div>
          <span class="xs muted">挡墙材料</span>
          <select class="m-field" data-k="material">
            ${["C25片石混凝土", "C25混凝土", "C20片石混凝土", "浆砌片石"].map((mt) => `<option value="${mt}" ${cfg.material === mt ? "selected" : ""}>${mt}</option>`).join("")}
          </select>
        </div>
      </div>
      <div class="wall-grid mt-6">
        <div style="grid-column: span 2">
          <span class="xs muted">挡墙位置</span>
          <select class="m-field" data-k="position">
            ${["临空外侧路肩墙", "临水侧路肩墙", "路堑内侧墙", "自定义位置"].map((pos) => `<option value="${pos}" ${cfg.position === pos ? "selected" : ""}>${pos}</option>`).join("")}
          </select>
        </div>
        ${isCustom ? `
          <div><span class="xs muted">自定义墙高(m)</span><input type="number" step="0.1" class="m-field num" data-k="custom_height_m" value="${esc(cfg.custom_height_m || "")}" /></div>
          <div><span class="xs muted">每延米方量(m³/m)</span><input type="number" step="0.01" class="m-field num" data-k="custom_vol_per_m" value="${esc(cfg.custom_vol_per_m || "")}" /></div>
        ` : `
          <div style="grid-column: span 2;align-self:end" class="xs muted">
            已选断面：<strong>${esc(curSec.volume_per_m)} m³/延米</strong>，参考墙底宽 <strong>${esc(curSec.base_width_m)} m</strong>
          </div>
        `}
      </div>
      <div class="wall-opt-box">
        <div class="wall-opt-row">
          <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_trench" ${cfg.include_trench ? "checked" : ""} /> 基槽开挖(默认不选)</label>
          ${cfg.include_trench ? `
            长<input type="number" step="0.1" class="m-field num" data-k="trench_length_m" value="${esc(cfg.trench_length_m ?? cfg.length_m)}" />
            宽<input type="number" step="0.01" class="m-field num" data-k="trench_width_m" value="${esc(cfg.trench_width_m || "")}" placeholder="${esc(curSec.base_width_m)}" />
            深<input type="number" step="0.05" class="m-field num" data-k="trench_depth_m" value="${esc(cfg.trench_depth_m || "")}" placeholder="0.80" />
            <button class="btn-link m-fill-trench" data-bw="${esc(curSec.base_width_m)}">填入参考底宽×0.8m</button>
          ` : ""}
        </div>
        <div class="wall-opt-row">
          <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_riprap" ${cfg.include_riprap ? "checked" : ""} /> 片石换填(含运)</label>
          ${cfg.include_riprap ? `
            长<input type="number" step="0.1" class="m-field num" data-k="riprap_length_m" value="${esc(cfg.riprap_length_m ?? cfg.length_m)}" />
            宽<input type="number" step="0.01" class="m-field num" data-k="riprap_width_m" value="${esc(cfg.riprap_width_m || "")}" />
            深<input type="number" step="0.1" class="m-field num" data-k="riprap_depth_m" value="${esc(cfg.riprap_depth_m || "")}" />
          ` : ""}
        </div>
        <div class="wall-opt-row">
          <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_backfill" ${cfg.include_backfill ? "checked" : ""} /> 墙背透水回填</label>
          ${cfg.include_backfill ? `方量(m³)<input type="number" step="0.1" class="m-field num" data-k="backfill_qty_m3" value="${esc(cfg.backfill_qty_m3 || "20")}" />` : ""}
          <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_drain" ${cfg.include_drain ? "checked" : ""} /> 泄水孔/反滤及沉降缝</label>
          <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_rebar" ${cfg.include_rebar ? "checked" : ""} /> HRB400钢筋</label>
          ${cfg.include_rebar ? `吨(t)<input type="number" step="0.1" class="m-field num" data-k="rebar_tons" value="${esc(cfg.rebar_tons || "1")}" />` : ""}
        </div>
      </div>`;
  } else if (m.measure_type === "guardrail") {
    const rails = state.meta.rail_types || [];
    const rt = cfg.rail_type || "P10";
    bodyHtml = `
      <div class="wall-opt-row">
        <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_new" ${cfg.include_new !== false ? "checked" : ""} /> 新建</label>
        <select class="m-field" data-k="rail_type" style="width:230px">
          ${rails.map((r) => `<option value="${r.code}" ${rt === r.code ? "selected" : ""}>${esc(r.label)}</option>`).join("")}
        </select>
        长度(m)<input type="number" step="0.5" class="m-field num" data-k="new_length_m" value="${esc(cfg.new_length_m || "0")}" />
        ${rt === "P72" ? `断面(m²/m)<input type="number" step="0.05" class="m-field num" data-k="wall_section_m2" value="${esc(cfg.wall_section_m2 || "0.40")}" />` : ""}
      </div>
      <div class="wall-opt-row mt-6">
        <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_restore" ${cfg.include_restore ? "checked" : ""} /> 既有护栏拆除恢复(m)</label>
        <input type="number" step="0.5" class="m-field num" data-k="restore_length_m" value="${esc(cfg.restore_length_m || "0")}" />
        <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_posts" ${cfg.include_posts ? "checked" : ""} /> 示警桩(根)</label>
        <input type="number" step="1" class="m-field num" data-k="post_count" value="${esc(cfg.post_count || "0")}" />
      </div>`;
  } else if (m.measure_type === "culvert_well") {
    const specs = state.meta.culvert_specs || [{ spec: "D1000", label: "D1000" }, { spec: "φ30", label: "φ30" }];
    const dimsMode = cfg.well_mode === "dims" && cfg.well_unit !== "处";
    bodyHtml = `
      <div class="wall-opt-row">
        <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_culvert" ${cfg.include_culvert !== false ? "checked" : ""} /> 钢筋砼圆管涵</label>
        <select class="m-field" data-k="culvert_spec" style="width:118px">
          ${specs.map((c) => `<option value="${esc(c.spec)}" ${cfg.culvert_spec === c.spec ? "selected" : ""}>${esc(c.label)}</option>`).join("")}
        </select>
        长(m)<input type="number" step="0.5" class="m-field num" data-k="culvert_length_m" value="${esc(cfg.culvert_length_m || "8")}" />
        <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_bedding" ${cfg.include_bedding ? "checked" : ""} /> C20垫层/管基</label>
      </div>
      <div class="wall-opt-row mt-6">
        <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_culvert_exc" ${cfg.include_culvert_exc ? "checked" : ""} /> 开挖回填(m³)</label>
        ${cfg.include_culvert_exc ? `<input type="number" step="0.5" class="m-field num" data-k="culvert_exc_m3" value="${esc(cfg.culvert_exc_m3 || "")}" />` : ""}
        <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_headwall" ${cfg.include_headwall ? "checked" : ""} /> 洞口八字墙/端墙(m³)</label>
        ${cfg.include_headwall ? `<input type="number" step="0.5" class="m-field num" data-k="headwall_m3" value="${esc(cfg.headwall_m3 || "")}" />` : ""}
      </div>
      <div class="wall-opt-box">
        <div class="wall-opt-row">
          <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_well" ${cfg.include_well ? "checked" : ""} /> 沉砂井</label>
          <select class="m-field" data-k="well_unit" style="width:120px">
            <option value="m³" ${cfg.well_unit !== "处" ? "selected" : ""}>C30矩形(按m³)</option>
            <option value="处" ${cfg.well_unit === "处" ? "selected" : ""}>小型(按处)</option>
          </select>
          ${cfg.well_unit !== "处" ? `<select class="m-field m-rerender" data-k="well_mode" style="width:120px">
            <option value="qty" ${!dimsMode ? "selected" : ""}>直接填方量</option>
            <option value="dims" ${dimsMode ? "selected" : ""}>按内净尺寸算</option>
          </select>` : ""}
          ${dimsMode ? "" : `数量<input type="number" step="0.5" class="m-field num" data-k="well_qty" value="${esc(cfg.well_qty || "1")}" />`}
        </div>
        ${dimsMode ? `<div class="wall-opt-row">
          内长<input type="number" step="0.1" class="m-field num" data-k="well_l_m" value="${esc(cfg.well_l_m || "2.0")}" />
          内宽<input type="number" step="0.1" class="m-field num" data-k="well_w_m" value="${esc(cfg.well_w_m || "1.8")}" />
          内高<input type="number" step="0.1" class="m-field num" data-k="well_h_m" value="${esc(cfg.well_h_m || "2.2")}" />
          壁厚<input type="number" step="0.05" class="m-field num" data-k="well_wall_m" value="${esc(cfg.well_wall_m || "0.20")}" />
          底板厚<input type="number" step="0.05" class="m-field num" data-k="well_floor_m" value="${esc(cfg.well_floor_m || "0.30")}" />
        </div>` : ""}
      </div>`;
  } else if (m.measure_type === "side_ditch") {
    const types = state.meta.ditch_types || [];
    const dt = types.find((d) => d.code === cfg.ditch_type) || types[0] || { shape: "rect" };
    const shape = dt.shape;
    const n = (v) => parseFloat(v) || 0;
    let perM = "";
    if (shape === "rect" || shape === "u") {
      const ow = n(cfg.b_m) + 2 * n(cfg.t_m), oh = n(cfg.h_m) + n(cfg.tb_m);
      perM = shape === "u" ? "按延米计价" : `圬工 ${(ow * oh - n(cfg.b_m) * n(cfg.h_m)).toFixed(3)} m³/m，开挖 ${(ow * oh).toFixed(3)} m³/m`;
    } else if (shape === "trap") {
      const lin = n(cfg.b_m) * n(cfg.tb_m) + 2 * n(cfg.t_m) * n(cfg.h_m) * Math.sqrt(1 + n(cfg.slope_m) ** 2) + 2 * n(cfg.t_m) * n(cfg.tb_m);
      perM = `圬工约 ${lin.toFixed(3)} m³/m`;
    }
    bodyHtml = `
      <div class="wall-grid">
        <div style="grid-column: span 2"><span class="xs muted">类型 / 断面形式</span>
          <select class="m-field m-ditch-type" data-k="ditch_type">
            ${types.map((d) => `<option value="${d.code}" ${cfg.ditch_type === d.code ? "selected" : ""}>${esc(d.label)}</option>`).join("")}
          </select></div>
        <div><span class="xs muted">名称</span>
          <select class="m-field" data-k="ditch_name">
            ${["边沟", "排水沟", "截水沟", "急流槽", "盲沟"].map((x) => `<option ${cfg.ditch_name === x ? "selected" : ""}>${x}</option>`).join("")}
          </select></div>
        <div><span class="xs muted">长度 L(m)</span><input type="number" step="0.5" class="m-field num" data-k="length_m" value="${esc(cfg.length_m || "")}" /></div>
      </div>
      ${shape === "clean" ? "" : `
      <div class="wall-grid mt-6">
        <div><span class="xs muted">${shape === "trap" ? "沟底宽" : "净宽"} b(m)</span><input type="number" step="0.05" class="m-field num" data-k="b_m" value="${esc(cfg.b_m)}" /></div>
        <div><span class="xs muted">净深 h(m)</span><input type="number" step="0.05" class="m-field num" data-k="h_m" value="${esc(cfg.h_m)}" /></div>
        <div><span class="xs muted">壁厚 t(m)</span><input type="number" step="0.05" class="m-field num" data-k="t_m" value="${esc(cfg.t_m)}" /></div>
        <div><span class="xs muted">${shape === "trap" ? "沟底铺砌厚" : "底板厚"}(m)</span><input type="number" step="0.05" class="m-field num" data-k="tb_m" value="${esc(cfg.tb_m)}" /></div>
        ${shape === "trap" ? `<div><span class="xs muted">边坡 1:m</span><input type="number" step="0.25" class="m-field num" data-k="slope_m" value="${esc(cfg.slope_m)}" /></div>` : ""}
      </div>
      <div class="section-hint">当前断面：${perM}。默认尺寸为常用断面暂估，请按通用图排水设计/现场实测修改。</div>
      <div class="wall-opt-row mt-6">
        <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_excavation" ${cfg.include_excavation !== false ? "checked" : ""} /> 开挖及清运</label>
        <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_cover" ${cfg.include_cover ? "checked" : ""} /> 钢筋砼盖板</label>
        ${cfg.include_cover ? `长(m)<input type="number" step="0.5" class="m-field num" data-k="cover_length_m" value="${esc(cfg.cover_length_m || cfg.length_m || "")}" />` : ""}
        <label class="chk-inline"><input type="checkbox" class="m-chk" data-k="include_clean" ${cfg.include_clean ? "checked" : ""} /> 既有沟清淤</label>
        ${cfg.include_clean ? `长(m)<input type="number" step="0.5" class="m-field num" data-k="clean_length_m" value="${esc(cfg.clean_length_m || "")}" />` : ""}
      </div>`}`;
  } else if (m.measure_type === "std_items") {
    const cat = state.meta.std_item_catalog || [];
    const byCode = {};
    cat.forEach((g) => g.items.forEach((it) => (byCode[it.code] = it)));
    const rows = cfg.rows || [];
    const dimLabels = { vol: ["长", "宽", "厚/高"], area: ["长", "宽"], len: ["长"], qty: [] };
    bodyHtml = `
      ${rows.length ? `<table class="seg-table std-table">
        <thead><tr><th>清单项目</th><th style="width:46px">单位</th><th style="width:96px">计量方式</th><th style="width:210px">工程量 / 尺寸(m)</th><th style="width:120px">备注</th><th style="width:30px"></th></tr></thead>
        <tbody>
          ${rows.map((r, ri) => {
            const it = byCode[r.code] || { name: r.code, unit: "", calc: "qty" };
            const dl = dimLabels[it.calc] || [];
            const mode = r.mode === "dims" && dl.length ? "dims" : "qty";
            return `<tr data-row="${ri}">
              <td><div class="std-name">${esc(it.name)}</div><div class="xs muted">${esc(r.code)} · ¥${esc(it.price)}/${esc(it.unit)}</div></td>
              <td style="text-align:center">${esc(it.unit)}</td>
              <td>${dl.length ? `<select class="std-mode"><option value="qty" ${mode === "qty" ? "selected" : ""}>直接填量</option><option value="dims" ${mode === "dims" ? "selected" : ""}>按尺寸算</option></select>` : `<span class="xs muted">直接填量</span>`}</td>
              <td>${mode === "dims" ? `<div class="dim-inputs">${dl.map((lab, di) => `<input type="number" step="0.01" class="std-inp num" data-rk="${["l", "w", "h"][di]}" value="${esc(r[["l", "w", "h"][di]] || "")}" placeholder="${lab}" title="${lab}" />`).join("×")}</div>`
                : `<input type="number" step="0.01" class="std-inp num" data-rk="qty" value="${esc(r.qty || "")}" placeholder="数量" />`}</td>
              <td><input type="text" class="std-inp" data-rk="note" value="${esc(r.note || "")}" placeholder="按实际收方" /></td>
              <td style="text-align:center"><button class="btn-danger-text std-del">×</button></td>
            </tr>`;
          }).join("")}
        </tbody>
      </table>` : `<div class="xs muted">从下方标准库选择清单项（路基、路面、养护、排水、涵洞、防护、护栏、交安设施、机械台班等）。</div>`}
      <div class="std-add-row">
        <select class="std-pick">
          <option value="">— 选择要添加的标准清单项 —</option>
          ${cat.map((g) => `<optgroup label="${esc(g.group)}">${g.items.map((it) => `<option value="${it.code}">${esc(it.name)}（¥${esc(it.price)}/${esc(it.unit)}）</option>`).join("")}</optgroup>`).join("")}
        </select>
        <button class="btn btn-primary btn-xs std-add">＋ 添加</button>
      </div>`;
  } else if (m.measure_type === "emergency_slope") {
    bodyHtml = `
      <div class="wall-grid">
        <div><span class="xs muted">挖机排危(台班)</span><input type="number" step="0.5" class="m-field num" data-k="excavator_shifts" value="${esc(cfg.excavator_shifts || "0")}" /></div>
        <div><span class="xs muted">人工排危(工日)</span><input type="number" step="0.5" class="m-field num" data-k="labor_days" value="${esc(cfg.labor_days || "0")}" /></div>
        <div><span class="xs muted">挖土石方(m³)</span><input type="number" step="1" class="m-field num" data-k="earth_vol_m3" value="${esc(cfg.earth_vol_m3 || "0")}" /></div>
        <div><span class="xs muted">总运距(km,含首1km)</span><input type="number" step="0.5" class="m-field num" data-k="haul_distance_km" value="${esc(cfg.haul_distance_km || "1")}" /></div>
        <div><span class="xs muted">交通组织措施费(元)</span><input type="number" step="100" class="m-field num" data-k="traffic_fee" value="${esc(cfg.traffic_fee || "0")}" /></div>
        <div><span class="xs muted">机械进出场费(元)</span><input type="number" step="100" class="m-field num" data-k="mobilization_fee" value="${esc(cfg.mobilization_fee || "0")}" /></div>
      </div>`;
  }

  return `
    <div class="measure-card" data-midx="${idx}">
      <div class="measure-head">
        <div class="measure-head-left">
          <input type="checkbox" class="m-enable" ${m.enabled !== false ? "checked" : ""} />
          <span>${esc(m.title)}</span>
        </div>
        <button class="btn-danger-text m-remove">移除卡片</button>
      </div>
      <div class="measure-body">${bodyHtml}</div>
    </div>`;
}

function bindMeasureEvents() {
  const measures = state.currentProject.measures;
  document.querySelectorAll(".measure-card").forEach((card) => {
    const idx = Number(card.dataset.midx);
    const m = measures[idx];

    card.querySelector(".m-enable").addEventListener("change", (e) => {
      m.enabled = e.target.checked;
      scheduleRecalcAndSave();
    });
    card.querySelector(".m-remove").addEventListener("click", () => {
      measures.splice(idx, 1);
      renderMeasures();
      scheduleRecalcAndSave();
    });

    card.querySelectorAll(".m-field").forEach((inp) => {
      const evt = inp.tagName === "SELECT" ? "change" : "input";
      inp.addEventListener(evt, () => {
        m.config[inp.dataset.k] = inp.value;
        if (inp.dataset.k === "ditch_type") {
          const dt = (state.meta.ditch_types || []).find((d) => d.code === inp.value);
          if (dt) Object.assign(m.config, { b_m: dt.b, h_m: dt.h, t_m: dt.t, tb_m: dt.tb, slope_m: dt.m });
          if (dt && dt.shape === "trap" && m.config.ditch_name === "边沟") m.config.ditch_name = "排水沟";
        }
        if (inp.tagName === "SELECT" || ["section_code", "b_m", "h_m", "t_m", "tb_m", "slope_m"].includes(inp.dataset.k)) {
          if (inp.tagName === "SELECT") renderMeasures();
          else {
            const hint = card.querySelector(".section-hint");
            if (hint) {
              clearTimeout(card._ht);
              card._ht = setTimeout(() => { renderMeasures(); }, 900);
            }
          }
        }
        scheduleRecalcAndSave();
      });
    });

    // 标准清单项
    const stdAdd = card.querySelector(".std-add");
    if (stdAdd) {
      stdAdd.addEventListener("click", () => {
        const code = card.querySelector(".std-pick").value;
        if (!code) return showToast("请先选择一个清单项");
        let it = null;
        (state.meta.std_item_catalog || []).forEach((g) => g.items.forEach((x) => { if (x.code === code) it = x; }));
        m.config.rows = m.config.rows || [];
        m.config.rows.push({ rid: "r" + Math.random().toString(36).slice(2, 7), code, mode: it && (it.calc === "vol" || it.calc === "area") ? "dims" : "qty", qty: "", l: "", w: "", h: "", note: "" });
        renderMeasures();
        scheduleRecalcAndSave();
      });
    }
    card.querySelectorAll(".std-table tr[data-row]").forEach((tr) => {
      const row = m.config.rows[Number(tr.dataset.row)];
      tr.querySelectorAll(".std-inp").forEach((inp) => inp.addEventListener("input", () => { row[inp.dataset.rk] = inp.value; scheduleRecalcAndSave(); }));
      const md = tr.querySelector(".std-mode");
      if (md) md.addEventListener("change", () => { row.mode = md.value; renderMeasures(); scheduleRecalcAndSave(); });
      tr.querySelector(".std-del").addEventListener("click", () => { m.config.rows.splice(Number(tr.dataset.row), 1); renderMeasures(); scheduleRecalcAndSave(); });
    });
    card.querySelectorAll(".m-chk").forEach((chk) => {
      chk.addEventListener("change", () => {
        m.config[chk.dataset.k] = chk.checked;
        renderMeasures();
        scheduleRecalcAndSave();
      });
    });

    const addSegBtn = card.querySelector(".m-add-seg");
    if (addSegBtn) {
      addSegBtn.addEventListener("click", () => {
        m.config.segments.push({ name: `整治段${m.config.segments.length + 1}`, length_m: "10", width_m: "4.5", t_old_m: "0.20", t_new_m: "0.20" });
        renderMeasures();
        scheduleRecalcAndSave();
      });
    }
    const addASegBtn = card.querySelector(".m-add-aseg");
    if (addASegBtn) {
      addASegBtn.addEventListener("click", () => {
        m.config.segments.push({ name: `K0+${(m.config.segments.length + 1) * 100}`, length_m: "10", width_m: "6.5", t_asphalt_m: "0.07", include_base: false, t_base_m: "0.30" });
        renderMeasures();
        scheduleRecalcAndSave();
      });
    }

    card.querySelectorAll(".seg-inp").forEach((inp) => {
      inp.addEventListener("input", () => {
        const si = Number(inp.closest("tr").dataset.seg);
        m.config.segments[si][inp.dataset.sk] = inp.value;
        scheduleRecalcAndSave();
      });
    });
    card.querySelectorAll(".seg-chk").forEach((chk) => {
      chk.addEventListener("change", () => {
        const si = Number(chk.closest("tr").dataset.seg);
        m.config.segments[si][chk.dataset.sk] = chk.checked;
        renderMeasures();
        scheduleRecalcAndSave();
      });
    });
    card.querySelectorAll(".m-del-seg").forEach((btn) => {
      btn.addEventListener("click", () => {
        const si = Number(btn.dataset.seg);
        m.config.segments.splice(si, 1);
        renderMeasures();
        scheduleRecalcAndSave();
      });
    });

    const viewAtlasBtn = card.querySelector(".m-view-atlas");
    if (viewAtlasBtn) viewAtlasBtn.addEventListener("click", () => openModal("modalAtlas"));

    const fillTrenchBtn = card.querySelector(".m-fill-trench");
    if (fillTrenchBtn) {
      fillTrenchBtn.addEventListener("click", () => {
        m.config.trench_length_m = m.config.length_m;
        m.config.trench_width_m = fillTrenchBtn.dataset.bw;
        m.config.trench_depth_m = "0.80";
        renderMeasures();
        scheduleRecalcAndSave();
      });
    }
  });
}

// ---------- Budget Table ----------
function renderBudgetTable() {
  const p = state.currentProject;
  const tbody = document.getElementById("budgetTableBody");
  const items = p.cost_items || [];
  if (!items.length) {
    tbody.innerHTML = `<tr><td colspan="9" class="muted" style="text-align:center;padding:16px">暂无预算项，请在上方输入工程尺寸或点击【＋ 新增费用项】</td></tr>`;
    return;
  }

  let seq = 0;
  tbody.innerHTML = items
    .map((c, idx) => {
      if (c.enabled) seq += 1;
      const isCustom = !c.source_key;
      return `
      <tr class="${c.enabled ? "" : "disabled-row"}" data-cidx="${idx}">
        <td style="text-align:center"><input type="checkbox" class="ci-en" ${c.enabled ? "checked" : ""} /></td>
        <td style="text-align:center">${c.enabled ? seq : "—"}</td>
        <td>
          <input type="text" class="ci-name" value="${esc(c.name)}" />
          <div class="qty-cell-meta">
            <span>${esc(c.formula_text || "")}</span>
            ${c.is_manual_qty ? `<span class="tag tag-manual">手动量</span>` : ""}
          </div>
        </td>
        <td><input type="text" class="ci-unit" value="${esc(c.unit)}" style="text-align:center" /></td>
        <td>
          <input type="number" step="0.01" class="ci-qty num" value="${esc(c.effective_qty)}" />
          ${c.is_manual_qty && !isCustom ? `<div class="qty-cell-meta"><span>公式:${esc(c.calc_qty)}</span><button class="btn-link ci-reset-qty">还原</button></div>` : ""}
        </td>
        <td>
          <input type="number" step="0.01" class="ci-price num" value="${esc(c.unit_price)}" />
          <div class="qty-cell-meta">
            ${c.price_locked ? `<span class="tag tag-lock">🔒人工价</span>` : `<span class="muted">默认库</span>`}
          </div>
        </td>
        <td class="num"><strong>${Number(c.amount || 0).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong></td>
        <td><input type="text" class="ci-rem" value="${esc(c.remark || "")}" /></td>
        <td style="text-align:center">${isCustom ? `<button class="btn-danger-text ci-del">×</button>` : ""}</td>
      </tr>`;
    })
    .join("");

  tbody.querySelectorAll("tr[data-cidx]").forEach((tr) => {
    const idx = Number(tr.dataset.cidx);
    const c = items[idx];

    tr.querySelector(".ci-en").addEventListener("change", (e) => {
      c.enabled = e.target.checked;
      scheduleRecalcAndSave();
    });
    tr.querySelector(".ci-name").addEventListener("change", (e) => {
      c.name = e.target.value;
      c.name_locked = true;
      scheduleRecalcAndSave();
    });
    tr.querySelector(".ci-unit").addEventListener("change", (e) => {
      c.unit = e.target.value;
      scheduleRecalcAndSave();
    });
    tr.querySelector(".ci-qty").addEventListener("change", (e) => {
      c.is_manual_qty = true;
      c.manual_qty = e.target.value;
      scheduleRecalcAndSave();
    });
    const resetBtn = tr.querySelector(".ci-reset-qty");
    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        c.is_manual_qty = false;
        c.manual_qty = c.calc_qty;
        scheduleRecalcAndSave();
      });
    }
    tr.querySelector(".ci-price").addEventListener("change", (e) => {
      c.unit_price = e.target.value;
      c.price_locked = true;
      c.price_source = "人工锁定价";
      scheduleRecalcAndSave();
    });
    tr.querySelector(".ci-rem").addEventListener("change", (e) => {
      c.remark = e.target.value;
      c.remark_locked = true;
      scheduleRecalcAndSave();
    });
    const delBtn = tr.querySelector(".ci-del");
    if (delBtn) {
      delBtn.addEventListener("click", () => {
        items.splice(idx, 1);
        scheduleRecalcAndSave();
      });
    }
  });
}

function renderFeeControls() {
  const p = state.currentProject;
  const fc = p.fee_config || {};
  const t = p.totals || {};

  document.getElementById("feeOrgEnabled").checked = fc.org_fee_enabled !== false;
  document.getElementById("feeOrgName").value = fc.org_fee_name || "安全文明施工费及施工组织费";
  document.getElementById("feeOrgMode").value = fc.org_fee_mode || "rate";
  document.getElementById("feeOrgRate").value = fc.org_fee_mode === "fixed" ? (fc.org_fee_fixed || "0") : (fc.org_fee_rate ?? "3");
  document.getElementById("feeOrgAmount").textContent = "¥" + Number(t.org_fee_amount || 0).toLocaleString("zh-CN", { minimumFractionDigits: 2 });

  document.getElementById("feeTaxEnabled").checked = fc.tax_enabled !== false;
  document.getElementById("feeTaxBase").value = fc.tax_base_mode || "direct_plus_org";
  document.getElementById("feeTaxRate").value = fc.tax_rate ?? "3";
  document.getElementById("feeTaxAmount").textContent = "¥" + Number(t.tax_amount || 0).toLocaleString("zh-CN", { minimumFractionDigits: 2 });

  document.getElementById("feeLumpEnabled").checked = !!fc.lump_override_enabled;
  document.getElementById("feeLumpAmount").value = fc.lump_override_amount || "";
}

function renderRightSummary() {
  const p = state.currentProject;
  const t = p.totals || {};
  const ms = p.measure_summary || {};

  document.getElementById("summaryGrandTotal").textContent = "¥" + (t.final_total_formatted || "0.00");
  document.getElementById("summaryRmbUpper").textContent = "人民币" + (t.rmb_uppercase || "零元整");
  document.getElementById("summaryWan").textContent = `约 ${t.final_total_wan || "0.00"} 万元${t.lump_override_enabled ? "（已启用包干控制价）" : ""}`;

  // Budget cap alert
  const capBox = document.getElementById("capAlertBox");
  if (t.cap_exceeded) {
    capBox.innerHTML = `⚠️ 概算超出控制价上限 ¥${t.budget_cap}，超额 ¥${t.cap_diff}（仅作预警提醒，不自动压价或删项）`;
    capBox.classList.remove("hidden");
  } else {
    capBox.classList.add("hidden");
  }

  // Warnings
  const warnBox = document.getElementById("calcWarnings");
  warnBox.innerHTML = (p.warnings || []).map((w) => `<div class="alert-banner warning">${esc(w)}</div>`).join("");

  // Structural alerts
  const structBox = document.getElementById("structuralAlertBox");
  structBox.innerHTML = (ms.structural_alerts || []).map((a) => `<div class="alert-banner info">${esc(a)}</div>`).join("");

  // Category breakdown
  const bd = document.getElementById("categoryBreakdown");
  const catEntries = Object.entries(t.category_totals || {});
  let html = catEntries
    .map(([k, v]) => `<div class="breakdown-row"><span>${esc(k)}</span><span class="num">¥${Number(v).toLocaleString("zh-CN", { minimumFractionDigits: 2 })}</span></div>`)
    .join("");
  html += `<div class="breakdown-row"><span>实体工程费小计</span><span class="num"><strong>¥${Number(t.direct_total || 0).toLocaleString("zh-CN", { minimumFractionDigits: 2 })}</strong></span></div>`;
  if (t.org_fee_enabled) {
    html += `<div class="breakdown-row"><span>${esc(t.org_fee_name)}</span><span class="num">¥${Number(t.org_fee_amount || 0).toLocaleString("zh-CN", { minimumFractionDigits: 2 })}</span></div>`;
  }
  if (t.tax_enabled) {
    html += `<div class="breakdown-row"><span>税金（${esc(t.tax_rate)}%）</span><span class="num">¥${Number(t.tax_amount || 0).toLocaleString("zh-CN", { minimumFractionDigits: 2 })}</span></div>`;
  }
  html += `<div class="breakdown-row total"><span>工程概算合计</span><span class="num">¥${esc(t.final_total_formatted || "0.00")}</span></div>`;
  bd.innerHTML = html;

  // Formula trace
  const ft = document.getElementById("formulaTraceList");
  const enabledItems = (p.cost_items || []).filter((c) => c.enabled);
  ft.innerHTML = enabledItems
    .map((c) => `<div class="formula-item"><strong>${esc(c.name)}</strong><br />${esc(c.formula_text || c.effective_qty + c.unit)} × ${esc(c.unit_price)} = <strong>¥${esc(c.amount)}</strong></div>`)
    .join("") || `<div class="xs muted">暂无已勾选工程项</div>`;
}

// ---------- DeepSeek AI Photo Analysis ----------
async function handleAnalyzePhotos() {
  const p = state.currentProject;
  if (!p) return;
  const checkedIds = (p.photos || []).filter((ph) => ph.include_in_report).map((ph) => ph.id);
  const box = document.getElementById("aiPhotoDraftBox");
  box.classList.remove("hidden");
  box.innerHTML = `<span class="xs muted">正在调用 DeepSeek 分析勾选照片（仅发送所选照片，不估算尺寸）...</span>`;

  const res = await api(`/api/projects/${p.id}/ai/analyze-photos`, {
    method: "POST",
    body: JSON.stringify({ photo_ids: checkedIds }),
  });
  if (!res.ok) {
    box.innerHTML = `<div class="alert-banner warning" style="margin:0">${esc(res.error)}</div>`;
    return;
  }
  const r = res.result;
  box.innerHTML = `
    <div class="xs"><strong>候选病害描述草稿：</strong>${esc(r.suggested_problem_text || "")}</div>
    <div class="xs mt-6"><strong>建议措施（待确认）：</strong>${esc((r.suggested_measures || []).join("、"))}</div>
    <div class="xs muted mt-6">待人工核实：${esc((r.unverified_facts || []).join("、"))}</div>
    <div class="btn-row mt-6">
      <button class="btn btn-primary btn-xs" id="btnApplyAiPhotoDraft">采纳病害描述与图注</button>
      <button class="btn btn-outline btn-xs" id="btnDismissAiDraft">忽略</button>
    </div>`;
  document.getElementById("btnApplyAiPhotoDraft").addEventListener("click", async () => {
    if (r.suggested_problem_text) {
      p.problem_desc = r.suggested_problem_text;
      document.getElementById("projProblemDesc").value = p.problem_desc;
    }
    for (const f of r.photo_findings || []) {
      const target = (p.photos || []).find((ph) => ph.id === f.photo_id);
      if (target && f.description) {
        const up = await api(`/api/photos/${target.id}`, {
          method: "PUT",
          body: JSON.stringify({ caption: f.description, ai_finding: f.description }),
        });
        Object.assign(target, up.photo);
      }
    }
    renderPhotos();
    scheduleRecalcAndSave(true);
    box.classList.add("hidden");
    showToast("已采纳 AI 候选描述与图注（金额与尺寸不受影响）");
  });
  document.getElementById("btnDismissAiDraft").addEventListener("click", () => box.classList.add("hidden"));
}


// ---------- 收方单 / 验收单：可编辑 Word 排版（V2.1） ----------
function rmbUpper(n) {
  if (n == null || isNaN(n)) return "";
  const digit = ["零", "壹", "贰", "叁", "肆", "伍", "陆", "柒", "捌", "玖"];
  const unit = [["元", "万", "亿"], ["", "拾", "佰", "仟"]];
  const cents = Math.round(Math.abs(n) * 100);
  let s = "";
  const jiao = Math.floor(cents / 10) % 10, fen = cents % 10;
  if (jiao) s += digit[jiao] + "角";
  if (fen) s += (jiao ? "" : "零") + digit[fen] + "分";
  s = s || "整";
  let m = Math.floor(cents / 100);
  let intPart = "";
  for (let i = 0; i < unit[0].length && m > 0; i++) {
    let part = "";
    for (let j = 0; j < unit[1].length && m > 0; j++) {
      part = digit[m % 10] + unit[1][j] + part;
      m = Math.floor(m / 10);
    }
    intPart = part.replace(/(零.)*零$/, "").replace(/^$/, "零") + unit[0][i] + intPart;
  }
  intPart = intPart.replace(/(零.)*零元/, "元").replace(/(零.)+/g, "零");
  if (!intPart) return s === "整" ? "零元整" : s.replace(/^零/, "");
  return intPart + (s === "整" ? "整" : s);
}
function numOf(v) {
  const x = parseFloat(String(v == null ? "" : v).replace(/[,，\s]/g, ""));
  return isFinite(x) ? x : null;
}
function money2(x) {
  return x == null ? "" : x.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
function enabledItems(p) {
  return (p.cost_items || []).filter((c) => c.enabled);
}
function defaultFieldDoc(p) {
  const items = enabledItems(p);
  return {
    content: `${p.name || ""}工程量现场收方`,
    calc_rows: items.map((c) => ({ part: "", item: c.name, formula: String(c.formula_text || "").includes("=") ? String(c.formula_text).split("=")[0].trim() : (c.formula_text || ""), unit: c.unit, qty: c.effective_qty, remark: "现场实测" })),
    settle_rows: items.map((c) => ({ name: c.name, unit: c.unit, qty: c.effective_qty, price: c.unit_price })),
    conclusion: "经建设单位、监督单位、施工单位现场共同测量，上述工程量属实。",
  };
}
function defaultAcceptDoc(p) {
  return { people: "", time: "", rows: enabledItems(p).map((c) => ({ name: c.name, unit: c.unit, price: c.unit_price, design_qty: c.effective_qty, accept_qty: "" })), opinion: "" };
}
const FORM_KEY = { field: "field_doc", acceptance: "acceptance_doc" };
function formDoc(kind, materialize) {
  const p = state.currentProject;
  const ci = p.contract_info || {};
  if (ci[FORM_KEY[kind]]) return ci[FORM_KEY[kind]];
  const d = kind === "field" ? defaultFieldDoc(p) : defaultAcceptDoc(p);
  if (materialize) {
    p.contract_info = Object.assign({}, ci, { [FORM_KEY[kind]]: d });
  }
  return d;
}
function formProjName(p) {
  let n = p.name || "";
  if (!/^(涪陵区|李渡街道)/.test(n)) n = "涪陵区李渡街道" + n;
  return n.endsWith("工程") ? n : n + "工程";
}
const ceCell = (val, k, cls = "") => `<td contenteditable="true" spellcheck="false" class="ce ${cls}" data-k="${k}">${esc(val == null ? "" : val)}</td>`;
function renderFieldPage() {
  const p = state.currentProject;
  const fd = formDoc("field", false);
  const saved = !!(p.contract_info || {}).field_doc;
  document.getElementById("fieldPage").innerHTML = `
    <div class="form-state xs">${saved ? "已按本页修改内容保存（预算再变化不会自动改本单；需要时右键“按最新预算重新生成”）" : "当前内容按最新预算自动生成，修改任何一格后即保存为本单内容"}</div>
    <div class="wp-title form-title">现场收方记录单</div>
    <table class="word-table form-head">
      <tr><th style="width:200px">工程名称</th><td>${esc(formProjName(p))}</td></tr>
      <tr><th>工程内容、部位、签证事项</th><td contenteditable="true" spellcheck="false" class="ce" data-f="content">${esc(fd.content || "")}</td></tr>
    </table>
    <div class="form-h">一、现场收方简图</div>
    <div class="sketch-box">（现场测量示意图，可手绘或粘贴照片）</div>
    <div class="form-h">二、工程量计算表</div>
    <table class="word-table" data-tbl="calc_rows">
      <thead><tr><th style="width:50px">序号</th><th style="width:70px">部位</th><th>计算项目</th><th style="width:140px">计算式</th><th style="width:48px">单位</th><th style="width:74px">工程量</th><th style="width:84px">备注</th></tr></thead>
      <tbody>${(fd.calc_rows || []).map((r, i) => `<tr data-i="${i}"><td class="c">${i + 1}</td>${ceCell(r.part, "part", "c")}${ceCell(r.item, "item")}${ceCell(r.formula, "formula")}${ceCell(r.unit, "unit", "c")}${ceCell(r.qty, "qty", "r")}${ceCell(r.remark, "remark")}</tr>`).join("")}</tbody>
    </table>
    <div class="form-h">三、结算价格</div>
    <table class="word-table" data-tbl="settle_rows">
      <thead><tr><th style="width:50px">序号</th><th>工程项目</th><th style="width:48px">单位</th><th style="width:96px">结算工程量</th><th style="width:96px">单价（元）</th><th style="width:116px">金额（元）</th></tr></thead>
      <tbody>${(fd.settle_rows || []).map((r, i) => `<tr data-i="${i}"><td class="c">${i + 1}</td>${ceCell(r.name, "name")}${ceCell(r.unit, "unit", "c")}${ceCell(r.qty, "qty", "r")}${ceCell(r.price, "price", "r")}<td class="r amt"></td></tr>`).join("")}
        <tr class="total"><td></td><td>结算合计</td><td></td><td></td><td></td><td class="r" id="fdTotal"></td></tr></tbody>
    </table>
    <p class="form-line">结算金额（小写）：¥<span id="fdTotalSmall"></span>元　（大写）：人民币<span id="fdTotalBig"></span></p>
    <div class="form-h">四、收方结论</div>
    <div class="form-text ce" contenteditable="true" spellcheck="false" data-f="conclusion">${esc(fd.conclusion || "")}</div>
    <div class="form-h">五、签认栏</div>
    <table class="word-table sig-table"><tr><td>建设单位：</td><td>监督单位：</td><td>施工单位：</td></tr>
      <tr><td class="r">年　　月　　日</td><td class="r">年　　月　　日</td><td class="r">年　　月　　日</td></tr></table>`;
  updateFormTotals("field");
}
function renderAcceptPage() {
  const p = state.currentProject;
  const ad = formDoc("acceptance", false);
  const ci = p.contract_info || {};
  const saved = !!ci.acceptance_doc;
  let title = /^李渡街道/.test(p.name || "") ? p.name : "李渡街道" + (p.name || "");
  if (!title.endsWith("工程")) title += "工程";
  document.getElementById("acceptPage").innerHTML = `
    <div class="form-state xs">${saved ? "已按本页修改内容保存（预算再变化不会自动改本单；需要时右键“按最新预算重新生成”）" : "当前内容按最新预算自动生成，填写验收工程量后即保存为本单内容"}</div>
    <div class="wp-title form-title">${esc(title)}验收单</div>
    <div class="form-meta">
      <div>验收人员：<span class="ce inline" contenteditable="true" spellcheck="false" data-f="people">${esc(ad.people || "")}</span></div>
      <div>施工单位：${esc(ci.contractor_name || "")}</div>
      <div>验收时间：<span class="ce inline" contenteditable="true" spellcheck="false" data-f="time">${esc(ad.time || "")}</span></div>
      <div>工程地点：${esc(p.location || "")}</div>
    </div>
    <table class="word-table" data-tbl="rows">
      <thead><tr><th style="width:50px">序号</th><th>项目名称</th><th style="width:48px">单位</th><th style="width:82px">单价（元）</th><th style="width:84px">设计工程量</th><th style="width:84px">验收工程量</th><th style="width:96px">总价（元）</th></tr></thead>
      <tbody>${(ad.rows || []).map((r, i) => `<tr data-i="${i}"><td class="c">${i + 1}</td>${ceCell(r.name, "name")}${ceCell(r.unit, "unit", "c")}${ceCell(r.price, "price", "r")}${ceCell(r.design_qty, "design_qty", "r")}${ceCell(r.accept_qty, "accept_qty", "r fill")}<td class="r amt"></td></tr>`).join("")}
        <tr class="total"><td></td><td>合计</td><td></td><td></td><td></td><td></td><td class="r" id="adTotal"></td></tr></tbody>
    </table>
    <div class="form-h">验收意见</div>
    <div class="form-text ce" contenteditable="true" spellcheck="false" data-f="opinion">${esc(ad.opinion || "")}</div>
    <table class="word-table sig-table noborder"><tr><td>建设单位（签字）：</td><td>村（社区）（签字）：</td><td>施工单位（签字）：</td></tr>
      <tr><td class="r">年　月　日</td><td class="r">年　月　日</td><td class="r">年　月　日</td></tr></table>`;
  updateFormTotals("acceptance");
}
function updateFormTotals(kind) {
  const doc = formDoc(kind, false);
  if (kind === "field") {
    let total = 0;
    document.querySelectorAll('#fieldPage table[data-tbl="settle_rows"] tbody tr[data-i]').forEach((tr) => {
      const r = doc.settle_rows[Number(tr.dataset.i)];
      const q = numOf(r.qty), pr = numOf(r.price);
      const amt = q != null && pr != null ? Math.round(q * pr * 100) / 100 : null;
      if (amt != null) total += amt;
      tr.querySelector(".amt").textContent = money2(amt);
    });
    total = Math.round(total * 100) / 100;
    document.getElementById("fdTotal").textContent = money2(total);
    document.getElementById("fdTotalSmall").textContent = money2(total);
    document.getElementById("fdTotalBig").textContent = rmbUpper(total);
  } else {
    let total = 0, any = false;
    document.querySelectorAll('#acceptPage table[data-tbl="rows"] tbody tr[data-i]').forEach((tr) => {
      const r = doc.rows[Number(tr.dataset.i)];
      const q = numOf(r.accept_qty), pr = numOf(r.price);
      const amt = q != null && pr != null ? Math.round(q * pr * 100) / 100 : null;
      if (amt != null) { total += amt; any = true; }
      tr.querySelector(".amt").textContent = money2(amt);
    });
    document.getElementById("adTotal").textContent = any ? money2(Math.round(total * 100) / 100) : "";
  }
}
function renderFormPages() {
  if (!state.currentProject) return;
  renderFieldPage();
  renderAcceptPage();
}
function emptyFormRow(tbl) {
  return tbl === "calc_rows" ? { part: "", item: "", formula: "", unit: "", qty: "", remark: "" }
    : tbl === "settle_rows" ? { name: "", unit: "", qty: "", price: "" }
    : { name: "", unit: "", price: "", design_qty: "", accept_qty: "" };
}
function saveFormSoon() {
  clearTimeout(state.saveTimer);
  state.saveTimer = setTimeout(() => saveCurrentProject(true), 800);
}
async function exportCompanion(kind) {
  const p = state.currentProject;
  if (!p) return;
  p.contract_info = readContractInfo();
  clearTimeout(state.saveTimer);
  await saveCurrentProject(true);
  const res = await api(`/api/projects/${p.id}/export/companion`, { method: "POST", body: JSON.stringify({ kind }) });
  const fresh = await api(`/api/projects/${p.id}`);
  p.snapshots = fresh.project.snapshots;
  renderDocsView();
  switchDocTab("companion");
  showExportBanner("companionExportResult", res);
  document.getElementById("companionExportResult").scrollIntoView({ block: "nearest" });
}

// ---------- Docs Preview & Export View ----------
const CT_FIELDS = [
  ["ctContractor", "contractor_name"], ["ctAddress", "contractor_address"], ["ctLegal", "contractor_legal"],
  ["ctPhone", "contractor_phone"], ["ctCredit", "contractor_credit_code"], ["ctBank", "contractor_bank"],
  ["ctAccount", "contractor_account"], ["ctDays", "contract_days"], ["ctPriceMode", "price_mode"],
  ["ctPayDays", "pay_days"], ["ctContent", "content"],
];
const CONTRACTOR_KEYS = ["contractor_name", "contractor_address", "contractor_legal", "contractor_phone", "contractor_credit_code", "contractor_bank", "contractor_account"];
function contractorList() {
  try {
    return JSON.parse((state.meta.settings || {}).contractors || "[]") || [];
  } catch (e) {
    return [];
  }
}
function renderContractorPick() {
  const sel = document.getElementById("ctPick");
  const list = contractorList();
  sel.innerHTML = `<option value="">— 选择常用施工单位（自动填入地址、电话、账户）${list.length ? "" : "：可在项目列表导入旧合同自动获取"} —</option>` +
    list.map((c, i) => `<option value="${i}">${esc(c.contractor_name || "")}</option>`).join("");
}
function readContractInfo() {
  const ci = Object.assign({}, (state.currentProject && state.currentProject.contract_info) || {});
  CT_FIELDS.forEach(([elId, key]) => (ci[key] = document.getElementById(elId).value.trim()));
  return ci;
}
function renderDocsView() {
  const p = state.currentProject;
  if (!p) return;

  // Report Preview（Word 排版）
  document.getElementById("docStyleSelect").value = p.doc_style || "简洁领导版";
  document.getElementById("prevUnitName").textContent = p.dept_name || "重庆市涪陵区李渡街道社区事务服务中心";
  const docType = p.doc_type || "请示";
  document.getElementById("prevReportTitle").textContent = p.name.endsWith("方案") ? `关于${p.name}的${docType}` : `关于${p.name}方案的${docType}`;
  document.getElementById("prevRecipient").textContent = (p.recipient || "李渡街道办事处") + "：";
  renderReportPaper();

  const incPhotos = (p.photos || []).filter((ph) => ph.include_in_report);
  document.getElementById("prevPhotoGrid").innerHTML = incPhotos.length
    ? incPhotos.slice(0, 6).map((ph, i) => `<figure><img src="/api/photos/${ph.id}/thumb" style="transform:rotate(${ph.rotation || 0}deg)" /><figcaption>图${i + 1} ${esc(ph.caption)}</figcaption></figure>`).join("")
    : `<div class="xs muted">（未勾选插入照片：在【工程与预算】左侧照片上勾选“入报告”）</div>`;
  document.getElementById("prevClosing").innerHTML = `
    <p class="wp-para-static">${docType === "请示" ? "妥否，请批示。" : "特此报告。"}</p>
    <p class="wp-para-static">附件：1.现场照片</p>
    <p class="wp-para-static wp-att2">2.${esc(p.name)}工程预算清单</p>
    <div class="wp-sign">${esc(p.dept_name || "")}<br />${esc(p.doc_date || "")}</div>`;

  const enabled = (p.cost_items || []).filter((c) => c.enabled);
  const t = p.totals || {};
  document.getElementById("prevBudgetTable").innerHTML = `
    <div class="wp-table-title">${esc(p.name)}工程预算清单</div>
    <table class="word-table">
      <thead><tr><th style="width:52px">序号</th><th>工程项目</th><th style="width:64px">单位</th><th style="width:96px">工程量</th><th style="width:104px">单价（元）</th><th style="width:120px">金额（元）</th></tr></thead>
      <tbody>
        ${enabled.map((c, i) => `<tr><td class="c">${i + 1}</td><td>${esc(c.name)}</td><td class="c">${esc(c.unit)}</td><td class="r">${esc(c.effective_qty)}</td><td class="r">${esc(c.unit_price)}</td><td class="r">${esc(c.amount)}</td></tr>`).join("")}
        ${t.org_fee_enabled ? `<tr><td class="c">${enabled.length + 1}</td><td>${esc(t.org_fee_name)}</td><td class="c">项</td><td class="r">1</td><td class="r">—</td><td class="r">${esc(t.org_fee_amount)}</td></tr>` : ""}
        ${t.tax_enabled ? `<tr><td class="c">${enabled.length + (t.org_fee_enabled ? 2 : 1)}</td><td>税金（${esc(t.tax_rate)}%）</td><td class="c">项</td><td class="r">1</td><td class="r">—</td><td class="r">${esc(t.tax_amount)}</td></tr>` : ""}
        <tr class="total"><td></td><td>合计（人民币${esc(t.rmb_uppercase)}）</td><td></td><td></td><td></td><td class="r">${esc(t.final_total_formatted)}</td></tr>
      </tbody>
    </table>`;

  // Party Committee Agenda fields
  const autoAg = p.auto_agenda || {};
  const draftAg = p.agenda_draft || {};
  document.getElementById("agTitle").value = draftAg.title || autoAg.title || "";
  document.getElementById("agDept").value = (p.dept_name || "李渡街道社区事务服务中心").replace("重庆市涪陵区人民政府", "").replace("重庆市涪陵区", "");
  document.getElementById("agProposer").value = p.proposer || (state.meta.settings || {}).default_proposer || "";
  const now = new Date();
  document.getElementById("agDate").value = draftAg.submit_date || `${now.getFullYear()}.${String(now.getMonth() + 1).padStart(2, "0")}.${String(now.getDate()).padStart(2, "0")}`;
  document.getElementById("agBg").value = draftAg.background || autoAg.background || "";
  document.getElementById("agBasics").value = draftAg.basics || autoAg.basics || "";
  document.getElementById("agSuggestion").value = draftAg.suggestion || autoAg.suggestion || "";

  // Companion contract fields
  const ci = p.contract_info || {};
  CT_FIELDS.forEach(([elId, key]) => (document.getElementById(elId).value = ci[key] || ""));
  if (!ci.contract_days) document.getElementById("ctDays").value = (p.construction_org && p.construction_org.work_days) || "10";
  if (!ci.price_mode) document.getElementById("ctPriceMode").value = "暂定价";
  renderContractorPick();
  renderFormPages();

  // Snapshots
  const snaps = p.snapshots || [];
  document.getElementById("snapshotHistoryList").innerHTML = snaps.length
    ? snaps.map((s) => `
      <div class="snapshot-item">
        <div>
          <strong>${esc(s.title)}</strong>
          <div class="xs muted">${esc(s.created_at)} · 金额 ¥${esc(s.total_amount)}</div>
        </div>
        <div class="btn-row">
          <a class="btn btn-outline btn-xs" href="/api/exports/download?path=${encodeURIComponent(s.file_path)}">下载Word</a>
          ${s.pdf_path ? `<a class="btn btn-outline btn-xs" href="/api/exports/download?path=${encodeURIComponent(s.pdf_path)}">下载PDF</a>` : ""}
        </div>
      </div>`).join("")
    : `<div class="xs muted">尚未生成导出记录</div>`;
}

async function exportReport() {
  const p = state.currentProject;
  if (!p) return;
  const btn = document.getElementById("btnDoExportReport");
  btn.disabled = true;
  try {
    clearTimeout(state.saveTimer);
    clearTimeout(state.calcTimer);
    // 正文只认用户真正改过的文字（draft），屏幕上没刷新的旧自动正文不会被当成“手工修改”
    await saveCurrentProject(true); // 先保存并按最新尺寸重算（同时刷新自动正文）
    if (!draftParas(p)) renderReportPaper();
    if (isDraftStale(p)) {
      if (confirm("预算或工程量修改过，正文里的数字可能还是旧的。\n\n【确定】先用最新数据重新生成正文再导出（手工改的正文会被替换）\n【取消】按现在的正文导出")) {
        p.report_draft = {};
        await saveCurrentProject(true);
        renderReportPaper();
      }
    }
    const paras = reportParas(p);
    const res = await api(`/api/projects/${p.id}/export/report`, {
      method: "POST",
      body: JSON.stringify({ paragraphs: paras, export_pdf: document.getElementById("chkExportReportPdf").checked }),
    });
    const fresh = await api(`/api/projects/${p.id}`);
    p.snapshots = fresh.project.snapshots;
    renderDocsView();
    switchDocTab("report");
    showExportBanner("reportExportResult", res);
  } catch (e) {
    const el = document.getElementById("reportExportResult");
    el.classList.remove("hidden");
    el.classList.add("error");
    el.textContent = "导出失败：" + e.message;
  } finally {
    btn.disabled = false;
  }
}

function showExportBanner(elId, res) {
  const el = document.getElementById(elId);
  el.classList.remove("hidden", "error");
  el.innerHTML = `
    <div>
      ✅ 已成功生成：<strong>${esc(res.docx_name)}</strong>
      ${res.pdf_path ? `<span class="tag tag-mat">含 PDF</span>` : ""}
      ${res.pdf_message ? `<div class="xs">${esc(res.pdf_message)}</div>` : ""}
    </div>
    <div class="btn-row">
      <button class="btn btn-primary btn-xs" onclick="openExportFile('${esc(res.docx_path.replace(/\\/g, "\\\\"))}')">用 Word 打开</button>
      <a class="btn btn-outline btn-xs" href="/api/exports/download?path=${encodeURIComponent(res.docx_path)}">另存一份</a>
      ${res.pdf_path ? `<a class="btn btn-secondary btn-xs" href="/api/exports/download?path=${encodeURIComponent(res.pdf_path)}">下载 PDF</a>` : ""}
      <button class="btn btn-outline btn-xs" onclick="openExportDir('${esc(res.docx_path.replace(/\\/g, "\\\\"))}')">在文件夹中定位</button>
    </div>`;
}

window.openExportDir = async function (fpath) {
  await api("/api/open-folder", { method: "POST", body: JSON.stringify({ path: fpath }) });
};

// ---------- Price Library & Settings ----------
async function loadPrices() {
  const res = await api("/api/prices");
  state.prices = res.prices || [];
  renderPriceLibrary();
}

function renderPriceLibrary() {
  const tbody = document.getElementById("priceLibraryBody");
  const q = (document.getElementById("priceSearch").value || "").trim().toLowerCase();
  const tf = document.getElementById("priceTypeFilter").value;
  const catSel = document.getElementById("priceCatFilter");
  const cats = [...new Set(state.prices.map((p) => p.category).filter(Boolean))];
  const curCat = catSel.value;
  catSel.innerHTML = `<option value="">全部类别</option>` + cats.map((c) => `<option ${c === curCat ? "selected" : ""}>${esc(c)}</option>`).join("");
  const list = state.prices.filter(
    (pr) =>
      (!tf || pr.price_type === tf) &&
      (!curCat || pr.category === curCat) &&
      (!q || `${pr.code} ${pr.name} ${pr.category} ${pr.spec || ""}`.toLowerCase().includes(q))
  );
  document.getElementById("priceCount").textContent = `共 ${state.prices.length} 项，显示 ${list.length} 项`;
  tbody.innerHTML = list
    .map(
      (pr) => `
      <tr data-code="${esc(pr.code)}">
        <td><strong>${esc(pr.code)}</strong></td>
        <td><span class="tag ${pr.price_type === "comprehensive" ? "tag-comp" : "tag-mat"}">${pr.price_type === "comprehensive" ? "施工综合单价" : "材料信息价"}</span></td>
        <td>${esc(pr.category)}</td>
        <td><input type="text" class="pr-name" value="${esc(pr.name)}" title="${esc(pr.name)}" /></td>
        <td><input type="text" class="pr-unit" value="${esc(pr.unit)}" style="text-align:center" /></td>
        <td><input type="number" step="0.01" class="pr-price num" value="${esc(pr.price)}" /></td>
        <td><input type="text" class="pr-period" value="${esc(pr.period)}" /></td>
        <td class="xs muted">${esc(pr.source)}${pr.spec ? " · " + esc(pr.spec) : ""}</td>
        <td>
          <div class="row-actions"><button class="btn btn-outline btn-xs pr-save">保存</button><button class="btn-danger-text pr-del">删除</button></div>
        </td>
      </tr>`
    )
    .join("") || `<tr><td colspan="9" class="muted" style="text-align:center;padding:24px">没有符合条件的价格项</td></tr>`;

  tbody.querySelectorAll("tr[data-code]").forEach((tr) => {
    const code = tr.dataset.code;
    const orig = state.prices.find((x) => x.code === code);
    tr.querySelector(".pr-save").addEventListener("click", async () => {
      await api("/api/prices", {
        method: "POST",
        body: JSON.stringify({
          ...orig,
          name: tr.querySelector(".pr-name").value,
          unit: tr.querySelector(".pr-unit").value,
          price: tr.querySelector(".pr-price").value,
          period: tr.querySelector(".pr-period").value,
        }),
      });
      showToast(`已更新价格 ${code}`);
      loadPrices();
    });
    tr.querySelector(".pr-del").addEventListener("click", async () => {
      if (!confirm(`删除价格项 ${code}？`)) return;
      await api(`/api/prices/${code}`, { method: "DELETE" });
      loadPrices();
    });
  });
}

// ---------- 信息价下载 / 导入 预览 ----------
function showPricePreview(res) {
  state.pricePreview = res;
  const msg = document.getElementById("pricePreviewMsg");
  msg.className = "alert-banner " + (res.ok ? "info" : "warning");
  msg.style.display = "block";
  msg.textContent = res.message || "";
  document.getElementById("pricePreviewPeriod").value = res.period || "";
  document.getElementById("pricePreviewSource").value = res.source_url ? `重庆工程造价信息 ${res.source_url}`.slice(0, 150) : "重庆工程造价信息";
  const cands = (res.candidates || []).filter((c) => c.exists);
  document.getElementById("pricePreviewBody").innerHTML =
    cands
      .map((c, i) => {
        const oldP = parseFloat(c.old_price) || 0;
        const newP = parseFloat(c.new_price) || 0;
        const diff = oldP ? ((newP - oldP) / oldP) * 100 : 0;
        const okDefault = c.unit_ok !== false && newP > 0;
        return `<tr data-i="${i}">
          <td><input type="checkbox" class="pp-chk" ${okDefault ? "checked" : ""} /></td>
          <td>${esc(c.code)}</td>
          <td>${esc(c.name)}${c.region_fuling ? ' <span class="tag tag-mat">涪陵</span>' : ""}</td>
          <td>${esc(c.unit)}${c.unit_ok === false ? `<div class="xs" style="color:#c2410c">文件单位：${esc(c.doc_unit)}</div>` : ""}</td>
          <td class="num">${esc(c.old_price || "-")}</td>
          <td class="num"><input type="number" step="0.01" class="pp-price num" value="${esc(c.new_price)}" style="width:96px" />
            ${oldP ? `<div class="xs ${diff >= 0 ? "price-up" : "price-down"}">${diff >= 0 ? "+" : ""}${diff.toFixed(1)}%</div>` : ""}</td>
          <td class="xs muted" title="${esc(c.row_text)}">${esc((c.row_text || "").slice(0, 60))}</td>
        </tr>`;
      })
      .join("") || `<tr><td colspan="7" class="muted" style="text-align:center;padding:20px">未识别到可更新的材料价</td></tr>`;
  state.pricePreviewRows = cands;
  document.getElementById("pricePreviewAll").checked = true;
  document.getElementById("btnApplyPriceUpdates").disabled = !cands.length;
  openModal("modalPricePreview");
}

async function applyPricePreview() {
  const period = document.getElementById("pricePreviewPeriod").value.trim();
  const source = document.getElementById("pricePreviewSource").value.trim();
  const updates = [];
  document.querySelectorAll("#pricePreviewBody tr[data-i]").forEach((tr) => {
    if (!tr.querySelector(".pp-chk").checked) return;
    const c = state.pricePreviewRows[Number(tr.dataset.i)];
    const price = parseFloat(tr.querySelector(".pp-price").value);
    if (c && price > 0) updates.push({ code: c.code, price, period, source });
  });
  if (!updates.length) return showToast("没有勾选任何价格");
  const res = await api("/api/prices/apply-updates", { method: "POST", body: JSON.stringify({ updates }) });
  closeModal("modalPricePreview");
  await loadPrices();
  const el = document.getElementById("priceRefreshBanner");
  el.classList.remove("hidden", "error");
  el.textContent = `已更新 ${res.applied} 项材料信息价${period ? "（" + period + "）" : ""}。施工综合单价未改动；已有项目中的单价不会自动改变。`;
}

function readFileAsDataURL(file) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(fr.result);
    fr.onerror = () => reject(fr.error);
    fr.readAsDataURL(file);
  });
}

function fillSettingsForm() {
  const s = state.meta.settings || {};
  document.getElementById("setBaseUrl").value = s.deepseek_base_url || "https://api.deepseek.com";
  document.getElementById("setModel").value = s.deepseek_model || "deepseek-flash";
  document.getElementById("setDistrict").value = s.default_district || "重庆市涪陵区李渡街道";
  document.getElementById("setDeptName").value = s.default_dept_name || "重庆市涪陵区李渡街道社区事务服务中心";
  document.getElementById("setRecipient").value = s.default_recipient || "李渡街道办事处";
  document.getElementById("setProposer").value = s.default_proposer || "";
  document.getElementById("setOwnerName").value = s.owner_name || "重庆市涪陵区人民政府李渡街道办事处";
  document.getElementById("setOwnerAddress").value = s.owner_address || "重庆市涪陵区李渡街道致远路36号";
  document.getElementById("setOwnerPhone").value = s.owner_phone || "023-72101660";
  document.getElementById("setCustomFunding").value = s.custom_funding_sources || "";
  const badge = document.getElementById("apiKeyMaskBadge");
  badge.textContent = state.meta.has_api_key ? `已加密保存 ${state.meta.api_key_masked}` : "未配置";
  badge.className = "tag " + (state.meta.has_api_key ? "tag-mat" : "tag-lock");
  document.getElementById("setPriceSources").value = s.price_source_urls || state.meta.default_price_source_urls || "";
  document.getElementById("setPriceTax").value = s.price_tax_inclusive === "0" ? "0" : "1";
  document.getElementById("aboutVersion").textContent = state.meta.app_version || "2.0.0";
  document.getElementById("aboutDeveloper").textContent = state.meta.app_developer || "misslsf";
}

// ---------- Merged Party Committee Agenda ----------
async function openMergedAgendaModal() {
  await loadProjects();
  const box = document.getElementById("mergedProjectChecks");
  box.innerHTML = state.projects
    .map(
      (p) => `
      <label class="chk-inline" style="justify-content:space-between;width:100%">
        <span><input type="checkbox" class="mg-chk" value="${p.id}" /> <strong>${esc(p.name)}</strong>（${esc(p.funding_source)}）</span>
        <span class="num">¥${esc(p.final_total_formatted)}</span>
      </label>`
    )
    .join("");
  const now = new Date();
  const mgP = document.getElementById("mgProposer");
  if (!mgP.value) mgP.value = (state.meta.settings || {}).default_proposer || "";
  document.getElementById("mgDate").value = `${now.getFullYear()}.${String(now.getMonth() + 1).padStart(2, "0")}.${String(now.getDate()).padStart(2, "0")}`;
  document.getElementById("mergedPreviewArea").classList.add("hidden");
  document.getElementById("mergedExportResult").classList.add("hidden");
  openModal("modalMergedAgenda");
}

// ---------- Bind All Static Events ----------
function bindStaticEvents() {
  document.querySelectorAll(".nav-btn").forEach((b) =>
    b.addEventListener("click", () => {
      if ((b.dataset.view === "workspace" || b.dataset.view === "docs") && !state.currentProject) {
        if (state.projects.length) {
          openProject(state.projects[0].id).then(() => {
            if (b.dataset.view === "docs") switchView("docs");
          });
        } else {
          showToast("请先新建一个整治项目");
        }
        return;
      }
      switchView(b.dataset.view);
    })
  );

  document.querySelectorAll("[data-close-modal]").forEach((b) =>
    b.addEventListener("click", () => closeModal(b.dataset.closeModal))
  );
  document.getElementById("btnAtlasQuick").addEventListener("click", () => openModal("modalAtlas"));

  // New project
  document.getElementById("btnOpenNewProject").addEventListener("click", () => {
    document.getElementById("newProjName").value = "";
    document.getElementById("newProjLocation").value = "";
    openModal("modalNewProject");
  });
  document.getElementById("btnConfirmNewProject").addEventListener("click", async () => {
    const name = document.getElementById("newProjName").value.trim() || "新建农村公路整治项目";
    const location = document.getElementById("newProjLocation").value.trim();
    const funding_source = document.getElementById("newProjFunding").value;
    const doc_type = document.getElementById("newProjDocType").value || "请示";
    const res = await api("/api/projects", {
      method: "POST",
      body: JSON.stringify({ name, location, funding_source, doc_type, scenario: state.selectedScenario }),
    });
    closeModal("modalNewProject");
    showToast("项目创建成功");
    await loadProjects();
    openProject(res.project.id);
  });

  // Workspace project header bindings
  const bindProjInput = (id, field) => {
    document.getElementById(id).addEventListener("input", (e) => {
      if (!state.currentProject) return;
      state.currentProject[field] = e.target.value;
      scheduleRecalcAndSave();
    });
  };
  bindProjInput("projNameInput", "name");
  bindProjInput("projLocationInput", "location");
  bindProjInput("projDocType", "doc_type");
  bindProjInput("projFunding", "funding_source");
  bindProjInput("projDateInput", "doc_date");
  bindProjInput("projCapInput", "budget_cap");
  bindProjInput("projProblemDesc", "problem_desc");

  // Construction org
  const bindOrg = (id, key) => {
    document.getElementById(id).addEventListener("input", (e) => {
      if (!state.currentProject) return;
      state.currentProject.construction_org = state.currentProject.construction_org || {};
      state.currentProject.construction_org[key] = e.target.value;
      scheduleRecalcAndSave();
    });
  };
  bindOrg("orgTrafficMode", "traffic_mode");
  bindOrg("orgWorkDays", "work_days");
  bindOrg("orgCuringDays", "curing_days");
  bindOrg("orgDetour", "detour");
  bindOrg("orgOpenCond", "open_condition");

  document.getElementById("btnInsertSnippet").addEventListener("click", () => {
    const snips = state.meta.construction_snippets || [];
    if (!snips.length || !state.currentProject) return;
    const text = snips[state.snippetIdx % snips.length];
    state.snippetIdx += 1;
    state.currentProject.construction_org = state.currentProject.construction_org || {};
    state.currentProject.construction_org.open_condition = text;
    document.getElementById("orgOpenCond").value = text;
    scheduleRecalcAndSave();
  });

  // Workspace action buttons
  document.getElementById("btnSaveProject").addEventListener("click", () => saveCurrentProject(false));
  document.getElementById("btnGoReport").addEventListener("click", async () => {
    await saveCurrentProject(true);
    switchView("docs");
    switchDocTab("report");
  });
  document.getElementById("btnGoAgenda").addEventListener("click", async () => {
    await saveCurrentProject(true);
    switchView("docs");
    switchDocTab("agenda");
  });
  document.getElementById("btnJumpSyncAgenda").addEventListener("click", async () => {
    await saveCurrentProject(true);
    switchView("docs");
    switchDocTab("agenda");
    document.getElementById("btnSyncAgendaFromProject").click();
  });
  document.getElementById("btnRightExportReport").addEventListener("click", () => document.getElementById("btnGoReport").click());
  document.getElementById("btnRightExportAgenda").addEventListener("click", () => document.getElementById("btnGoAgenda").click());
  document.getElementById("btnRightExportCompanion").addEventListener("click", async () => {
    await saveCurrentProject(true);
    switchView("docs");
    switchDocTab("companion");
  });
  document.getElementById("btnOpenExportFolder").addEventListener("click", () => openExportDir(""));

  // Photos upload & dropzone
  const fileInp = document.getElementById("photoFileInput");
  fileInp.addEventListener("change", (e) => {
    if (e.target.files.length) uploadFiles(e.target.files);
    e.target.value = "";
  });
  const dz = document.getElementById("photoDropzone");
  dz.addEventListener("click", () => fileInp.click());
  dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("dragover"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
  dz.addEventListener("drop", (e) => {
    e.preventDefault();
    dz.classList.remove("dragover");
    if (e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files);
  });
  document.getElementById("btnAnalyzePhotos").addEventListener("click", handleAnalyzePhotos);

  // Measure add buttons
  document.querySelectorAll("[data-add-measure]").forEach((b) =>
    b.addEventListener("click", () => addMeasure(b.dataset.addMeasure))
  );

  // Add custom cost item
  document.getElementById("btnAddCustomCost").addEventListener("click", () => {
    if (!state.currentProject) return;
    state.currentProject.cost_items.push({
      id: "ci_custom_" + Math.random().toString(36).slice(2, 8),
      source_key: null,
      category: "其他工程",
      name: "新增费用项目",
      unit: "项",
      calc_qty: "1.00",
      is_manual_qty: true,
      manual_qty: "1.00",
      effective_qty: "1.00",
      formula_text: "自定义费用项",
      unit_price: "0.00",
      price_locked: true,
      enabled: true,
      remark: "",
      sort_order: state.currentProject.cost_items.length + 1,
    });
    scheduleRecalcAndSave();
  });

  // Save & apply budget templates
  document.getElementById("btnSaveBudgetTpl").addEventListener("click", async () => {
    const p = state.currentProject;
    if (!p) return;
    const name = prompt("请输入自定义清单模板名称：", `${p.name}清单模板`);
    if (!name) return;
    await api("/api/budget-templates", {
      method: "POST",
      body: JSON.stringify({ name, items: p.cost_items, fee_config: p.fee_config }),
    });
    showToast("已保存为自定义清单模板");
  });
  document.getElementById("btnApplyBudgetTpl").addEventListener("click", async () => {
    const res = await api("/api/budget-templates");
    const tpls = res.templates || [];
    const box = document.getElementById("budgetTplList");
    box.innerHTML = tpls.length
      ? tpls.map((t, i) => `
        <div class="snapshot-item">
          <div><strong>${esc(t.name)}</strong><div class="xs muted">${t.items.length} 个费用项 · ${esc(t.created_at)}</div></div>
          <button class="btn btn-primary btn-xs" data-tpl-idx="${i}">套用到当前项目</button>
        </div>`).join("")
      : `<div class="xs muted">尚未保存自定义模板，可先点击【存为模板】保存当前预算清单。</div>`;
    box.querySelectorAll("[data-tpl-idx]").forEach((b) =>
      b.addEventListener("click", () => {
        const tpl = tpls[Number(b.dataset.tplIdx)];
        tpl.items.forEach((it) => {
          state.currentProject.cost_items.push({
            id: "ci_tpl_" + Math.random().toString(36).slice(2, 8),
            source_key: null,
            category: it.category || "其他工程",
            name: it.name,
            unit: it.unit,
            calc_qty: "1.00",
            is_manual_qty: true,
            manual_qty: "1.00",
            effective_qty: "1.00",
            formula_text: "来自自定义模板",
            unit_price: it.unit_price,
            price_locked: true,
            enabled: true,
            remark: it.remark || "",
            sort_order: state.currentProject.cost_items.length + 1,
          });
        });
        closeModal("modalBudgetTpl");
        scheduleRecalcAndSave(true);
        showToast(`已套用模板【${tpl.name}】`);
      })
    );
    openModal("modalBudgetTpl");
  });

  // Fee controls
  const bindFee = (id, fn) => {
    document.getElementById(id).addEventListener("change", (e) => {
      if (!state.currentProject) return;
      state.currentProject.fee_config = state.currentProject.fee_config || {};
      fn(state.currentProject.fee_config, e.target);
      scheduleRecalcAndSave();
    });
  };
  bindFee("feeOrgEnabled", (fc, el) => (fc.org_fee_enabled = el.checked));
  bindFee("feeOrgName", (fc, el) => (fc.org_fee_name = el.value));
  bindFee("feeOrgMode", (fc, el) => (fc.org_fee_mode = el.value));
  bindFee("feeOrgRate", (fc, el) => {
    if (fc.org_fee_mode === "fixed") fc.org_fee_fixed = el.value;
    else fc.org_fee_rate = el.value;
  });
  bindFee("feeTaxEnabled", (fc, el) => (fc.tax_enabled = el.checked));
  bindFee("feeTaxBase", (fc, el) => (fc.tax_base_mode = el.value));
  bindFee("feeTaxRate", (fc, el) => (fc.tax_rate = el.value));
  bindFee("feeLumpEnabled", (fc, el) => (fc.lump_override_enabled = el.checked));
  bindFee("feeLumpAmount", (fc, el) => (fc.lump_override_amount = el.value));

  // Docs sub-tabs
  document.querySelectorAll(".doc-tab[data-doctab]").forEach((t) =>
    t.addEventListener("click", () => switchDocTab(t.dataset.doctab))
  );

  // Report editing & export
  document.getElementById("docStyleSelect").addEventListener("change", (e) => {
    if (!state.currentProject) return;
    state.currentProject.doc_style = e.target.value;
    scheduleRecalcAndSave();
  });
  document.getElementById("btnResetReportText").addEventListener("click", () => {
    if (!state.currentProject) return;
    if (draftParas(state.currentProject) && !confirm("将用最新工程量和金额重新生成正文，手工修改的文字会被替换。继续吗？")) return;
    regenerateReportText();
  });

  // Word 排版页：正文编辑、回车分段、纯文本粘贴、右键菜单
  const wpBody = document.getElementById("wpBody");
  wpBody.addEventListener("input", onPaperEdited);
  wpBody.addEventListener("keydown", (e) => {
    const para = e.target.closest(".wp-para");
    if (!para) return;
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      const sel = window.getSelection();
      const tail = document.createRange();
      tail.selectNodeContents(para);
      if (sel.rangeCount) tail.setStart(sel.getRangeAt(0).endContainer, sel.getRangeAt(0).endOffset);
      const frag = tail.extractContents();
      const np = insertParagraph(para, "after");
      np.appendChild(frag);
      const r = document.createRange();
      r.setStart(np, 0);
      r.collapse(true);
      sel.removeAllRanges();
      sel.addRange(r);
      onPaperEdited();
    } else if (e.key === "Backspace" && !para.innerText.trim() && wpBody.querySelectorAll(".wp-para").length > 1) {
      e.preventDefault();
      const prev = para.previousElementSibling;
      para.remove();
      if (prev) {
        prev.focus();
        const r = document.createRange();
        r.selectNodeContents(prev);
        r.collapse(false);
        window.getSelection().removeAllRanges();
        window.getSelection().addRange(r);
      }
      onPaperEdited();
    }
  });
  wpBody.addEventListener("paste", (e) => {
    e.preventDefault();
    const text = (e.clipboardData || window.clipboardData).getData("text/plain").replace(/\r/g, "");
    document.execCommand("insertText", false, text.replace(/\n+/g, ""));
  });
  document.getElementById("prevRecipient").addEventListener("input", (e) => {
    if (!state.currentProject) return;
    state.currentProject.recipient = e.target.innerText.replace(/[：:]\s*$/, "").trim();
    clearTimeout(state.saveTimer);
    state.saveTimer = setTimeout(() => saveCurrentProject(true), 900);
  });
  document.getElementById("wordCanvas").addEventListener("contextmenu", (e) => {
    if (!state.currentProject) return;
    e.preventDefault();
    const para = e.target.closest(".wp-para");
    const hasSel = !!String(window.getSelection() || "").trim();
    const dt = state.currentProject.doc_type || "请示";
    const last = lastExportPath("report");
    const items = [];
    if (para) {
      items.push(
        { label: "在上方插入段落", action: () => { insertParagraph(para, "before"); onPaperEdited(); } },
        { label: "在下方插入段落", action: () => { insertParagraph(para, "after"); onPaperEdited(); } },
        { label: "删除本段", danger: true, action: () => { para.remove(); if (!wpBody.querySelector(".wp-para")) insertParagraph(null); onPaperEdited(); } },
        "-",
        { label: "复制", hint: "Ctrl+C", disabled: !hasSel, action: () => document.execCommand("copy") },
        { label: "粘贴", hint: "Ctrl+V", action: async () => {
            try {
              const t = await navigator.clipboard.readText();
              para.focus();
              document.execCommand("insertText", false, t.replace(/\r?\n+/g, ""));
            } catch (err) {
              showToast("请用 Ctrl+V 粘贴");
            }
          } },
        "-"
      );
    } else {
      items.push({ label: "在正文末尾添加段落", action: () => { insertParagraph(null); onPaperEdited(); } }, "-");
    }
    items.push(
      { label: "用最新预算数据重新生成正文", action: () => document.getElementById("btnResetReportText").click() },
      { label: `${dt === "请示" ? "改为“报告”" : "改为“请示”"}`, action: () => {
          const p = state.currentProject;
          p.doc_type = dt === "请示" ? "报告" : "请示";
          document.getElementById("projDocType").value = p.doc_type;
          scheduleRecalcAndSave(true);
          renderDocsView();
        } },
      "-",
      { label: `导出${dt} Word（含预算清单）`, action: () => exportReport() },
      { label: "用 Word 打开最近导出的文件", disabled: !last, action: () => openExportFile(last) },
      { label: "打开导出文件夹", action: () => api("/api/open-folder", { method: "POST", body: "{}" }) }
    );
    showCtxMenu(e.clientX, e.clientY, items);
  });
  document.getElementById("btnAiPolishReport").addEventListener("click", async () => {
    const p = state.currentProject;
    const paras = document.getElementById("reportBodyEditor").value.split(/\n+/).map((x) => x.trim()).filter(Boolean);
    showToast("正在调用 DeepSeek 润色正文...");
    const res = await api(`/api/projects/${p.id}/ai/polish-report`, {
      method: "POST",
      body: JSON.stringify({ paragraphs: paras }),
    });
    if (!res.ok) {
      const el = document.getElementById("reportExportResult");
      el.classList.remove("hidden");
      el.classList.add("error");
      el.textContent = res.error;
      return;
    }
    p.report_draft = { paragraphs: res.result.paragraphs, fingerprint: p.data_fingerprint };
    renderReportPaper();
    await saveCurrentProject(true);
    showToast("已完成 DeepSeek 公文润色，请人工核对后导出");
  });
  document.getElementById("btnDoExportReport").addEventListener("click", () => exportReport());

  // Party Committee Agenda actions
  document.getElementById("btnSyncAgendaFromProject").addEventListener("click", async () => {
    const p = state.currentProject;
    await saveCurrentProject(true);
    const ag = state.currentProject.auto_agenda || {};
    state.currentProject.agenda_draft = {};
    document.getElementById("agTitle").value = ag.title || "";
    document.getElementById("agBg").value = ag.background || "";
    document.getElementById("agBasics").value = ag.basics || "";
    document.getElementById("agSuggestion").value = ag.suggestion || "";
    showToast("已同步最新项目工程量与金额到议题表");
  });
  document.getElementById("btnAiDraftAgenda").addEventListener("click", async () => {
    const p = state.currentProject;
    const baseline = {
      background: document.getElementById("agBg").value,
      basics: document.getElementById("agBasics").value,
      suggestion: document.getElementById("agSuggestion").value,
    };
    showToast("正在调用 DeepSeek 润色党工委议题...");
    const res = await api(`/api/projects/${p.id}/ai/draft-agenda`, {
      method: "POST",
      body: JSON.stringify({ baseline }),
    });
    if (!res.ok) {
      const el = document.getElementById("agendaExportResult");
      el.classList.remove("hidden");
      el.classList.add("error");
      el.textContent = res.error;
      return;
    }
    document.getElementById("agBg").value = res.result.background;
    document.getElementById("agBasics").value = res.result.basics;
    document.getElementById("agSuggestion").value = res.result.suggestion;
    showToast("已更新 AI 润色议题草稿");
  });
  document.getElementById("btnDoExportAgenda").addEventListener("click", async () => {
    const p = state.currentProject;
    const agenda = {
      title: document.getElementById("agTitle").value,
      dept: document.getElementById("agDept").value,
      proposer: document.getElementById("agProposer").value,
      submit_date: document.getElementById("agDate").value,
      background: document.getElementById("agBg").value,
      basics: document.getElementById("agBasics").value,
      suggestion: document.getElementById("agSuggestion").value,
    };
    p.agenda_draft = agenda;
    await saveCurrentProject(true);
    const res = await api("/api/export/party-agenda", {
      method: "POST",
      body: JSON.stringify({
        project_ids: [p.id],
        agenda,
        export_pdf: document.getElementById("chkExportAgendaPdf").checked,
      }),
    });
    await openProject(p.id);
    switchView("docs");
    switchDocTab("agenda");
    showExportBanner("agendaExportResult", res);
  });

  // Companion exports
  document.querySelectorAll("[data-export-companion]").forEach((btn) =>
    btn.addEventListener("click", () => exportCompanion(btn.dataset.exportCompanion))
  );

  // 收方单 / 验收单：切换、编辑、右键
  document.querySelectorAll(".form-switch [data-form]").forEach((b) =>
    b.addEventListener("click", () => {
      document.querySelectorAll(".form-switch [data-form]").forEach((x) => x.classList.toggle("active", x === b));
      document.getElementById("fieldPage").classList.toggle("hidden", b.dataset.form !== "field");
      document.getElementById("acceptPage").classList.toggle("hidden", b.dataset.form !== "acceptance");
    })
  );
  const formCanvas = document.getElementById("formCanvas");
  formCanvas.addEventListener("input", (e) => {
    const el = e.target.closest("[contenteditable]");
    if (!el || !state.currentProject) return;
    const kind = el.closest(".form-page").id === "fieldPage" ? "field" : "acceptance";
    const doc = formDoc(kind, true);
    if (el.dataset.f) doc[el.dataset.f] = el.innerText.replace(/\n+$/, "");
    else {
      const tbl = el.closest("table").dataset.tbl;
      const row = doc[tbl][Number(el.closest("tr").dataset.i)];
      row[el.dataset.k] = el.innerText.trim();
    }
    updateFormTotals(kind);
    const st = el.closest(".form-page").querySelector(".form-state");
    if (st) st.textContent = "已按本页修改内容保存（预算再变化不会自动改本单；需要时右键“按最新预算重新生成”）";
    saveFormSoon();
  });
  formCanvas.addEventListener("keydown", (e) => {
    const el = e.target.closest("td[contenteditable], span[contenteditable]");
    if (el && e.key === "Enter") e.preventDefault(); // 表格单元格内不换行
  });
  formCanvas.addEventListener("paste", (e) => {
    const el = e.target.closest("[contenteditable]");
    if (!el) return;
    e.preventDefault();
    const t = (e.clipboardData || window.clipboardData).getData("text/plain");
    document.execCommand("insertText", false, el.dataset.f ? t : t.replace(/\r?\n+/g, " "));
  });
  formCanvas.addEventListener("contextmenu", (e) => {
    const page = e.target.closest(".form-page");
    if (!page || !state.currentProject) return;
    e.preventDefault();
    const kind = page.id === "fieldPage" ? "field" : "acceptance";
    const label = kind === "field" ? "现场收方记录单" : "工程验收单";
    const exportKind = kind === "field" ? "field_measurement" : "acceptance";
    const tr = e.target.closest("tbody tr[data-i]");
    const tbl = tr && tr.closest("table").dataset.tbl;
    const items = [];
    if (tr) {
      const i = Number(tr.dataset.i);
      const edit = (fn) => () => { const d = formDoc(kind, true); fn(d[tbl]); renderFormPages(); saveFormSoon(); };
      items.push(
        { label: "在上方插入行", action: edit((rows) => rows.splice(i, 0, emptyFormRow(tbl))) },
        { label: "在下方插入行", action: edit((rows) => rows.splice(i + 1, 0, emptyFormRow(tbl))) },
        { label: "删除本行", danger: true, action: edit((rows) => rows.splice(i, 1)) },
        "-"
      );
    } else {
      const t = e.target.closest("table[data-tbl]");
      if (t) items.push({ label: "在表格末尾添加一行", action: () => { const d = formDoc(kind, true); d[t.dataset.tbl].push(emptyFormRow(t.dataset.tbl)); renderFormPages(); saveFormSoon(); } }, "-");
    }
    if (kind === "field") {
      items.push({ label: "结算工程量 = 计算表工程量（按项目名称对应）", action: () => {
        const d = formDoc("field", true);
        d.settle_rows.forEach((sr) => { const c = d.calc_rows.find((r) => r.item === sr.name); if (c) sr.qty = c.qty; });
        renderFormPages(); saveFormSoon();
      } });
    } else {
      items.push({ label: "验收工程量 = 设计工程量（全部填入）", action: () => {
        const d = formDoc("acceptance", true);
        d.rows.forEach((r) => { if (!r.accept_qty) r.accept_qty = r.design_qty; });
        renderFormPages(); saveFormSoon();
      } });
    }
    items.push(
      { label: `按最新预算重新生成${label}`, action: () => {
          if (!confirm(`将按当前预算清单重新生成${label}，本单已修改的内容会被替换。继续吗？`)) return;
          const p = state.currentProject;
          const ci = Object.assign({}, p.contract_info || {});
          delete ci[FORM_KEY[kind]];
          p.contract_info = ci;
          renderFormPages(); saveFormSoon();
        } },
      "-",
      { label: `导出${label} Word`, action: () => exportCompanion(exportKind) },
      { label: "用 Word 打开最近导出的文件", disabled: !lastExportPath(exportKind), action: () => openExportFile(lastExportPath(exportKind)) },
      { label: "打开导出文件夹", action: () => api("/api/open-folder", { method: "POST", body: "{}" }) }
    );
    showCtxMenu(e.clientX, e.clientY, items);
  });

  document.getElementById("ctPick").addEventListener("change", (e) => {
    const c = contractorList()[Number(e.target.value)];
    if (!c) return;
    CT_FIELDS.forEach(([elId, key]) => { if (CONTRACTOR_KEYS.includes(key)) document.getElementById(elId).value = c[key] || ""; });
    if (state.currentProject) state.currentProject.contract_info = readContractInfo();
    scheduleRecalcAndSave();
    showToast("已填入施工单位信息：" + (c.contractor_name || ""));
  });
  document.getElementById("btnSaveContractor").addEventListener("click", async () => {
    const ci = readContractInfo();
    if (!ci.contractor_name) return showToast("请先填写施工单位名称");
    const c = {};
    CONTRACTOR_KEYS.forEach((k) => (c[k] = ci[k] || ""));
    const list = contractorList().filter((x) => x.contractor_name !== c.contractor_name);
    list.push(c);
    const res = await api("/api/settings", { method: "POST", body: JSON.stringify({ contractors: JSON.stringify(list) }) });
    state.meta.settings = res.settings;
    renderContractorPick();
    showToast("已保存为常用施工单位");
  });
  CT_FIELDS.forEach(([elId]) =>
    document.getElementById(elId).addEventListener("input", () => {
      if (!state.currentProject) return;
      state.currentProject.contract_info = readContractInfo();
      clearTimeout(state.saveTimer);
      state.saveTimer = setTimeout(() => saveCurrentProject(true), 900);
    })
  );

  // 导入旧方案（Word/PDF）→ 自动生成项目
  document.getElementById("importPlanInput").addEventListener("change", async (e) => {
    const files = [...e.target.files];
    e.target.value = "";
    if (!files.length) return;
    const body = document.getElementById("importResultBody");
    body.innerHTML = `<div class="alert-banner info" style="display:block">正在识别 ${files.length} 个文件，请稍候…</div>`;
    document.getElementById("btnOpenImported").classList.add("hidden");
    openModal("modalImportResult");
    const out = [];
    let lastProj = null;
    for (const f of files) {
      try {
        if (f.size > 60 * 1024 * 1024) throw new Error("文件超过 60MB");
        const data = await readFileAsDataURL(f);
        const res = await api("/api/import/plan", { method: "POST", body: JSON.stringify({ filename: f.name, data_base64: data }) });
        if (res.ok && res.project_id) lastProj = res.project_id;
        out.push({ name: f.name, ...res });
      } catch (err) {
        out.push({ name: f.name, ok: false, message: err.message });
      }
    }
    body.innerHTML = out
      .map((r) => `<div class="import-row ${r.ok ? "ok" : "fail"}">
        <div><strong>${r.ok ? "✔" : "✘"} ${esc(r.name)}</strong></div>
        <div class="xs">${esc(r.message || "")}</div>
        ${(r.warnings || []).length ? `<ul class="xs import-warn">${r.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>` : ""}
      </div>`)
      .join("") + `<div class="xs muted mt-6">导入的清单项单价已锁定为原方案单价；正文保留原文字，可在【报告与议题】一键改为按最新数据自动生成。扫描版 PDF 无法识别文字，请导入 Word 原稿。</div>`;
    const meta = await api("/api/meta");
    state.meta.settings = meta.settings;
    await loadProjects();
    if (lastProj) {
      const btn = document.getElementById("btnOpenImported");
      btn.classList.remove("hidden");
      btn.onclick = () => { closeModal("modalImportResult"); openProject(lastProj); };
    }
  });

  // Merged Party Agenda modal
  document.getElementById("btnOpenMergedAgenda").addEventListener("click", openMergedAgendaModal);
  document.getElementById("btnOpenMergedAgenda2").addEventListener("click", openMergedAgendaModal);
  document.getElementById("btnGenMergedPreview").addEventListener("click", async () => {
    const ids = [...document.querySelectorAll(".mg-chk:checked")].map((c) => c.value);
    if (!ids.length) {
      showToast("请至少勾选一个项目");
      return;
    }
    const res = await api("/api/preview/party-agenda", {
      method: "POST",
      body: JSON.stringify({ project_ids: ids }),
    });
    const ag = res.agenda;
    document.getElementById("mgTitle").value = ag.title;
    document.getElementById("mgBg").value = ag.background;
    document.getElementById("mgBasics").value = ag.basics;
    document.getElementById("mgSuggestion").value = ag.suggestion;
    document.getElementById("mergedPreviewArea").classList.remove("hidden");
  });
  document.getElementById("btnExportMergedAgenda").addEventListener("click", async () => {
    const ids = [...document.querySelectorAll(".mg-chk:checked")].map((c) => c.value);
    if (!ids.length) {
      showToast("请先勾选要合并的项目");
      return;
    }
    const agenda = {
      title: document.getElementById("mgTitle").value,
      proposer: document.getElementById("mgProposer").value,
      submit_date: document.getElementById("mgDate").value,
      background: document.getElementById("mgBg").value,
      basics: document.getElementById("mgBasics").value,
      suggestion: document.getElementById("mgSuggestion").value,
    };
    const res = await api("/api/export/party-agenda", {
      method: "POST",
      body: JSON.stringify({ project_ids: ids, agenda }),
    });
    showExportBanner("mergedExportResult", res);
  });

  // Settings & Price Library
  document.getElementById("btnRefreshPublicPrices").addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    const el = document.getElementById("priceRefreshBanner");
    el.classList.remove("hidden", "error");
    el.textContent = "正在连接重庆工程造价信息网，查找最新一期信息价（网站慢时最长约 1~2 分钟，请稍候）...";
    btn.disabled = true;
    try {
      const res = await api("/api/prices/refresh-public", { method: "POST", body: "{}" });
      if (res.ok && (res.candidates || []).length) {
        el.textContent = `[${res.checked_at}] ${res.message}`;
        showPricePreview(res);
      } else {
        el.classList.add("error");
        el.textContent = `[${res.checked_at || ""}] ${res.message}` + ((res.errors || []).length ? `（${res.errors.slice(0, 3).join("；")}）` : "");
      }
    } catch (e) {
      el.classList.add("error");
      el.textContent = "下载失败：" + e.message;
    } finally {
      btn.disabled = false;
    }
  });
  document.getElementById("priceFileInput").addEventListener("change", async (ev) => {
    const file = ev.target.files[0];
    ev.target.value = "";
    if (!file) return;
    if (file.size > 40 * 1024 * 1024) return showToast("文件过大（超过 40MB）");
    const el = document.getElementById("priceRefreshBanner");
    el.classList.remove("hidden", "error");
    el.textContent = `正在识别 ${file.name} ...`;
    try {
      const data = await readFileAsDataURL(file);
      const res = await api("/api/prices/import-file", {
        method: "POST",
        body: JSON.stringify({ filename: file.name, data_base64: data, tax_inclusive: (state.meta.settings || {}).price_tax_inclusive !== "0" }),
      });
      el.textContent = res.message || "";
      if (!res.ok) el.classList.add("error");
      if ((res.candidates || []).length) showPricePreview(res);
    } catch (e) {
      el.classList.add("error");
      el.textContent = "识别失败：" + e.message;
    }
  });
  document.getElementById("btnApplyPriceUpdates").addEventListener("click", applyPricePreview);
  document.getElementById("pricePreviewAll").addEventListener("change", (ev) => {
    document.querySelectorAll("#pricePreviewBody .pp-chk").forEach((c) => (c.checked = ev.target.checked));
  });
  let _psT = null;
  document.getElementById("priceSearch").addEventListener("input", () => {
    clearTimeout(_psT);
    _psT = setTimeout(renderPriceLibrary, 150);
  });
  document.getElementById("priceTypeFilter").addEventListener("change", renderPriceLibrary);
  document.getElementById("priceCatFilter").addEventListener("change", renderPriceLibrary);
  document.getElementById("btnSavePriceSources").addEventListener("click", async () => {
    const res = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        price_source_urls: document.getElementById("setPriceSources").value.trim(),
        price_tax_inclusive: document.getElementById("setPriceTax").value,
      }),
    });
    state.meta.settings = res.settings;
    showToast("信息价下载设置已保存");
  });
  document.getElementById("btnResetPriceSources").addEventListener("click", () => {
    document.getElementById("setPriceSources").value = state.meta.default_price_source_urls || "";
    showToast("已恢复默认地址，点【保存下载设置】生效");
  });
  document.getElementById("btnAddPriceRow").addEventListener("click", async () => {
    const name = prompt("请输入新项目或材料名称：");
    if (!name) return;
    const price = prompt("请输入参考单价（元）：", "100.00") || "0.00";
    const unit = prompt("请输入计量单位（如 m³ / ㎡ / m / 项）：", "m³") || "m³";
    await api("/api/prices", {
      method: "POST",
      body: JSON.stringify({ name, price, unit, price_type: "comprehensive", category: "自定义", source: "人工录入" }),
    });
    loadPrices();
    showToast("已新增价格项");
  });

  document.getElementById("btnSaveSettings").addEventListener("click", async () => {
    const keyVal = document.getElementById("setApiKey").value.trim();
    const res = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        deepseek_api_key: keyVal || "__UNCHANGED__",
        deepseek_base_url: document.getElementById("setBaseUrl").value.trim(),
        deepseek_model: document.getElementById("setModel").value.trim(),
      }),
    });
    state.meta.settings = res.settings;
    state.meta.has_api_key = res.has_api_key;
    state.meta.api_key_masked = res.api_key_masked;
    document.getElementById("setApiKey").value = "";
    fillSettingsForm();
    showToast("DeepSeek 设置已加密保存");
  });

  document.getElementById("btnTestDeepSeek").addEventListener("click", async () => {
    const el = document.getElementById("deepseekTestResult");
    el.classList.remove("hidden", "error");
    el.textContent = "正在连接 DeepSeek API...";
    const res = await api("/api/settings/test-deepseek", {
      method: "POST",
      body: JSON.stringify({
        deepseek_api_key: document.getElementById("setApiKey").value.trim() || "__UNCHANGED__",
        deepseek_base_url: document.getElementById("setBaseUrl").value.trim(),
        deepseek_model: document.getElementById("setModel").value.trim(),
      }),
    });
    if (!res.ok) el.classList.add("error");
    el.textContent = res.message;
  });

  document.getElementById("btnSaveDefaults").addEventListener("click", async () => {
    const res = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        default_district: document.getElementById("setDistrict").value.trim(),
        default_dept_name: document.getElementById("setDeptName").value.trim(),
        default_recipient: document.getElementById("setRecipient").value.trim(),
        default_proposer: document.getElementById("setProposer").value.trim(),
        owner_name: document.getElementById("setOwnerName").value.trim(),
        owner_address: document.getElementById("setOwnerAddress").value.trim(),
        owner_phone: document.getElementById("setOwnerPhone").value.trim(),
        custom_funding_sources: document.getElementById("setCustomFunding").value.trim(),
      }),
    });
    state.meta.settings = res.settings;
    const meta = await api("/api/meta");
    state.meta.funding_sources = meta.funding_sources;
    populateFundingDropdowns();
    showToast("默认办文单位已保存");
  });

  const doBackup = async () => {
    const res = await api("/api/backup", { method: "POST", body: "{}" });
    showToast(`备份包已生成：${res.zip_name}`);
    window.location.href = `/api/exports/download?path=${encodeURIComponent(res.zip_path)}`;
  };
  document.getElementById("btnQuickBackup").addEventListener("click", doBackup);
  document.getElementById("btnBackupZip").addEventListener("click", doBackup);

  document.getElementById("restoreZipInput").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const b64 = await new Promise((resolve, reject) => {
      const r = new FileReader();
      r.onload = () => resolve(r.result);
      r.onerror = reject;
      r.readAsDataURL(file);
    });
    await api("/api/restore", { method: "POST", body: JSON.stringify({ data_base64: b64 }) });
    showToast("备份数据已恢复，正在重新加载...");
    await loadProjects();
    e.target.value = "";
  });
}

function switchDocTab(name) {
  document.querySelectorAll(".doc-tab[data-doctab]").forEach((t) => t.classList.toggle("active", t.dataset.doctab === name));
  document.querySelectorAll(".doc-pane").forEach((p) => p.classList.toggle("active", p.id === `docpane-${name}`));
}

window.addEventListener("DOMContentLoaded", init);
