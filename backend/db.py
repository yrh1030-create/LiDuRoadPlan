"""SQLite WAL persistence layer for LiDu RoadPlan.

Implements the five core objects from PRD:
- Project
- MeasureItem
- CostItem
- Photo
- DocumentSnapshot
Plus PriceLibrary, CustomBudgetTemplate, AppSetting, backup/restore, and sample seeding.
"""

from __future__ import annotations

import contextlib
import copy
import datetime
import io
import json
import os
import shutil
import sqlite3
import uuid
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from .atlas_data import DEFAULT_PRICE_LIBRARY
from .standard_items import PRICE_LIBRARY_VERSION
from .calc_engine import sync_and_calculate


def now_iso() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_cn() -> str:
    d = datetime.datetime.now()
    return f"{d.year}年{d.month}月{d.day}日"


def today_dot() -> str:
    d = datetime.datetime.now()
    return f"{d.year}.{d.month:02d}.{d.day:02d}"


class Database:
    def __init__(self, data_dir: Path, app_version: str | None = None):
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.photos_dir = self.data_dir / "photos"
        self.thumbs_dir = self.data_dir / "thumbs"
        self.exports_dir = self.data_dir / "exports"
        self.backups_dir = self.data_dir / "backups"
        for d in (self.photos_dir, self.thumbs_dir, self.exports_dir, self.backups_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "lidu_roadplan.db"
        if app_version:
            # V2.1：新版本第一次启动、改动数据库之前，先把原数据库完整备份一份
            self.upgrade_backup_path = self._backup_before_upgrade(app_version)
        self._init_schema()
        self._seed_defaults()
        if app_version:
            self.update_settings({"app_version": app_version})

    def _backup_before_upgrade(self, app_version: str) -> Path | None:
        if not self.db_path.exists() or self.db_path.stat().st_size == 0:
            return None
        old = ""
        src = None
        try:
            src = sqlite3.connect(str(self.db_path), timeout=15)
            try:
                row = src.execute("SELECT value FROM app_settings WHERE key='app_version'").fetchone()
                old = row[0] if row else ""
            except sqlite3.Error:
                old = ""
            if old == app_version:
                return None
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            dest = self.backups_dir / f"升级前自动备份_v{old or '旧版'}_to_v{app_version}_{ts}.db"
            dst = sqlite3.connect(str(dest))
            with dst:
                src.backup(dst)  # 在线一致性备份（含 WAL 中未合并的数据）
            dst.close()
            olds = sorted(self.backups_dir.glob("升级前自动备份_*.db"), key=lambda p: p.stat().st_mtime)
            for f in olds[:-10]:  # 只保留最近 10 份
                try:
                    f.unlink()
                except OSError:
                    pass
            return dest
        except Exception as e:  # 备份失败不影响启动，但要留下记录
            print(f"[升级备份] 失败：{e}")
            return None
        finally:
            if src is not None:
                src.close()

    @contextlib.contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    location TEXT DEFAULT '',
                    road_name TEXT DEFAULT '',
                    district TEXT DEFAULT '重庆市涪陵区李渡街道',
                    dept_name TEXT DEFAULT '重庆市涪陵区李渡街道社区事务服务中心',
                    recipient TEXT DEFAULT '李渡街道办事处',
                    doc_type TEXT DEFAULT '报告',
                    doc_style TEXT DEFAULT '简洁领导版',
                    funding_source TEXT DEFAULT '农村公路养护资金',
                    proposer TEXT DEFAULT '',
                    doc_date TEXT DEFAULT '',
                    budget_cap TEXT DEFAULT '',
                    problem_desc TEXT DEFAULT '',
                    construction_org_json TEXT DEFAULT '{}',
                    fee_config_json TEXT DEFAULT '{}',
                    report_draft_json TEXT DEFAULT '{}',
                    agenda_draft_json TEXT DEFAULT '{}',
                    contract_info_json TEXT DEFAULT '{}',
                    totals_json TEXT DEFAULT '{}',
                    data_fingerprint TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS measure_items (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    measure_type TEXT NOT NULL,
                    title TEXT DEFAULT '',
                    enabled INTEGER DEFAULT 1,
                    sort_order INTEGER DEFAULT 1,
                    config_json TEXT DEFAULT '{}',
                    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS cost_items (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    measure_id TEXT,
                    source_key TEXT,
                    category TEXT DEFAULT '其他工程',
                    name TEXT NOT NULL,
                    name_locked INTEGER DEFAULT 0,
                    unit TEXT DEFAULT 'm³',
                    calc_qty TEXT DEFAULT '0.00',
                    is_manual_qty INTEGER DEFAULT 0,
                    manual_qty TEXT DEFAULT '0.00',
                    effective_qty TEXT DEFAULT '0.00',
                    formula_text TEXT DEFAULT '',
                    unit_price TEXT DEFAULT '0.00',
                    price_locked INTEGER DEFAULT 0,
                    price_source TEXT DEFAULT '本地综合价库',
                    is_lump_sum INTEGER DEFAULT 0,
                    lump_sum_amount TEXT DEFAULT '0.00',
                    amount TEXT DEFAULT '0.00',
                    enabled INTEGER DEFAULT 1,
                    remark TEXT DEFAULT '',
                    remark_locked INTEGER DEFAULT 0,
                    price_code TEXT,
                    sort_order INTEGER DEFAULT 1,
                    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS photos (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    stored_path TEXT NOT NULL,
                    thumb_path TEXT NOT NULL,
                    caption TEXT DEFAULT '',
                    stage TEXT DEFAULT '整治前',
                    segment_ref TEXT DEFAULT '',
                    include_in_report INTEGER DEFAULT 1,
                    rotation INTEGER DEFAULT 0,
                    sort_order INTEGER DEFAULT 1,
                    ai_finding TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS document_snapshots (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    doc_kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    source_fingerprint TEXT NOT NULL,
                    total_amount TEXT NOT NULL,
                    content_json TEXT DEFAULT '{}',
                    file_path TEXT DEFAULT '',
                    pdf_path TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS price_library (
                    code TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    unit TEXT NOT NULL,
                    price TEXT NOT NULL,
                    price_type TEXT NOT NULL,
                    category TEXT DEFAULT '',
                    source TEXT DEFAULT '',
                    period TEXT DEFAULT '',
                    spec TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS custom_budget_templates (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    items_json TEXT NOT NULL,
                    fee_config_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    def _seed_defaults(self) -> None:
        with self._connect() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM price_library").fetchone()[0]
            if cnt == 0:
                ts = now_iso()
                for item in DEFAULT_PRICE_LIBRARY:
                    conn.execute(
                        """
                        INSERT INTO price_library
                        (code, name, unit, price, price_type, category, source, period, spec, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            item["code"], item["name"], item["unit"], item["price"],
                            item["price_type"], item["category"], item["source"],
                            item["period"], item["spec"], ts,
                        ),
                    )

            self._upgrade_price_library(conn)

            defaults = {
                "deepseek_base_url": "https://api.deepseek.com",
                "deepseek_model": "deepseek-flash",
                "default_district": "重庆市涪陵区李渡街道",
                "default_dept_name": "重庆市涪陵区李渡街道社区事务服务中心",
                "default_recipient": "李渡街道办事处",
                "default_proposer": "",
                "default_funding_source": "农村公路养护资金",
                "custom_funding_sources": "",
                "owner_name": "重庆市涪陵区人民政府李渡街道办事处",
                "owner_address": "重庆市涪陵区李渡街道致远路36号",
                "owner_phone": "023-72101660",
                "contractors": "[]",
                "price_ref_period": "《重庆工程造价》2026年第7期及李渡街道近期同类项目参考价",
            }
            for k, v in defaults.items():
                conn.execute(
                    "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)", (k, v)
                )

            proj_cnt = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
        if proj_cnt == 0:
            self._seed_sample_projects()

    # V1.2 内置名称 -> V2.0 名称（仅当用户没改过名称时才更新）
    _V12_RENAMES = {
        "P01": "原破损路面破除、清理及转运",
        "P07": "20cm厚C25水泥混凝土路面",
        "P08": "水泥稳定碎石基层（5.5%水泥含量）",
        "P09": "7cm AC-16沥青混凝土面层",
        "P10": "临空侧防撞护栏及端头处理",
        "P14": "D1000钢筋砼圆管涵（国标Ⅲ级管）",
        "P21": "外运土石方超运距（每增加1km）",
    }

    def _upgrade_price_library(self, conn) -> None:
        """升级内置价库：补充新增编码；不覆盖任何已有单价，也不恢复用户删除前的自定义。"""
        row = conn.execute("SELECT value FROM app_settings WHERE key='price_lib_version'").fetchone()
        if row and row[0] >= PRICE_LIBRARY_VERSION:
            return
        ts = now_iso()
        by_code = {i["code"]: i for i in DEFAULT_PRICE_LIBRARY}
        for code, old_name in self._V12_RENAMES.items():
            new = by_code[code]
            conn.execute(
                "UPDATE price_library SET name=?, updated_at=? WHERE code=? AND name=?",
                (new["name"], ts, code, old_name),
            )
        for item in DEFAULT_PRICE_LIBRARY:
            conn.execute(
                """
                INSERT OR IGNORE INTO price_library
                (code, name, unit, price, price_type, category, source, period, spec, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["code"], item["name"], item["unit"], item["price"], item["price_type"],
                    item["category"], item["source"], item["period"], item["spec"], ts,
                ),
            )
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES ('price_lib_version', ?)",
            (PRICE_LIBRARY_VERSION,),
        )

    def price_map(self) -> dict[str, str]:
        with self._connect() as conn:
            return {r["code"]: r["price"] for r in conn.execute("SELECT code, price FROM price_library")}

    def _seed_sample_projects(self) -> None:
        # 示例1：龙塘村6m外挡墙 + 早强路面（PRD 用例 B，66,354.53元）
        self.save_full_project({
            "id": "demo_longtang_6m",
            "name": "龙塘村农村公路路基坍塌及路面整治",
            "location": "龙塘村1组道路入口处",
            "road_name": "龙塘村农村公路",
            "doc_type": "请示",
            "funding_source": "应急抢险资金",
            "proposer": "",
            "doc_date": "2026年12月8日",
            "problem_desc": "该路段外侧路肩及下方边坡出现明显坍塌，部分土石散落，路面存在较长范围纵横向裂缝，临空侧路基支撑不足，车辆通行存在安全风险，需尽快实施整治。",
            "construction_org": {
                "traffic_mode": "全封闭施工",
                "work_days": "3",
                "curing_days": "5",
                "detour": "两端设置封闭告示、绕行标志和硬质隔离设施",
                "open_condition": "先进行基础开挖及挡墙施工，再恢复路基和路面，待工程验收合格并达到通行条件后开放交通。",
            },
            "fee_config": {
                "org_fee_enabled": True,
                "org_fee_name": "安全文明施工费及施工组织费",
                "org_fee_rate": "3",
                "org_fee_mode": "rate",
                "tax_enabled": True,
                "tax_rate": "3",
                "tax_base_mode": "direct_plus_org",
            },
            "measures": [
                {
                    "id": "m_cp_1",
                    "measure_type": "concrete_pavement",
                    "title": "水泥混凝土路面整治",
                    "enabled": True,
                    "sort_order": 1,
                    "config": {
                        "material": "C25早强",
                        "include_demolition": True,
                        "include_pouring": True,
                        "segments": [
                            {"name": "龙塘村1组路段", "length_m": "32", "width_m": "4.5", "t_old_m": "0.20", "t_new_m": "0.20"}
                        ],
                    },
                },
                {
                    "id": "m_rw_1",
                    "measure_type": "retaining_wall",
                    "title": "临空侧路肩挡墙",
                    "enabled": True,
                    "sort_order": 2,
                    "config": {
                        "length_m": "8",
                        "section_code": "TYS3-6-6M",
                        "position": "临空外侧路肩墙",
                        "material": "C25片石混凝土",
                        "include_trench": True,
                        "trench_mode": "dims",
                        "trench_length_m": "8",
                        "trench_width_m": "2.13",
                        "trench_depth_m": "0.80",
                        "include_riprap": False,
                        "include_backfill": False,
                        "include_drain": False,
                        "include_rebar": False,
                    },
                },
                {
                    "id": "m_gr_1",
                    "measure_type": "guardrail",
                    "title": "临空侧防撞护栏",
                    "enabled": True,
                    "sort_order": 3,
                    "config": {
                        "include_new": True,
                        "new_length_m": "12",
                        "include_restore": False,
                        "restore_length_m": "0",
                    },
                },
            ],
            "cost_items": [],
        })

        # 示例2：百荣路路面整治三段（PRD 用例 A，49,425.74元）
        self.save_full_project({
            "id": "demo_bairong_road",
            "name": "百荣路路面整治",
            "location": "百荣路花院子处、鱼塘处",
            "road_name": "百荣路",
            "doc_type": "请示",
            "funding_source": "应急抢险资金",
            "proposer": "",
            "doc_date": "2026年11月19日",
            "problem_desc": "百荣路花院子处、鱼塘处破损路面不同程度存在路面破碎、坑槽和雨后积水等问题，影响群众出行及车辆通行安全。",
            "construction_org": {
                "traffic_mode": "全封闭施工",
                "work_days": "4",
                "curing_days": "7",
                "detour": "沿线村民及过往车辆由村办公室三岔路口往云星方向绕行，再经茶四路通行",
                "open_condition": "路面养护达到开放交通条件后，方可恢复通行。",
            },
            "fee_config": {
                "org_fee_enabled": True,
                "org_fee_name": "安全文明施工费及施工组织费",
                "org_fee_rate": "3",
                "org_fee_mode": "rate",
                "tax_enabled": True,
                "tax_rate": "3",
                "tax_base_mode": "direct_plus_org",
            },
            "measures": [
                {
                    "id": "m_cp_br",
                    "measure_type": "concrete_pavement",
                    "title": "水泥混凝土路面整治（三段合计）",
                    "enabled": True,
                    "sort_order": 1,
                    "config": {
                        "material": "C25普通",
                        "include_demolition": True,
                        "include_pouring": True,
                        "segments": [
                            {"name": "花院子处", "length_m": "15", "width_m": "4.5", "t_old_m": "0.20", "t_new_m": "0.20"},
                            {"name": "鱼塘处一段", "length_m": "25", "width_m": "4.5", "t_old_m": "0.20", "t_new_m": "0.20"},
                            {"name": "鱼塘处二段", "length_m": "47", "width_m": "4.5", "t_old_m": "0.20", "t_new_m": "0.20"},
                        ],
                    },
                }
            ],
            "cost_items": [
                {
                    "id": "ci_m_cp_br_concrete_demo",
                    "source_key": "m_cp_br:concrete_demo",
                    "unit_price": "95.00",
                    "price_locked": True,
                    "price_source": "人工锁定（含弃料处置）",
                    "enabled": True,
                    "sort_order": 1,
                }
            ],
        })

        # 示例3：百荣路鱼塘处路面及3m挡墙整治（PRD 用例 C + 合并上会基准，32,439.36元）
        self.save_full_project({
            "id": "demo_bairong_pond",
            "name": "百荣路鱼塘处路面及挡墙整治",
            "location": "百荣路鱼塘临水侧",
            "road_name": "百荣路",
            "doc_type": "报告",
            "funding_source": "农村公路养护资金",
            "proposer": "",
            "doc_date": "2026年11月23日",
            "problem_desc": "该处道路紧邻鱼塘，临水侧坡脚受水浸泡、冲刷，局部砌体和边坡塌落，路面开裂，存在路基失稳风险，拟实施路基防护及路面整治。",
            "construction_org": {
                "traffic_mode": "全封闭施工",
                "work_days": "5",
                "curing_days": "7",
                "detour": "村民和车辆由村办公室三岔路口经云星绕行至茶四路",
                "open_condition": "待路基、路面验收合格并具备通行条件后恢复交通。",
            },
            "fee_config": {
                "org_fee_enabled": True,
                "org_fee_name": "安全文明施工费及施工组织费",
                "org_fee_rate": "3",
                "org_fee_mode": "rate",
                "tax_enabled": True,
                "tax_rate": "3",
                "tax_base_mode": "direct_plus_org",
            },
            "measures": [
                {
                    "id": "m_cp_pond",
                    "measure_type": "concrete_pavement",
                    "title": "鱼塘处路面整治",
                    "enabled": True,
                    "sort_order": 1,
                    "config": {
                        "material": "C25普通",
                        "include_demolition": True,
                        "include_pouring": True,
                        "segments": [
                            {"name": "鱼塘处", "length_m": "12", "width_m": "4.5", "t_old_m": "0.20", "t_new_m": "0.20"}
                        ],
                    },
                },
                {
                    "id": "m_rw_pond",
                    "measure_type": "retaining_wall",
                    "title": "临水侧3m高挡墙",
                    "enabled": True,
                    "sort_order": 2,
                    "config": {
                        "length_m": "12",
                        "section_code": "TYS3-6-3M",
                        "position": "临水侧路肩墙",
                        "material": "C25片石混凝土",
                        "include_trench": False,
                        "include_riprap": True,
                        "riprap_length_m": "12",
                        "riprap_width_m": "1.36",
                        "riprap_depth_m": "2.0",
                        "include_backfill": False,
                        "include_drain": False,
                        "include_rebar": False,
                    },
                },
            ],
            "cost_items": [
                {
                    "id": "ci_m_cp_pond_concrete_demo",
                    "source_key": "m_cp_pond:concrete_demo",
                    "unit_price": "95.00",
                    "price_locked": True,
                    "price_source": "人工锁定",
                    "enabled": True,
                    "sort_order": 1,
                },
                {
                    "id": "ci_m_rw_pond_wall_riprap",
                    "source_key": "m_rw_pond:wall_riprap",
                    "unit_price": "80.00",
                    "price_locked": True,
                    "price_source": "人工锁定（包工包料含运）",
                    "enabled": True,
                    "sort_order": 2,
                },
            ],
        })

    # ---------- Settings ----------

    def get_settings(self) -> dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
            return {r["key"]: r["value"] for r in rows}

    def update_settings(self, updates: dict[str, str]) -> dict[str, str]:
        with self._connect() as conn:
            for k, v in updates.items():
                conn.execute(
                    "INSERT INTO app_settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (k, str(v)),
                )
        return self.get_settings()

    # ---------- Price Library ----------

    def list_prices(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM price_library ORDER BY price_type ASC, code ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_price(self, item: dict[str, Any]) -> dict[str, Any]:
        ts = now_iso()
        code = item.get("code") or f"U{uuid.uuid4().hex[:5].upper()}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO price_library
                (code, name, unit, price, price_type, category, source, period, spec, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(code) DO UPDATE SET
                    name=excluded.name,
                    unit=excluded.unit,
                    price=excluded.price,
                    price_type=excluded.price_type,
                    category=excluded.category,
                    source=excluded.source,
                    period=excluded.period,
                    spec=excluded.spec,
                    updated_at=excluded.updated_at
                """,
                (
                    code, item.get("name", ""), item.get("unit", "m³"), str(item.get("price", "0.00")),
                    item.get("price_type", "comprehensive"), item.get("category", "自定义"),
                    item.get("source", "人工维护"), item.get("period", today_dot()[:7]),
                    item.get("spec", ""), ts,
                ),
            )
            row = conn.execute("SELECT * FROM price_library WHERE code=?", (code,)).fetchone()
            return dict(row)

    def delete_price(self, code: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM price_library WHERE code=?", (code,))

    # ---------- Projects ----------

    def list_projects(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT p.*,
                    (SELECT COUNT(*) FROM photos ph WHERE ph.project_id = p.id) AS photo_count
                FROM projects p
                ORDER BY p.updated_at DESC
                """
            ).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                totals = json.loads(d.get("totals_json") or "{}")
                d["final_total"] = totals.get("final_total", "0.00")
                d["final_total_formatted"] = totals.get("final_total_formatted", "0.00")
                d["rmb_uppercase"] = totals.get("rmb_uppercase", "零元整")
                result.append(d)
            return result

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
            if not row:
                return None
            proj = dict(row)
            proj["construction_org"] = json.loads(proj.pop("construction_org_json") or "{}")
            proj["fee_config"] = json.loads(proj.pop("fee_config_json") or "{}")
            proj["report_draft"] = json.loads(proj.pop("report_draft_json") or "{}")
            proj["agenda_draft"] = json.loads(proj.pop("agenda_draft_json") or "{}")
            proj["contract_info"] = json.loads(proj.pop("contract_info_json") or "{}")
            proj["totals"] = json.loads(proj.pop("totals_json") or "{}")

            m_rows = conn.execute(
                "SELECT * FROM measure_items WHERE project_id=? ORDER BY sort_order ASC",
                (project_id,),
            ).fetchall()
            proj["measures"] = [
                {
                    "id": r["id"],
                    "measure_type": r["measure_type"],
                    "title": r["title"],
                    "enabled": bool(r["enabled"]),
                    "sort_order": r["sort_order"],
                    "config": json.loads(r["config_json"] or "{}"),
                }
                for r in m_rows
            ]

            c_rows = conn.execute(
                "SELECT * FROM cost_items WHERE project_id=? ORDER BY sort_order ASC",
                (project_id,),
            ).fetchall()
            proj["cost_items"] = [
                {
                    "id": r["id"],
                    "measure_id": r["measure_id"],
                    "source_key": r["source_key"],
                    "category": r["category"],
                    "name": r["name"],
                    "name_locked": bool(r["name_locked"]),
                    "unit": r["unit"],
                    "calc_qty": r["calc_qty"],
                    "is_manual_qty": bool(r["is_manual_qty"]),
                    "manual_qty": r["manual_qty"],
                    "effective_qty": r["effective_qty"],
                    "formula_text": r["formula_text"],
                    "unit_price": r["unit_price"],
                    "price_locked": bool(r["price_locked"]),
                    "price_source": r["price_source"],
                    "is_lump_sum": bool(r["is_lump_sum"]),
                    "lump_sum_amount": r["lump_sum_amount"],
                    "amount": r["amount"],
                    "enabled": bool(r["enabled"]),
                    "remark": r["remark"],
                    "remark_locked": bool(r["remark_locked"]),
                    "price_code": r["price_code"],
                    "sort_order": r["sort_order"],
                }
                for r in c_rows
            ]

            ph_rows = conn.execute(
                "SELECT * FROM photos WHERE project_id=? ORDER BY sort_order ASC, created_at ASC",
                (project_id,),
            ).fetchall()
            proj["photos"] = [
                {
                    **dict(r),
                    "include_in_report": bool(r["include_in_report"]),
                }
                for r in ph_rows
            ]

            snap_rows = conn.execute(
                "SELECT * FROM document_snapshots WHERE project_id=? ORDER BY created_at DESC LIMIT 20",
                (project_id,),
            ).fetchall()
            proj["snapshots"] = [dict(r) for r in snap_rows]

            # Recalculate live summary & warnings
            calc = sync_and_calculate(proj, self.price_map())
            proj["measure_summary"] = calc["measure_summary"]
            proj["warnings"] = calc["warnings"]
            proj["totals"] = calc["totals"]
            proj["data_fingerprint"] = calc["data_fingerprint"]

            # Check agenda staleness
            latest_agenda = next((s for s in proj["snapshots"] if s["doc_kind"] == "party_agenda"), None)
            proj["agenda_stale"] = bool(
                latest_agenda and latest_agenda["source_fingerprint"] != proj["data_fingerprint"]
            )
            return proj

    def create_project(self, payload: dict[str, Any]) -> dict[str, Any]:
        settings = self.get_settings()
        scenario = payload.get("scenario", "pavement_wall")
        pid = payload.get("id") or f"proj_{uuid.uuid4().hex[:10]}"
        name = (payload.get("name") or "未命名农村公路整治项目").strip()
        measures: list[dict[str, Any]] = []

        if scenario == "pavement_wall":
            measures = [
                {
                    "id": f"m_{uuid.uuid4().hex[:6]}",
                    "measure_type": "concrete_pavement",
                    "title": "水泥混凝土路面整治",
                    "enabled": True,
                    "sort_order": 1,
                    "config": {
                        "material": "C25普通",
                        "include_demolition": True,
                        "include_pouring": True,
                        "segments": [{"name": "整治段1", "length_m": "20", "width_m": "4.5", "t_old_m": "0.20", "t_new_m": "0.20"}],
                    },
                },
                {
                    "id": f"m_{uuid.uuid4().hex[:6]}",
                    "measure_type": "retaining_wall",
                    "title": "路肩挡墙",
                    "enabled": True,
                    "sort_order": 2,
                    "config": {
                        "length_m": "10",
                        "section_code": "TYS3-6-3M",
                        "position": "临空外侧路肩墙",
                        "material": "C25片石混凝土",
                        "include_trench": False,
                        "include_riprap": False,
                        "include_backfill": False,
                        "include_drain": False,
                        "include_rebar": False,
                    },
                },
            ]
        elif scenario == "concrete_only":
            measures = [
                {
                    "id": f"m_{uuid.uuid4().hex[:6]}",
                    "measure_type": "concrete_pavement",
                    "title": "水泥混凝土路面整治",
                    "enabled": True,
                    "sort_order": 1,
                    "config": {
                        "material": "C25普通",
                        "include_demolition": True,
                        "include_pouring": True,
                        "segments": [{"name": "整治段1", "length_m": "20", "width_m": "4.5", "t_old_m": "0.20", "t_new_m": "0.20"}],
                    },
                }
            ]
        elif scenario == "asphalt_base":
            measures = [
                {
                    "id": f"m_{uuid.uuid4().hex[:6]}",
                    "measure_type": "asphalt_pavement",
                    "title": "沥青路面及水稳基层整治",
                    "enabled": True,
                    "sort_order": 1,
                    "config": {
                        "asphalt_spec": "7cm AC-16沥青混凝土面层",
                        "base_spec": "30cm水泥稳定碎石基层（5.5%水泥含量）",
                        "include_excavation": True,
                        "segments": [
                            {"name": "K0+100", "length_m": "10", "width_m": "6.5", "t_asphalt_m": "0.07", "include_base": True, "t_base_m": "0.30"}
                        ],
                    },
                }
            ]
        elif scenario == "wall_only":
            measures = [
                {
                    "id": f"m_{uuid.uuid4().hex[:6]}",
                    "measure_type": "retaining_wall",
                    "title": "路肩挡墙",
                    "enabled": True,
                    "sort_order": 1,
                    "config": {
                        "length_m": "12",
                        "section_code": "TYS3-6-3M",
                        "position": "临空外侧路肩墙",
                        "material": "C25片石混凝土",
                        "include_trench": False,
                        "include_riprap": False,
                    },
                }
            ]
        elif scenario == "culvert_well":
            measures = [
                {
                    "id": f"m_{uuid.uuid4().hex[:6]}",
                    "measure_type": "culvert_well",
                    "title": "圆管涵与沉砂井",
                    "enabled": True,
                    "sort_order": 1,
                    "config": {
                        "include_culvert": True,
                        "culvert_spec": "D1000",
                        "culvert_length_m": "8",
                        "include_well": True,
                        "well_qty": "8",
                        "well_unit": "m³",
                    },
                }
            ]
        elif scenario == "emergency_slope":
            measures = [
                {
                    "id": f"m_{uuid.uuid4().hex[:6]}",
                    "measure_type": "emergency_slope",
                    "title": "滑坡/危岩应急抢险",
                    "enabled": True,
                    "sort_order": 1,
                    "config": {
                        "excavator_shifts": "2",
                        "labor_days": "4",
                        "earth_vol_m3": "100",
                        "haul_distance_km": "5",
                        "traffic_fee": "2000",
                        "mobilization_fee": "2000",
                    },
                }
            ]

        def _m(mtype, title, config):
            return {"id": f"m_{uuid.uuid4().hex[:6]}", "measure_type": mtype, "title": title,
                    "enabled": True, "sort_order": len(measures) + 1, "config": config}

        ditch_cfg = {"ditch_name": "边沟", "ditch_type": "rect_c20", "length_m": "30", "b_m": "0.40", "h_m": "0.40",
                     "t_m": "0.20", "tb_m": "0.15", "slope_m": "0", "include_excavation": True,
                     "include_cover": False, "include_clean": False}
        if scenario == "ditch_drainage":
            measures.append(_m("side_ditch", "边沟/排水沟", ditch_cfg))
        elif scenario == "pavement_drainage":
            measures.append(_m("concrete_pavement", "水泥混凝土路面整治", {
                "material": "C25普通", "include_demolition": True, "include_pouring": True,
                "include_base": True, "t_base_m": "0.20", "include_cushion": False,
                "segments": [{"name": "整治段1", "length_m": "20", "width_m": "4.5", "t_old_m": "0.20", "t_new_m": "0.20"}],
            }))
            measures.append(_m("side_ditch", "边沟/排水沟", dict(ditch_cfg, length_m="20")))
            measures.append(_m("culvert_well", "圆管涵与沉砂井", {
                "include_culvert": True, "culvert_spec": "D600", "culvert_length_m": "8", "include_bedding": True,
                "include_well": False, "well_qty": "1", "well_unit": "处",
            }))
        elif scenario == "pavement_repair":
            measures.append(_m("std_items", "路面养护修补", {"rows": [
                {"rid": "r1", "code": "P36", "mode": "dims", "l": "5", "w": "2", "qty": ""},
                {"rid": "r2", "code": "P38", "mode": "qty", "qty": "50"},
                {"rid": "r3", "code": "P39", "mode": "dims", "l": "100", "w": "4.5", "qty": ""},
                {"rid": "r4", "code": "P52", "mode": "qty", "qty": "50"},
            ]}))
        elif scenario == "safety_facilities":
            measures.append(_m("guardrail", "护栏工程", {
                "rail_type": "P70", "include_new": True, "new_length_m": "50", "include_restore": False,
                "restore_length_m": "0", "include_posts": True, "post_count": "10",
            }))
            measures.append(_m("std_items", "交通安全设施", {"rows": [
                {"rid": "r1", "code": "P75", "mode": "qty", "qty": "2"},
                {"rid": "r2", "code": "P76", "mode": "qty", "qty": "8"},
                {"rid": "r3", "code": "P78", "mode": "qty", "qty": "1"},
            ]}))

        data = {
            "id": pid,
            "name": name,
            "location": payload.get("location", ""),
            "road_name": payload.get("road_name", ""),
            "district": settings.get("default_district", "重庆市涪陵区李渡街道"),
            "dept_name": settings.get("default_dept_name", "重庆市涪陵区李渡街道社区事务服务中心"),
            "recipient": settings.get("default_recipient", "李渡街道办事处"),
            "doc_type": payload.get("doc_type") or "请示",
            "doc_style": "简洁领导版",
            "funding_source": payload.get("funding_source") or settings.get("default_funding_source", "农村公路养护资金"),
            "proposer": settings.get("default_proposer", ""),
            "doc_date": today_cn(),
            "budget_cap": payload.get("budget_cap", ""),
            "problem_desc": payload.get("problem_desc", ""),
            "construction_org": {
                "traffic_mode": "全封闭施工",
                "work_days": "3",
                "curing_days": "5",
                "detour": "",
                "open_condition": "施工期间实行全封闭施工，待混凝土达到规定通车强度并经验收合格后开放交通。",
            },
            "fee_config": {
                "org_fee_enabled": True,
                "org_fee_name": "安全文明施工费及施工组织费",
                "org_fee_rate": "3",
                "org_fee_mode": "rate",
                "tax_enabled": True,
                "tax_rate": "3",
                "tax_base_mode": "direct_plus_org",
            },
            "measures": payload.get("measures") if "measures" in payload else measures,
            "cost_items": payload.get("cost_items", []),
        }
        return self.save_full_project(data)

    def copy_project(self, source_id: str, prices_only: bool = False, new_name: str | None = None) -> dict[str, Any]:
        src = self.get_project(source_id)
        if not src:
            raise KeyError("源项目不存在")
        pid = f"proj_{uuid.uuid4().hex[:10]}"
        if prices_only:
            # PRD §3.2: 只复制单价和费率，不复制照片、尺寸、勾选状态
            price_map = {
                c.get("price_code"): c.get("unit_price")
                for c in src.get("cost_items", [])
                if c.get("price_code")
            }
            for code, price in price_map.items():
                with self._connect() as conn:
                    conn.execute(
                        "UPDATE price_library SET price=?, updated_at=? WHERE code=?",
                        (price, now_iso(), code),
                    )
            return self.create_project({
                "id": pid,
                "name": new_name or f"{src['name']}（复用单价新项目）",
                "scenario": "custom",
                "funding_source": src.get("funding_source", "农村公路养护资金"),
            })
        else:
            clone = copy.deepcopy(src)
            clone["id"] = pid
            clone["name"] = new_name or f"{src['name']}（副本）"
            clone["doc_date"] = today_cn()
            clone.pop("photos", None)
            clone.pop("snapshots", None)
            # Re-id measures and cost items
            id_map = {}
            for m in clone.get("measures", []):
                old_id = m["id"]
                new_id = f"m_{uuid.uuid4().hex[:6]}"
                id_map[old_id] = new_id
                m["id"] = new_id
            for c in clone.get("cost_items", []):
                c["id"] = f"ci_{uuid.uuid4().hex[:8]}"
                if c.get("measure_id") in id_map:
                    old_mid = c["measure_id"]
                    c["measure_id"] = id_map[old_mid]
                    if c.get("source_key") and c["source_key"].startswith(old_mid + ":"):
                        c["source_key"] = id_map[old_mid] + c["source_key"][len(old_mid):]
            return self.save_full_project(clone)

    def save_full_project(self, data: dict[str, Any]) -> dict[str, Any]:
        pid = data.get("id") or f"proj_{uuid.uuid4().hex[:10]}"
        data["id"] = pid
        calc = sync_and_calculate(data, self.price_map())
        cost_items = calc["cost_items"]
        totals = calc["totals"]
        fingerprint = calc["data_fingerprint"]
        ts = now_iso()

        with self._connect() as conn:
            exists = conn.execute("SELECT created_at FROM projects WHERE id=?", (pid,)).fetchone()
            created_at = exists["created_at"] if exists else ts

            conn.execute(
                """
                INSERT INTO projects (
                    id, name, location, road_name, district, dept_name, recipient,
                    doc_type, doc_style, funding_source, proposer, doc_date, budget_cap,
                    problem_desc, construction_org_json, fee_config_json,
                    report_draft_json, agenda_draft_json, contract_info_json,
                    totals_json, data_fingerprint, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    location=excluded.location,
                    road_name=excluded.road_name,
                    district=excluded.district,
                    dept_name=excluded.dept_name,
                    recipient=excluded.recipient,
                    doc_type=excluded.doc_type,
                    doc_style=excluded.doc_style,
                    funding_source=excluded.funding_source,
                    proposer=excluded.proposer,
                    doc_date=excluded.doc_date,
                    budget_cap=excluded.budget_cap,
                    problem_desc=excluded.problem_desc,
                    construction_org_json=excluded.construction_org_json,
                    fee_config_json=excluded.fee_config_json,
                    report_draft_json=excluded.report_draft_json,
                    agenda_draft_json=excluded.agenda_draft_json,
                    contract_info_json=excluded.contract_info_json,
                    totals_json=excluded.totals_json,
                    data_fingerprint=excluded.data_fingerprint,
                    updated_at=excluded.updated_at
                """,
                (
                    pid,
                    data.get("name", "未命名整治项目"),
                    data.get("location", ""),
                    data.get("road_name", ""),
                    data.get("district", "重庆市涪陵区李渡街道"),
                    data.get("dept_name", "重庆市涪陵区李渡街道社区事务服务中心"),
                    data.get("recipient", "李渡街道办事处"),
                    data.get("doc_type", "报告"),
                    data.get("doc_style", "简洁领导版"),
                    data.get("funding_source", "农村公路养护资金"),
                    data.get("proposer", ""),
                    data.get("doc_date") or today_cn(),
                    str(data.get("budget_cap") or ""),
                    data.get("problem_desc", ""),
                    json.dumps(data.get("construction_org") or {}, ensure_ascii=False),
                    json.dumps(data.get("fee_config") or {}, ensure_ascii=False),
                    json.dumps(data.get("report_draft") or {}, ensure_ascii=False),
                    json.dumps(data.get("agenda_draft") or {}, ensure_ascii=False),
                    json.dumps(data.get("contract_info") or {}, ensure_ascii=False),
                    json.dumps(totals, ensure_ascii=False),
                    fingerprint,
                    created_at,
                    ts,
                ),
            )

            # Replace measures cleanly
            conn.execute("DELETE FROM measure_items WHERE project_id=?", (pid,))
            for idx, m in enumerate(data.get("measures") or [], 1):
                mid = m.get("id") or f"m_{uuid.uuid4().hex[:6]}"
                conn.execute(
                    """
                    INSERT INTO measure_items (id, project_id, measure_type, title, enabled, sort_order, config_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mid, pid, m.get("measure_type", "custom"),
                        m.get("title", ""), 1 if m.get("enabled", True) else 0,
                        m.get("sort_order", idx),
                        json.dumps(m.get("config") or {}, ensure_ascii=False),
                    ),
                )

            # Replace synced cost_items cleanly
            conn.execute("DELETE FROM cost_items WHERE project_id=?", (pid,))
            for idx, c in enumerate(cost_items, 1):
                cid = c.get("id") or f"ci_{uuid.uuid4().hex[:8]}"
                conn.execute(
                    """
                    INSERT INTO cost_items (
                        id, project_id, measure_id, source_key, category, name, name_locked,
                        unit, calc_qty, is_manual_qty, manual_qty, effective_qty, formula_text,
                        unit_price, price_locked, price_source, is_lump_sum, lump_sum_amount,
                        amount, enabled, remark, remark_locked, price_code, sort_order
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cid, pid, c.get("measure_id"), c.get("source_key"),
                        c.get("category", "其他工程"), c.get("name", ""),
                        1 if c.get("name_locked") else 0,
                        c.get("unit", "m³"), str(c.get("calc_qty", "0.00")),
                        1 if c.get("is_manual_qty") else 0,
                        str(c.get("manual_qty", "0.00")),
                        str(c.get("effective_qty", "0.00")),
                        c.get("formula_text", ""),
                        str(c.get("unit_price", "0.00")),
                        1 if c.get("price_locked") else 0,
                        c.get("price_source", "本地综合价库"),
                        1 if c.get("is_lump_sum") else 0,
                        str(c.get("lump_sum_amount", "0.00")),
                        str(c.get("amount", "0.00")),
                        1 if c.get("enabled", True) else 0,
                        c.get("remark", ""),
                        1 if c.get("remark_locked") else 0,
                        c.get("price_code"),
                        c.get("sort_order", idx),
                    ),
                )

        return self.get_project(pid)  # type: ignore[return-value]

    def delete_project(self, project_id: str) -> None:
        with self._connect() as conn:
            ph_rows = conn.execute(
                "SELECT stored_path, thumb_path FROM photos WHERE project_id=?", (project_id,)
            ).fetchall()
            conn.execute("DELETE FROM projects WHERE id=?", (project_id,))
        for r in ph_rows:
            for p in (r["stored_path"], r["thumb_path"]):
                try:
                    if p and Path(p).exists():
                        Path(p).unlink()
                except OSError:
                    pass

    # ---------- Photos ----------

    def add_photo(self, project_id: str, filename: str, raw_bytes: bytes, caption: str = "") -> dict[str, Any]:
        ext = Path(filename).suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
            raise ValueError(f"不支持的图片格式：{ext}（请使用 JPG / PNG / WebP）")
        ph_id = f"ph_{uuid.uuid4().hex[:10]}"
        proj_photo_dir = self.photos_dir / project_id
        proj_thumb_dir = self.thumbs_dir / project_id
        proj_photo_dir.mkdir(parents=True, exist_ok=True)
        proj_thumb_dir.mkdir(parents=True, exist_ok=True)

        stored_path = proj_photo_dir / f"{ph_id}{ext}"
        stored_path.write_bytes(raw_bytes)

        # Generate thumbnail preserving EXIF orientation without modifying original
        thumb_path = proj_thumb_dir / f"{ph_id}.jpg"
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGB")
            img.thumbnail((640, 640))
            img.save(thumb_path, format="JPEG", quality=84)

        ts = now_iso()
        with self._connect() as conn:
            max_ord = conn.execute(
                "SELECT COALESCE(MAX(sort_order), 0) FROM photos WHERE project_id=?", (project_id,)
            ).fetchone()[0]
            default_cap = caption or Path(filename).stem
            conn.execute(
                """
                INSERT INTO photos (
                    id, project_id, filename, stored_path, thumb_path, caption,
                    stage, include_in_report, rotation, sort_order, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, '整治前', 1, 0, ?, ?)
                """,
                (ph_id, project_id, filename, str(stored_path), str(thumb_path), default_cap, max_ord + 1, ts),
            )
            conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (ts, project_id))
            row = conn.execute("SELECT * FROM photos WHERE id=?", (ph_id,)).fetchone()
            return {**dict(row), "include_in_report": bool(row["include_in_report"])}

    def update_photo(self, photo_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM photos WHERE id=?", (photo_id,)).fetchone()
            if not row:
                raise KeyError("照片不存在")
            allowed = ("caption", "stage", "segment_ref", "include_in_report", "rotation", "sort_order", "ai_finding")
            fields = []
            vals = []
            for k in allowed:
                if k in updates:
                    v = updates[k]
                    if k == "include_in_report":
                        v = 1 if v else 0
                    if k == "rotation":
                        v = int(v) % 360
                    fields.append(f"{k}=?")
                    vals.append(v)
            if fields:
                vals.append(photo_id)
                conn.execute(f"UPDATE photos SET {', '.join(fields)} WHERE id=?", vals)
                conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now_iso(), row["project_id"]))
            updated = conn.execute("SELECT * FROM photos WHERE id=?", (photo_id,)).fetchone()
            return {**dict(updated), "include_in_report": bool(updated["include_in_report"])}

    def delete_photo(self, photo_id: str) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT stored_path, thumb_path, project_id FROM photos WHERE id=?", (photo_id,)).fetchone()
            if not row:
                return
            conn.execute("DELETE FROM photos WHERE id=?", (photo_id,))
            conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now_iso(), row["project_id"]))
        for p in (row["stored_path"], row["thumb_path"]):
            try:
                if p and Path(p).exists():
                    Path(p).unlink()
            except OSError:
                pass

    def get_photo(self, photo_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM photos WHERE id=?", (photo_id,)).fetchone()
            return dict(row) if row else None

    # ---------- Snapshots ----------

    def record_snapshot(
        self,
        project_id: str,
        doc_kind: str,
        title: str,
        source_fingerprint: str,
        total_amount: str,
        content_json: dict[str, Any],
        file_path: str,
        pdf_path: str = "",
    ) -> dict[str, Any]:
        sid = f"snap_{uuid.uuid4().hex[:10]}"
        ts = now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO document_snapshots
                (id, project_id, doc_kind, title, source_fingerprint, total_amount, content_json, file_path, pdf_path, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (sid, project_id, doc_kind, title, source_fingerprint, total_amount, json.dumps(content_json, ensure_ascii=False), file_path, pdf_path, ts),
            )
            row = conn.execute("SELECT * FROM document_snapshots WHERE id=?", (sid,)).fetchone()
            return dict(row)

    # ---------- Custom Budget Templates ----------

    def list_budget_templates(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM custom_budget_templates ORDER BY created_at DESC").fetchall()
            return [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "description": r["description"],
                    "items": json.loads(r["items_json"]),
                    "fee_config": json.loads(r["fee_config_json"] or "{}"),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]

    def save_budget_template(self, name: str, description: str, items: list[dict[str, Any]], fee_config: dict[str, Any]) -> dict[str, Any]:
        tid = f"tpl_{uuid.uuid4().hex[:8]}"
        ts = now_iso()
        clean_items = [
            {
                "category": i.get("category", "其他工程"),
                "name": i.get("name", ""),
                "unit": i.get("unit", "m³"),
                "unit_price": i.get("unit_price", "0.00"),
                "remark": i.get("remark", ""),
                "price_code": i.get("price_code"),
            }
            for i in items if i.get("enabled", True)
        ]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO custom_budget_templates (id, name, description, items_json, fee_config_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (tid, name, description, json.dumps(clean_items, ensure_ascii=False), json.dumps(fee_config, ensure_ascii=False), ts),
            )
        return {"id": tid, "name": name, "description": description, "items": clean_items, "fee_config": fee_config, "created_at": ts}

    # ---------- Backup & Restore ----------

    def create_backup_zip(self) -> Path:
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        out_zip = self.backups_dir / f"lidu_roadplan_backup_{stamp}.zip"
        with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            if self.db_path.exists():
                zf.write(self.db_path, "lidu_roadplan.db")
            if self.photos_dir.exists():
                for p in self.photos_dir.rglob("*"):
                    if p.is_file():
                        zf.write(p, str(Path("photos") / p.relative_to(self.photos_dir)))
        return out_zip

    def restore_backup_zip(self, zip_bytes: bytes) -> None:
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            if "lidu_roadplan.db" not in zf.namelist():
                raise ValueError("备份包中缺少 lidu_roadplan.db 数据库文件")
            tmp_db = self.data_dir / "lidu_roadplan.restore.db"
            tmp_db.write_bytes(zf.read("lidu_roadplan.db"))
            shutil.move(str(tmp_db), str(self.db_path))
            for name in zf.namelist():
                if name.startswith("photos/") and not name.endswith("/"):
                    target = self.data_dir / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zf.read(name))
