"""Localhost HTTP API & static file server for LiDu RoadPlan Windows Desktop App."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import subprocess
import sys
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .atlas_data import (
    ATLAS_CONSTRUCTION_NOTES,
    DEFAULT_CONSTRUCTION_SNIPPETS,
    FUNDING_SOURCES,
    SCENARIO_PRESETS,
    WALL_SECTIONS,
)
from .calc_engine import sync_and_calculate
from .db import Database
from .deepseek_client import DeepSeekClient, DeepSeekError
from .doc_generator import (
    build_agenda_sections,
    build_report_paragraphs,
    convert_docx_to_pdf_windows,
    generate_acceptance_docx,
    generate_contract_docx,
    generate_field_measurement_docx,
    generate_party_agenda_docx,
    generate_report_docx,
)
from .plan_importer import build_project_payload, parse_plan_document
from .price_fetcher import DEFAULT_SOURCE_URLS, fetch_public_material_prices, parse_price_document
from .secrets_store import SecretStore
from .standard_items import CULVERT_SPECS, DITCH_TYPES, RAIL_TYPES, std_item_catalog

APP_VERSION = "2.1.0"
APP_DEVELOPER = "misslsf"


def _funding_list(settings: dict[str, str]) -> list[str]:
    custom = [x.strip() for x in (settings.get("custom_funding_sources") or "").splitlines() if x.strip()]
    out = list(FUNDING_SOURCES)
    for c in custom:
        if c not in out:
            out.append(c)
    return out


def _contractors(settings: dict[str, str]) -> list[dict[str, str]]:
    try:
        v = json.loads(settings.get("contractors") or "[]")
        return v if isinstance(v, list) else []
    except ValueError:
        return []


def resolve_paths(custom_data_dir: Path | None = None) -> tuple[Path, Path]:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base_dir = Path(sys._MEIPASS)
        default_data = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "LiDuRoadPlan"
    else:
        base_dir = Path(__file__).resolve().parent.parent
        default_data = base_dir / "data"
    env_data = os.environ.get("LIDU_DATA_DIR")
    data_dir = custom_data_dir or (Path(env_data) if env_data else default_data)
    return base_dir, data_dir


class AppContext:
    def __init__(self, base_dir: Path, data_dir: Path):
        self.base_dir = base_dir
        self.data_dir = data_dir
        self.frontend_dir = base_dir / "frontend"
        self.assets_dir = base_dir / "assets"
        self.templates_dir = self.assets_dir / "templates"
        self.db = Database(data_dir, app_version=APP_VERSION)
        self.secrets = SecretStore(data_dir)

    def get_deepseek_client(self) -> DeepSeekClient:
        settings = self.db.get_settings()
        api_key = self.secrets.get_secret("deepseek_api_key")
        return DeepSeekClient(
            api_key=api_key,
            base_url=settings.get("deepseek_base_url", "https://api.deepseek.com"),
            model=settings.get("deepseek_model", "deepseek-flash"),
        )


def make_handler(ctx: AppContext):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Suppress noisy logs and ensure API keys / payloads are never logged
            pass

        def _send_json(self, obj: Any, status: int = 200) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_bytes(self, data: bytes, content_type: str, download_name: str | None = None) -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            if download_name:
                self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def _attach_old_prices(self, res: dict[str, Any]) -> None:
            current = {p["code"]: p for p in ctx.db.list_prices()}
            for c in res.get("candidates") or []:
                cur = current.get(c["code"])
                c["old_price"] = cur["price"] if cur else ""
                c["exists"] = bool(cur)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def _serve_file(self, path: Path) -> None:
            if not path.exists() or not path.is_file():
                self._send_json({"error": "文件不存在"}, 404)
                return
            ctype, _ = mimetypes.guess_type(str(path))
            if path.suffix == ".js":
                ctype = "application/javascript; charset=utf-8"
            elif path.suffix == ".css":
                ctype = "text/css; charset=utf-8"
            elif path.suffix == ".html":
                ctype = "text/html; charset=utf-8"
            self._send_bytes(path.read_bytes(), ctype or "application/octet-stream")

        def do_GET(self) -> None:
            try:
                parsed = urlparse(self.path)
                path = unquote(parsed.path)
                qs = parse_qs(parsed.query)

                if path == "/api/health":
                    ub = getattr(ctx.db, "upgrade_backup_path", None)
                    self._send_json({"ok": True, "version": APP_VERSION, "developer": APP_DEVELOPER, "data_dir": str(ctx.data_dir),
                                     "upgrade_backup": str(ub) if ub else ""})
                    return

                if path == "/api/meta":
                    settings = ctx.db.get_settings()
                    self._send_json({
                        "wall_sections": WALL_SECTIONS,
                        "atlas_notes": ATLAS_CONSTRUCTION_NOTES,
                        "funding_sources": _funding_list(settings),
                        "construction_snippets": DEFAULT_CONSTRUCTION_SNIPPETS,
                        "scenario_presets": SCENARIO_PRESETS,
                        "std_item_catalog": std_item_catalog(),
                        "culvert_specs": CULVERT_SPECS,
                        "ditch_types": DITCH_TYPES,
                        "rail_types": RAIL_TYPES,
                        "default_price_source_urls": "\n".join(DEFAULT_SOURCE_URLS),
                        "app_version": APP_VERSION,
                        "app_developer": APP_DEVELOPER,
                        "settings": settings,
                        "api_key_masked": ctx.secrets.mask_secret("deepseek_api_key"),
                        "has_api_key": bool(ctx.secrets.get_secret("deepseek_api_key")),
                    })
                    return

                if path == "/api/projects":
                    self._send_json({"projects": ctx.db.list_projects()})
                    return

                if path.startswith("/api/projects/") and path.count("/") == 3:
                    pid = path.split("/")[3]
                    proj = ctx.db.get_project(pid)
                    if not proj:
                        self._send_json({"error": "项目不存在"}, 404)
                        return
                    proj["auto_report_paragraphs"] = build_report_paragraphs(proj)
                    proj["auto_agenda"] = build_agenda_sections([proj])
                    self._send_json({"project": proj})
                    return

                if path.startswith("/api/photos/") and path.endswith("/thumb"):
                    ph_id = path.split("/")[3]
                    ph = ctx.db.get_photo(ph_id)
                    if not ph:
                        self._send_json({"error": "照片不存在"}, 404)
                        return
                    self._serve_file(Path(ph["thumb_path"]))
                    return

                if path.startswith("/api/photos/") and path.endswith("/raw"):
                    ph_id = path.split("/")[3]
                    ph = ctx.db.get_photo(ph_id)
                    if not ph:
                        self._send_json({"error": "照片不存在"}, 404)
                        return
                    self._serve_file(Path(ph["stored_path"]))
                    return

                if path == "/api/prices":
                    self._send_json({"prices": ctx.db.list_prices()})
                    return

                if path == "/api/budget-templates":
                    self._send_json({"templates": ctx.db.list_budget_templates()})
                    return

                if path == "/api/exports/download":
                    fpath = qs.get("path", [""])[0]
                    target = Path(fpath).resolve()
                    exports_root = ctx.db.exports_dir.resolve()
                    backups_root = ctx.db.backups_dir.resolve()
                    if not (str(target).startswith(str(exports_root)) or str(target).startswith(str(backups_root))):
                        self._send_json({"error": "非法下载路径"}, 403)
                        return
                    if not target.exists():
                        self._send_json({"error": "导出文件不存在"}, 404)
                        return
                    ctype = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    if target.suffix == ".pdf":
                        ctype = "application/pdf"
                    elif target.suffix == ".zip":
                        ctype = "application/zip"
                    self._send_bytes(target.read_bytes(), ctype, download_name=target.name)
                    return

                if path.startswith("/assets/"):
                    rel = path[len("/assets/"):]
                    target = (ctx.assets_dir / rel).resolve()
                    if str(target).startswith(str(ctx.assets_dir.resolve())):
                        self._serve_file(target)
                        return
                    self._send_json({"error": "Forbidden"}, 403)
                    return

                # Frontend static files
                if path == "/" or path == "":
                    self._serve_file(ctx.frontend_dir / "index.html")
                    return
                target = (ctx.frontend_dir / path.lstrip("/")).resolve()
                if str(target).startswith(str(ctx.frontend_dir.resolve())) and target.is_file():
                    self._serve_file(target)
                    return
                self._send_json({"error": "Not Found"}, 404)
            except Exception as e:
                self._send_json({"error": str(e), "trace": traceback.format_exc()[-500:]}, 500)

        def do_POST(self) -> None:
            try:
                parsed = urlparse(self.path)
                path = unquote(parsed.path)
                body = self._read_json()

                # Live preview calculation without saving
                if path == "/api/calculate":
                    res = sync_and_calculate(body, ctx.db.price_map())
                    temp = dict(body)
                    temp.update(res)
                    res["auto_report_paragraphs"] = build_report_paragraphs(temp)
                    res["auto_agenda"] = build_agenda_sections([temp])
                    self._send_json(res)
                    return

                # Create project
                if path == "/api/projects":
                    proj = ctx.db.create_project(body)
                    proj["auto_report_paragraphs"] = build_report_paragraphs(proj)
                    proj["auto_agenda"] = build_agenda_sections([proj])
                    self._send_json({"project": proj}, 201)
                    return

                # Copy project
                if path.startswith("/api/projects/") and path.endswith("/copy"):
                    pid = path.split("/")[3]
                    proj = ctx.db.copy_project(
                        pid,
                        prices_only=bool(body.get("prices_only", False)),
                        new_name=body.get("name"),
                    )
                    self._send_json({"project": proj}, 201)
                    return

                # Upload photo (base64 payload)
                if path.startswith("/api/projects/") and path.endswith("/photos"):
                    pid = path.split("/")[3]
                    filename = body.get("filename") or "photo.jpg"
                    b64 = body.get("data_base64") or ""
                    if "," in b64:
                        b64 = b64.split(",", 1)[1]
                    raw = base64.b64decode(b64)
                    ph = ctx.db.add_photo(pid, filename, raw, caption=body.get("caption", ""))
                    self._send_json({"photo": ph}, 201)
                    return

                # DeepSeek: Analyze selected photos
                if path.startswith("/api/projects/") and path.endswith("/ai/analyze-photos"):
                    pid = path.split("/")[3]
                    proj = ctx.db.get_project(pid)
                    if not proj:
                        self._send_json({"error": "项目不存在"}, 404)
                        return
                    selected_ids = set(body.get("photo_ids") or [])
                    photos = [
                        p for p in proj["photos"]
                        if (p["id"] in selected_ids if selected_ids else p.get("include_in_report", True))
                    ]
                    client = ctx.get_deepseek_client()
                    try:
                        res = client.analyze_photos(photos, proj["name"], proj.get("location", ""))
                        self._send_json({"ok": True, "result": res})
                    except DeepSeekError as de:
                        self._send_json({"ok": False, "error": str(de)}, 200)
                    return

                # DeepSeek: Polish report text
                if path.startswith("/api/projects/") and path.endswith("/ai/polish-report"):
                    pid = path.split("/")[3]
                    proj = ctx.db.get_project(pid)
                    if not proj:
                        self._send_json({"error": "项目不存在"}, 404)
                        return
                    baseline = body.get("paragraphs") or build_report_paragraphs(proj)
                    client = ctx.get_deepseek_client()
                    try:
                        res = client.polish_report_text(proj, baseline)
                        self._send_json({"ok": True, "result": res})
                    except DeepSeekError as de:
                        self._send_json({"ok": False, "error": str(de)}, 200)
                    return

                # DeepSeek: Draft Party Committee Agenda text
                if path.startswith("/api/projects/") and path.endswith("/ai/draft-agenda"):
                    pid = path.split("/")[3]
                    proj = ctx.db.get_project(pid)
                    if not proj:
                        self._send_json({"error": "项目不存在"}, 404)
                        return
                    baseline = body.get("baseline") or build_agenda_sections([proj])
                    client = ctx.get_deepseek_client()
                    try:
                        res = client.draft_agenda_text([proj], baseline)
                        self._send_json({"ok": True, "result": res})
                    except DeepSeekError as de:
                        self._send_json({"ok": False, "error": str(de)}, 200)
                    return

                # Export Report / Qingshi (+ optional PDF)
                if path.startswith("/api/projects/") and path.endswith("/export/report"):
                    pid = path.split("/")[3]
                    proj = ctx.db.get_project(pid)
                    if not proj:
                        self._send_json({"error": "项目不存在"}, 404)
                        return
                    custom_paras = body.get("paragraphs") or (proj.get("report_draft") or {}).get("paragraphs")
                    want_pdf = bool(body.get("export_pdf", False))
                    docx_path = generate_report_docx(proj, ctx.db.exports_dir, custom_paragraphs=custom_paras)
                    pdf_path_str, pdf_msg = "", ""
                    if want_pdf:
                        p_pdf, pdf_msg = convert_docx_to_pdf_windows(docx_path)
                        if p_pdf:
                            pdf_path_str = str(p_pdf)
                    snap = ctx.db.record_snapshot(
                        pid, "report", f"{proj['name']}方案{proj.get('doc_type', '报告')}",
                        proj["data_fingerprint"], proj["totals"]["final_total"],
                        {"paragraphs": custom_paras or build_report_paragraphs(proj)},
                        str(docx_path), pdf_path_str,
                    )
                    self._send_json({
                        "ok": True,
                        "docx_path": str(docx_path),
                        "docx_name": docx_path.name,
                        "pdf_path": pdf_path_str,
                        "pdf_message": pdf_msg,
                        "snapshot": snap,
                    })
                    return

                # Export Party Committee Agenda (Single or Multi-project merged)
                if path == "/api/export/party-agenda":
                    project_ids = body.get("project_ids") or []
                    if not project_ids:
                        self._send_json({"error": "请至少选择一个项目"}, 400)
                        return
                    projs = []
                    for pid in project_ids:
                        p = ctx.db.get_project(pid)
                        if p:
                            projs.append(p)
                    if not projs:
                        self._send_json({"error": "未找到有效项目"}, 404)
                        return
                    overrides = body.get("agenda") or {}
                    want_pdf = bool(body.get("export_pdf", False))
                    tpl_path = ctx.templates_dir / "party_agenda_template.docx"
                    docx_path = generate_party_agenda_docx(projs, tpl_path, ctx.db.exports_dir, agenda_overrides=overrides)
                    pdf_path_str, pdf_msg = "", ""
                    if want_pdf:
                        p_pdf, pdf_msg = convert_docx_to_pdf_windows(docx_path)
                        if p_pdf:
                            pdf_path_str = str(p_pdf)
                    # Record snapshot on every included project for staleness tracking
                    snap = None
                    for p in projs:
                        snap = ctx.db.record_snapshot(
                            p["id"], "party_agenda", overrides.get("title") or build_agenda_sections(projs)["title"],
                            p["data_fingerprint"], p["totals"]["final_total"],
                            overrides or build_agenda_sections(projs),
                            str(docx_path), pdf_path_str,
                        )
                    self._send_json({
                        "ok": True,
                        "docx_path": str(docx_path),
                        "docx_name": docx_path.name,
                        "pdf_path": pdf_path_str,
                        "pdf_message": pdf_msg,
                        "snapshot": snap,
                    })
                    return

                # Preview merged Party Committee Agenda text
                if path == "/api/preview/party-agenda":
                    project_ids = body.get("project_ids") or []
                    projs = [p for pid in project_ids if (p := ctx.db.get_project(pid))]
                    if not projs:
                        self._send_json({"error": "请选择至少一个项目"}, 400)
                        return
                    self._send_json({"agenda": build_agenda_sections(projs)})
                    return

                # Export downstream companion documents (contract / field_measurement / acceptance)
                if path.startswith("/api/projects/") and path.endswith("/export/companion"):
                    pid = path.split("/")[3]
                    proj = ctx.db.get_project(pid)
                    if not proj:
                        self._send_json({"error": "项目不存在"}, 404)
                        return
                    kind = body.get("kind", "contract")
                    st = ctx.db.get_settings()
                    proj["_owner"] = {k: st.get(k, "") for k in ("owner_name", "owner_address", "owner_phone")}
                    if kind == "contract":
                        docx_path = generate_contract_docx(proj, ctx.db.exports_dir)
                        title = f"{proj['name']}施工合同协议书（草稿）"
                    elif kind == "field_measurement":
                        docx_path = generate_field_measurement_docx(proj, ctx.db.exports_dir)
                        title = f"{proj['name']}现场收方记录单"
                    elif kind == "acceptance":
                        docx_path = generate_acceptance_docx(proj, ctx.db.exports_dir)
                        title = f"{proj['name']}工程验收清单"
                    else:
                        self._send_json({"error": f"未知文档类型：{kind}"}, 400)
                        return
                    snap = ctx.db.record_snapshot(
                        pid, kind, title, proj["data_fingerprint"], proj["totals"]["final_total"], {}, str(docx_path)
                    )
                    self._send_json({"ok": True, "docx_path": str(docx_path), "docx_name": docx_path.name, "snapshot": snap})
                    return

                # Prices: upsert or refresh public material prices
                if path == "/api/prices":
                    saved = ctx.db.upsert_price(body)
                    self._send_json({"price": saved})
                    return

                if path == "/api/prices/refresh-public":
                    urls_txt = ctx.db.get_settings().get("price_source_urls", "")
                    urls = [u for u in urls_txt.splitlines() if u.strip()] or None
                    res = fetch_public_material_prices(urls, tax_inclusive=ctx.db.get_settings().get("price_tax_inclusive", "1") != "0")
                    self._attach_old_prices(res)
                    self._send_json(res)
                    return

                if path == "/api/prices/import-file":
                    raw_b64 = body.get("data_base64", "")
                    if "," in raw_b64[:100]:
                        raw_b64 = raw_b64.split(",", 1)[1]
                    data = base64.b64decode(raw_b64)
                    res = parse_price_document(data, body.get("filename", ""), bool(body.get("tax_inclusive", True)))
                    res["source_url"] = f"本地导入：{body.get('filename', '')}"
                    self._attach_old_prices(res)
                    self._send_json(res)
                    return

                if path == "/api/prices/apply-updates":
                    current = {p["code"]: p for p in ctx.db.list_prices()}
                    applied = []
                    for u in body.get("updates") or []:
                        cur = current.get(u.get("code"))
                        if not cur or cur.get("price_type") != "material_info":
                            continue  # 只更新材料信息价，绝不改施工综合单价
                        item = dict(cur)
                        item["price"] = f"{float(u.get('price')):.2f}"
                        item["period"] = (u.get("period") or cur.get("period") or "")[:40]
                        item["source"] = (u.get("source") or "重庆工程造价信息")[:160]
                        applied.append(ctx.db.upsert_price(item))
                    self._send_json({"ok": True, "applied": len(applied)})
                    return

                # Budget templates
                if path == "/api/budget-templates":
                    tpl = ctx.db.save_budget_template(
                        body.get("name") or "自定义预算清单模板",
                        body.get("description", ""),
                        body.get("items") or [],
                        body.get("fee_config") or {},
                    )
                    self._send_json({"template": tpl}, 201)
                    return

                # Settings & DeepSeek test
                if path == "/api/settings":
                    if "deepseek_api_key" in body:
                        key_val = (body.pop("deepseek_api_key") or "").strip()
                        if key_val != "__UNCHANGED__":
                            ctx.secrets.set_secret("deepseek_api_key", key_val)
                    updated = ctx.db.update_settings(body)
                    self._send_json({
                        "settings": updated,
                        "api_key_masked": ctx.secrets.mask_secret("deepseek_api_key"),
                        "has_api_key": bool(ctx.secrets.get_secret("deepseek_api_key")),
                    })
                    return

                if path == "/api/settings/test-deepseek":
                    api_key = (body.get("deepseek_api_key") or "").strip()
                    if not api_key or api_key == "__UNCHANGED__":
                        api_key = ctx.secrets.get_secret("deepseek_api_key")
                    settings = ctx.db.get_settings()
                    client = DeepSeekClient(
                        api_key=api_key,
                        base_url=body.get("deepseek_base_url") or settings.get("deepseek_base_url", "https://api.deepseek.com"),
                        model=body.get("deepseek_model") or settings.get("deepseek_model", "deepseek-flash"),
                    )
                    try:
                        res = client.test_connection()
                        self._send_json(res)
                    except DeepSeekError as de:
                        self._send_json({"ok": False, "message": str(de)}, 200)
                    return

                # Backup & open folder on Windows
                if path == "/api/backup":
                    zp = ctx.db.create_backup_zip()
                    self._send_json({"ok": True, "zip_path": str(zp), "zip_name": zp.name})
                    return

                if path == "/api/restore":
                    b64 = body.get("data_base64") or ""
                    if "," in b64:
                        b64 = b64.split(",", 1)[1]
                    ctx.db.restore_backup_zip(base64.b64decode(b64))
                    self._send_json({"ok": True, "message": "数据备份恢复成功！"})
                    return

                if path == "/api/import/plan":
                    b64 = body.get("data_base64") or ""
                    if "," in b64[:120]:
                        b64 = b64.split(",", 1)[1]
                    data = base64.b64decode(b64)
                    fname = body.get("filename") or "方案.docx"
                    st = ctx.db.get_settings()
                    parsed = parse_plan_document(data, fname, ctx.db.list_prices(), _funding_list(st))
                    if not parsed.get("ok"):
                        self._send_json({"ok": False, "message": parsed.get("message", "未能识别")})
                        return
                    if parsed["kind"] == "contract":
                        c = parsed["contractor"]
                        lst = _contractors(st)
                        lst = [x for x in lst if x.get("contractor_name") != c.get("contractor_name")] + [c]
                        ctx.db.update_settings({"contractors": json.dumps(lst, ensure_ascii=False)})
                        self._send_json({"ok": True, "kind": "contract", "contractor": c,
                                         "message": f"已从合同识别施工单位“{c.get('contractor_name')}”并加入常用施工单位（地址、电话、账户已一并保存）。"})
                        return
                    built = build_project_payload(parsed)
                    proj = ctx.db.create_project(built["payload"])
                    proj["fee_config"].update(built["fee_config"])
                    if built["report_draft"]:
                        proj["report_draft"] = dict(built["report_draft"], fingerprint="__imported__")
                    if built["recipient"]:
                        proj["recipient"] = built["recipient"]
                    proj = ctx.db.save_full_project(proj)
                    n_ph = 0
                    for img_name, img_bytes in parsed.get("images") or []:
                        try:
                            ctx.db.add_photo(proj["id"], img_name, img_bytes, f"原方案图片{n_ph + 1}")
                            n_ph += 1
                        except Exception:
                            continue
                    proj = ctx.db.get_project(proj["id"])
                    stated = parsed.get("stated_total")
                    total = proj["totals"]["final_total"]
                    msg = (f"已导入“{proj['name']}”：识别预算清单 {len(parsed['items'])} 项、照片 {n_ph} 张，"
                           f"软件计算合计 ¥{proj['totals']['final_total_formatted']}")
                    warns = list(parsed.get("warnings") or [])
                    if stated:
                        diff = abs(float(total) - float(stated))
                        msg += f"，原文合计 ¥{stated:,.2f}" + ("（一致）" if diff < 1 else "")
                        if diff >= 1:
                            warns.append(f"软件合计与原文合计相差 ¥{diff:,.2f}，请核对费用设置（安全文明施工费、税金）和各项单价。")
                    self._send_json({"ok": True, "kind": "plan", "project_id": proj["id"], "message": msg + "。", "warnings": warns})
                    return

                if path == "/api/open-file":
                    target = Path(body.get("path") or "").resolve()
                    roots = [ctx.db.exports_dir.resolve(), ctx.db.backups_dir.resolve()]
                    if not target.is_file() or not any(str(target).startswith(str(r)) for r in roots):
                        self._send_json({"ok": False, "error": "文件不存在或已被移动"}, 404)
                        return
                    if os.name == "nt":
                        os.startfile(str(target))  # 用 Word/WPS 直接打开
                    self._send_json({"ok": True})
                    return

                if path == "/api/open-folder":
                    target_path = Path(body.get("path") or str(ctx.db.exports_dir))
                    if os.name == "nt":
                        if target_path.is_file():
                            subprocess.Popen(["explorer", "/select,", str(target_path)])
                        else:
                            subprocess.Popen(["explorer", str(target_path)])
                    self._send_json({"ok": True})
                    return

                self._send_json({"error": "Not Found"}, 404)
            except Exception as e:
                self._send_json({"error": str(e), "trace": traceback.format_exc()[-500:]}, 500)

        def do_PUT(self) -> None:
            try:
                parsed = urlparse(self.path)
                path = unquote(parsed.path)
                body = self._read_json()

                if path.startswith("/api/projects/") and path.count("/") == 3:
                    pid = path.split("/")[3]
                    body["id"] = pid
                    proj = ctx.db.save_full_project(body)
                    proj["auto_report_paragraphs"] = build_report_paragraphs(proj)
                    proj["auto_agenda"] = build_agenda_sections([proj])
                    self._send_json({"project": proj})
                    return

                if path.startswith("/api/photos/") and path.count("/") == 3:
                    ph_id = path.split("/")[3]
                    ph = ctx.db.update_photo(ph_id, body)
                    self._send_json({"photo": ph})
                    return

                self._send_json({"error": "Not Found"}, 404)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)

        def do_DELETE(self) -> None:
            try:
                parsed = urlparse(self.path)
                path = unquote(parsed.path)

                if path.startswith("/api/projects/") and path.count("/") == 3:
                    pid = path.split("/")[3]
                    ctx.db.delete_project(pid)
                    self._send_json({"ok": True})
                    return

                if path.startswith("/api/photos/") and path.count("/") == 3:
                    ph_id = path.split("/")[3]
                    ctx.db.delete_photo(ph_id)
                    self._send_json({"ok": True})
                    return

                if path.startswith("/api/prices/") and path.count("/") == 3:
                    code = path.split("/")[3]
                    ctx.db.delete_price(code)
                    self._send_json({"ok": True})
                    return

                self._send_json({"error": "Not Found"}, 404)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)

    return Handler


def create_server(host: str = "127.0.0.1", port: int = 0, data_dir: Path | None = None) -> tuple[ThreadingHTTPServer, AppContext]:
    base_dir, resolved_data = resolve_paths(data_dir)
    ctx = AppContext(base_dir, resolved_data)
    httpd = ThreadingHTTPServer((host, port), make_handler(ctx))
    return httpd, ctx
