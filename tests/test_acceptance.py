"""Automated acceptance test suite for LiDu RoadPlan V1.2 (PRD Cases A–G)."""

from __future__ import annotations

import base64
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

import docx
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.calc_engine import rmb_uppercase, sync_and_calculate
from backend.db import Database
from backend.deepseek_client import DeepSeekClient, DeepSeekError
from backend.doc_generator import (
    build_agenda_sections,
    build_report_paragraphs,
    generate_acceptance_docx,
    generate_contract_docx,
    generate_field_measurement_docx,
    generate_party_agenda_docx,
    generate_report_docx,
)
from backend.secrets_store import SecretStore
from backend.server import create_server


def make_test_jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), color=(90, 130, 175)).save(buf, format="JPEG")
    return buf.getvalue()


class TestPRDAlignment(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmpdir.name)
        self.db = Database(self.data_dir)
        self.tpl_agenda = ROOT / "assets" / "templates" / "party_agenda_template.docx"

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_case_a_concrete_pavement_multi_segment(self):
        """用例 A：纯路面、多段合计（15m + 25m + 47m = 87m × 4.5m × 0.20m）."""
        proj = self.db.create_project({
            "name": "百荣路路面整治测试",
            "scenario": "concrete_only",
            "measures": [
                {
                    "id": "m1",
                    "measure_type": "concrete_pavement",
                    "title": "水泥路面三段",
                    "enabled": True,
                    "config": {
                        "material": "C25普通",
                        "include_demolition": True,
                        "include_pouring": True,
                        "segments": [
                            {"name": "花院子", "length_m": "15", "width_m": "4.5", "t_old_m": "0.20", "t_new_m": "0.20"},
                            {"name": "鱼塘1", "length_m": "25", "width_m": "4.5", "t_old_m": "0.20", "t_new_m": "0.20"},
                            {"name": "鱼塘2", "length_m": "47", "width_m": "4.5", "t_old_m": "0.20", "t_new_m": "0.20"},
                        ],
                    },
                }
            ],
        })
        ms = proj["measure_summary"]
        self.assertEqual(ms["concrete_total_length_m"], "87.00")
        self.assertEqual(ms["concrete_total_area_m2"], "391.50")
        self.assertEqual(ms["concrete_demo_vol_m3"], "78.30")
        self.assertEqual(ms["concrete_new_vol_m3"], "78.30")
        # Must NOT automatically include retaining wall, riprap, or drainage
        names = [c["name"] for c in proj["cost_items"]]
        self.assertEqual(len(names), 2)
        for forbidden in ("挡墙", "换填", "泄水孔", "围堰"):
            self.assertFalse(any(forbidden in n for n in names))

    def test_case_b_longtang_6m_wall_and_early_strength_pavement(self):
        """用例 B：龙塘村 6m 外挡墙 + 早强路面，精确总计 66,354.53 元及取消护栏联动."""
        proj = self.db.get_project("demo_longtang_6m")
        self.assertIsNotNone(proj)
        t = proj["totals"]
        self.assertEqual(t["direct_total"], "62545.50")
        self.assertEqual(t["org_fee_amount"], "1876.37")
        self.assertEqual(t["tax_amount"], "1932.66")
        self.assertEqual(t["final_total"], "66354.53")
        self.assertEqual(t["rmb_uppercase"], "陆万陆仟叁佰伍拾肆元伍角叁分")

        # Add 2 photos and export 3-page report Word
        self.db.add_photo(proj["id"], "site1.jpg", make_test_jpeg(), "临空侧路肩坍塌现场")
        self.db.add_photo(proj["id"], "site2.jpg", make_test_jpeg(), "路面纵横向裂缝现场")
        proj = self.db.get_project(proj["id"])
        docx_path = generate_report_docx(proj, self.data_dir / "exports")
        self.assertTrue(docx_path.exists())
        self.assertTrue(docx_path.name.isascii(), f"Filename must be ASCII: {docx_path.name}")

        doc = docx.Document(str(docx_path))
        # Verify 2 sections: Portrait (Body+Photos) and Landscape (1-page Budget List)
        self.assertEqual(len(doc.sections), 2)
        self.assertEqual(doc.sections[0].orientation, 0)  # PORTRAIT
        self.assertEqual(doc.sections[1].orientation, 1)  # LANDSCAPE
        full_text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("66,354.53", full_text)
        self.assertIn("陆万陆仟叁佰伍拾肆元伍角叁分", full_text)
        # Budget table is the last table
        budget_tbl = doc.tables[-1]
        self.assertEqual(budget_tbl.rows[-1].cells[5].text.strip(), "66,354.53")

        # Uncheck guardrail -> verify total, report narrative, and agenda update synchronously
        for c in proj["cost_items"]:
            if "护栏" in c["name"]:
                c["enabled"] = False
        proj2 = self.db.save_full_project(proj)
        self.assertEqual(proj2["totals"]["direct_total"], "60145.50")
        self.assertNotEqual(proj2["totals"]["final_total"], "66354.53")
        paras2 = "\n".join(build_report_paragraphs(proj2))
        self.assertNotIn("护栏", paras2)
        self.assertIn(proj2["totals"]["final_total_formatted"], paras2)

    def test_case_c_wall_height_switch_3m_to_6m(self):
        """用例 C：12m 挡墙 3m(43.08m³) 切换 6m(132.60m³) 自动联动."""
        data = {
            "name": "3m挡墙切换测试",
            "measures": [
                {
                    "id": "w1",
                    "measure_type": "retaining_wall",
                    "title": "路肩挡墙",
                    "enabled": True,
                    "config": {
                        "length_m": "12",
                        "section_code": "TYS3-6-3M",
                        "position": "临空外侧路肩墙",
                        "material": "C25片石混凝土",
                    },
                }
            ],
            "cost_items": [],
        }
        res3 = sync_and_calculate(data)
        self.assertEqual(res3["measure_summary"]["wall_total_vol_m3"], "43.08")

        data["measures"][0]["config"]["section_code"] = "TYS3-6-6M"
        data["cost_items"] = res3["cost_items"]
        res6 = sync_and_calculate(data)
        self.assertEqual(res6["measure_summary"]["wall_total_vol_m3"], "132.60")
        self.assertEqual(res6["cost_items"][0]["effective_qty"], "132.60")

    def test_case_d_manual_price_lock_and_persistence(self):
        """用例 D：人工改价、删项、锁价保护与重启持久化."""
        proj = self.db.get_project("demo_bairong_pond")
        # Change riprap unit price from 80 -> 60
        for c in proj["cost_items"]:
            if "片石换填" in c["name"]:
                c["unit_price"] = "60.00"
                c["price_locked"] = True
        saved = self.db.save_full_project(proj)
        riprap = next(c for c in saved["cost_items"] if "片石换填" in c["name"])
        self.assertEqual(riprap["amount"], "1958.40")  # 32.64 * 60
        self.assertTrue(riprap["price_locked"])

        # Re-open Database from disk (simulating app restart)
        db2 = Database(self.data_dir)
        reloaded = db2.get_project("demo_bairong_pond")
        riprap2 = next(c for c in reloaded["cost_items"] if "片石换填" in c["name"])
        self.assertEqual(riprap2["unit_price"], "60.00")
        self.assertEqual(riprap2["amount"], "1958.40")
        self.assertTrue(riprap2["price_locked"])

    def test_case_e_party_committee_agenda_single_and_merged(self):
        """用例 E：党工委议题审批表（原版 6×6 模板 + 审批栏留空 + 百荣路两方案合并 81,865.10元）."""
        p1 = self.db.get_project("demo_bairong_road")
        p2 = self.db.get_project("demo_bairong_pond")
        self.assertEqual(p1["totals"]["final_total"], "49425.74")
        self.assertEqual(p2["totals"]["final_total"], "32439.36")

        merged_path = generate_party_agenda_docx([p1, p2], self.tpl_agenda, self.data_dir / "exports")
        self.assertTrue(merged_path.exists())
        doc = docx.Document(str(merged_path))
        tbl = doc.tables[0]
        self.assertEqual(len(tbl.rows), 6)
        self.assertEqual(len(tbl.columns), 6)
        body_cell_text = tbl.rows[2].cells[1].text
        self.assertIn("49,425.74", body_cell_text)
        self.assertIn("32,439.36", body_cell_text)
        self.assertIn("81,865.10", body_cell_text)
        # Approval opinion rows 3, 4, 5 MUST remain blank / unapproved
        self.assertNotIn("已同意", tbl.rows[3].cells[1].text)
        self.assertEqual(tbl.rows[4].cells[1].text.strip(), "分管领导意见：")
        self.assertIn("主要领导意见", tbl.rows[5].cells[1].text)

    def test_case_f_deepseek_offline_degradation_and_dpapi(self):
        """用例 F：DeepSeek 无效 Key / 断网降级 + Windows DPAPI 安全凭据存储."""
        store = SecretStore(self.data_dir)
        store.set_secret("deepseek_api_key", "sk-test-secret-1234567890")
        self.assertEqual(store.get_secret("deepseek_api_key"), "sk-test-secret-1234567890")
        self.assertIn("••••", store.mask_secret("deepseek_api_key"))
        # Raw encrypted file must NOT contain plaintext API key
        raw_bytes = (self.data_dir / ".secrets.dpapi").read_bytes()
        self.assertNotIn(b"sk-test-secret-1234567890", raw_bytes)

        # Empty key degrades gracefully
        client = DeepSeekClient(api_key="", base_url="https://127.0.0.1:1", model="deepseek-flash")
        with self.assertRaises(DeepSeekError) as ctx:
            client.test_connection()
        self.assertIn("AI 功能暂不可用", str(ctx.exception))

        # Invalid unreachable URL degrades gracefully
        client2 = DeepSeekClient(api_key="sk-invalid", base_url="http://127.0.0.1:1", model="deepseek-flash")
        with self.assertRaises(DeepSeekError) as ctx2:
            client2.test_connection()
        self.assertIn("AI", str(ctx2.exception))

    def test_case_g_asphalt_base_and_companion_docs(self):
        """用例 G（V1.2 新增）：原渝丰线319沥青+水稳多段整治及同源合同/收方单/验收单一致性."""
        proj = self.db.create_project({
            "name": "原渝丰线石泉至致韩段路面整治",
            "location": "原渝丰线319 K4+230、K2+310",
            "scenario": "asphalt_base",
            "measures": [
                {
                    "id": "ma1",
                    "measure_type": "asphalt_pavement",
                    "title": "沥青路面＋水稳基层",
                    "enabled": True,
                    "config": {
                        "asphalt_spec": "7cm AC-16沥青混凝土面层",
                        "base_spec": "30cm水泥稳定碎石基层（5.5%水泥含量）",
                        "include_excavation": True,
                        "segments": [
                            {"name": "K4+230", "length_m": "8.5", "width_m": "7.5", "t_asphalt_m": "0.07", "include_base": True, "t_base_m": "0.30"},
                            {"name": "K2+310", "length_m": "11.0", "width_m": "6.5", "t_asphalt_m": "0.07", "include_base": False, "t_base_m": "0.00"},
                        ],
                    },
                }
            ],
        })
        ms = proj["measure_summary"]
        self.assertEqual(ms["asphalt_total_area_m2"], "135.25")
        self.assertEqual(ms["asphalt_base_vol_m3"], "19.13")  # 63.75 * 0.30 = 19.125 -> ROUND_HALF_UP = 19.13
        self.assertEqual(ms["asphalt_exc_vol_m3"], "28.60")   # 23.59 + 5.01 = 28.60

        contract_path = generate_contract_docx(proj, self.data_dir / "exports")
        measure_path = generate_field_measurement_docx(proj, self.data_dir / "exports")
        accept_path = generate_acceptance_docx(proj, self.data_dir / "exports")
        for p in (contract_path, measure_path, accept_path):
            self.assertTrue(p.exists())
        c_text = "\n".join(par.text for par in docx.Document(str(contract_path)).paragraphs)
        self.assertIn(proj["totals"]["final_total_formatted"].replace(",", ""), c_text)  # 合同金额按街道合同格式不加千分位
        self.assertIn(proj["totals"]["rmb_uppercase"], c_text)

    def test_rmb_uppercase_edge_cases(self):
        """人民币大写边界校验."""
        self.assertEqual(rmb_uppercase("0.00"), "零元整")
        self.assertEqual(rmb_uppercase("66354.53"), "陆万陆仟叁佰伍拾肆元伍角叁分")
        self.assertEqual(rmb_uppercase("81865.10"), "捌万壹仟捌佰陆拾伍元壹角整")
        self.assertEqual(rmb_uppercase("30951.00"), "叁万零玖佰伍拾壹元整")
        self.assertEqual(rmb_uppercase("10005.05"), "壹万零伍元零伍分")

    def test_http_server_end_to_end(self):
        """端到端本地 HTTP API 与前端静态资源 smoke test."""
        httpd, _ = create_server(host="127.0.0.1", port=0, data_dir=self.data_dir)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(f"http://127.0.0.1:{port}/api/health", timeout=5) as r:
                health = json.loads(r.read().decode("utf-8"))
                self.assertTrue(health["ok"])
            with opener.open(f"http://127.0.0.1:{port}/", timeout=5) as r:
                html = r.read().decode("utf-8")
                self.assertIn("李渡街道农村公路整治方案智能编制系统", html)
            with opener.open(f"http://127.0.0.1:{port}/api/projects", timeout=5) as r:
                projs = json.loads(r.read().decode("utf-8"))["projects"]
                self.assertGreaterEqual(len(projs), 3)
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
