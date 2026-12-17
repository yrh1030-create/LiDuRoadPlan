"""V2.0 regression tests: standard items, side ditch, culvert/guardrail repricing, price import."""

import io
import unittest
from decimal import Decimal

from backend.calc_engine import sync_and_calculate
from backend.price_fetcher import parse_price_document
from backend.standard_items import DEFAULT_PRICE_LIBRARY, PRICE_BY_CODE


def _project(measures, cost_items=None):
    return {"measures": measures, "cost_items": cost_items or [], "fee_config": {}}


def _items(res):
    return {c["source_key"]: c for c in res["cost_items"]}


class TestV2(unittest.TestCase):
    def test_library_has_rural_road_items(self):
        names = " ".join(p["name"] for p in DEFAULT_PRICE_LIBRARY)
        for kw in ("管涵", "挡墙", "护栏", "水泥稳定碎石", "边沟", "沉砂井", "示警桩"):
            self.assertIn(kw, names)
        self.assertEqual(PRICE_BY_CODE["P14"]["price"], "990.00")
        self.assertEqual(PRICE_BY_CODE["P10"]["price"], "200.00")

    def test_side_ditch_rect_section(self):
        m = {"id": "m1", "measure_type": "side_ditch", "enabled": True, "config": {
            "ditch_type": "rect_c20", "ditch_name": "边沟", "length_m": "30",
            "b_m": "0.40", "h_m": "0.40", "t_m": "0.20", "tb_m": "0.15", "include_excavation": True}}
        it = _items(sync_and_calculate(_project([m])))
        # (0.4+0.4)*(0.4+0.15) - 0.4*0.4 = 0.28 m3/m
        self.assertEqual(Decimal(it["m1:ditch_body"]["calc_qty"]), Decimal("8.40"))
        self.assertEqual(Decimal(it["m1:ditch_exc"]["calc_qty"]), Decimal("13.20"))

    def test_std_items_dims_and_qty(self):
        m = {"id": "m2", "measure_type": "std_items", "enabled": True, "config": {"rows": [
            {"rid": "a", "code": "P08", "mode": "dims", "l": "10", "w": "4", "h": "0.3"},
            {"rid": "b", "code": "P73", "mode": "qty", "qty": "12"}]}}
        it = _items(sync_and_calculate(_project([m])))
        self.assertEqual(Decimal(it["m2:std:b"]["calc_qty"]), Decimal("12"))
        self.assertTrue(it["m2:std:a"]["calc_qty"])

    def test_culvert_spec_change_reprices_unless_locked(self):
        cfg = {"include_culvert": True, "culvert_spec": "D1000", "culvert_length_m": "8", "include_well": False}
        m = {"id": "m3", "measure_type": "culvert_well", "enabled": True, "config": dict(cfg)}
        res = sync_and_calculate(_project([m]))
        self.assertEqual(_items(res)["m3:culvert_pipe"]["unit_price"], "990.00")
        m["config"]["culvert_spec"] = "D600"
        res2 = sync_and_calculate(_project([m], res["cost_items"]))
        pipe = _items(res2)["m3:culvert_pipe"]
        self.assertEqual(pipe["price_code"], "P55")
        self.assertEqual(pipe["unit_price"], PRICE_BY_CODE["P55"]["price"])
        # a locked price survives a spec change
        pipe["unit_price"], pipe["price_locked"] = "777.00", True
        m["config"]["culvert_spec"] = "D800"
        res3 = sync_and_calculate(_project([m], res2["cost_items"]))
        self.assertEqual(_items(res3)["m3:culvert_pipe"]["unit_price"], "777.00")

    def test_new_items_use_price_map(self):
        m = {"id": "m4", "measure_type": "guardrail", "enabled": True,
             "config": {"rail_type": "P10", "include_new": True, "new_length_m": "10"}}
        res = sync_and_calculate(_project([m]), {"P10": "230.00"})
        self.assertEqual(_items(res)["m4:guardrail_new"]["unit_price"], "230.00")

    def test_parse_excel_price_document(self):
        import openpyxl

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["重庆市建设工程材料价格信息 2026年第11期"])
        ws.append(["序号", "材料名称", "规格型号", "单位", "含税价", "除税价"])
        ws.append(["1", "商品混凝土", "C25", "m³", "470", "456"])
        ws.append(["2", "热轧带肋钢筋", "HRB400 Φ12", "t", "3650", "3230"])
        buf = io.BytesIO()
        wb.save(buf)
        res = parse_price_document(buf.getvalue(), "cq.xlsx", True)
        self.assertTrue(res["ok"])
        self.assertIn("2026年第11期", res["period"])
        conc = [c for c in res["candidates"] if "C25" in c["name"]]
        self.assertTrue(conc)
        self.assertEqual(Decimal(conc[0]["new_price"]), Decimal("470"))
        res2 = parse_price_document(buf.getvalue(), "cq.xlsx", False)
        conc2 = [c for c in res2["candidates"] if "C25" in c["name"]]
        self.assertEqual(Decimal(conc2[0]["new_price"]), Decimal("456"))


if __name__ == "__main__":
    unittest.main()


class TestV21(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_upgrade_backup_before_migration(self):
        from backend.db import Database

        Database(self.dir, app_version="2.0.0")
        self.assertFalse(list((self.dir / "backups").glob("升级前自动备份_*.db")))  # 全新安装不备份
        Database(self.dir, app_version="2.0.0")
        self.assertFalse(list((self.dir / "backups").glob("升级前自动备份_*.db")))  # 同版本不重复备份
        db = Database(self.dir, app_version="2.1.0")
        backups = list((self.dir / "backups").glob("升级前自动备份_*.db"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(db.upgrade_backup_path, backups[0])

    def test_reexport_after_budget_change_gives_new_file_with_new_total(self):
        import docx
        from backend.db import Database
        from backend.doc_generator import build_report_paragraphs, generate_report_docx

        db = Database(self.dir, app_version="2.1.0")
        proj = db.create_project({"name": "测试路面整治", "scenario": "pavement_wall"})
        self.assertEqual(proj["doc_type"], "请示")  # V2.1 默认请示
        p1 = generate_report_docx(proj, db.exports_dir)
        doc_open = open(p1, "rb")  # 模拟旧文件仍在 Word 中打开
        try:
            proj["measures"][0]["config"]["segments"][0]["length_m"] = "40"
            proj = db.save_full_project(proj)
            p2 = generate_report_docx(proj, db.exports_dir, custom_paragraphs=build_report_paragraphs(proj))
        finally:
            doc_open.close()
        self.assertNotEqual(p1, p2)
        text = "\n".join(c.text for t in docx.Document(str(p2)).tables for r in t.rows for c in r.cells)
        self.assertIn(proj["totals"]["final_total_formatted"], text)

    def test_contract_has_both_addresses(self):
        import docx
        from backend.db import Database
        from backend.doc_generator import generate_contract_docx

        db = Database(self.dir, app_version="2.1.0")
        proj = db.create_project({"name": "测试挡墙整治", "location": "某某村2组"})
        proj["contract_info"] = {"contractor_name": "重庆测试建筑工程有限公司", "contractor_address": "重庆市涪陵区测试路1号"}
        path = generate_contract_docx(proj, db.exports_dir)
        d = docx.Document(str(path))
        text = "\n".join(p.text for p in d.paragraphs) + "\n".join(c.text for t in d.tables for r in t.rows for c in r.cells)
        self.assertIn("地址：重庆市涪陵区李渡街道致远路36号", text)
        self.assertIn("地址：重庆市涪陵区测试路1号", text)
        self.assertIn("工程地点：李渡街道某某村2组", text)

    def test_import_plan_docx(self):
        import docx
        from backend.plan_importer import build_project_payload, parse_plan_document

        d = docx.Document()
        for t in ["重庆市涪陵区李渡街道社区事务服务中心", "关于测试村路面整治方案的请示", "街道办事处：",
                  "测试村道路破损，拟整治。所需资金拟从2026年测试应急资金中列支。", "妥否，请批示。"]:
            d.add_paragraph(t)
        rows = [["序号", "工程项目", "单位", "工程量", "单价（元）", "金额（元）", "备注"],
                ["1", "破损路面挖除、清理及转运", "m³", "10.00", "95.00", "950.00", ""],
                ["2", "20cm厚C25水泥混凝土路面", "m³", "10.00", "500.00", "5000.00", ""],
                ["3", "安全文明施工费及施工组织费", "项", "1", "—", "178.50", "按上述实体工程费3%计"],
                ["4", "税金", "项", "1", "—", "183.86", "按实体工程费与安全文明施工费及施工组织费合计的3%计"],
                ["", "合计", "", "", "", "6312.36", ""]]
        tb = d.add_table(rows=len(rows), cols=7)
        for i, r in enumerate(rows):
            for j, v in enumerate(r):
                tb.rows[i].cells[j].text = v
        buf = io.BytesIO()
        d.save(buf)
        res = parse_plan_document(buf.getvalue(), "plan.docx", [], [])
        self.assertTrue(res["ok"])
        self.assertEqual(res["name"], "测试村路面整治")
        self.assertEqual(res["doc_type"], "请示")
        self.assertEqual(res["funding_source"], "2026年测试应急资金")
        self.assertEqual(len(res["items"]), 2)
        built = build_project_payload(res)
        proj = {"measures": [], "cost_items": built["payload"]["cost_items"], "fee_config": built["fee_config"]}
        out = sync_and_calculate(proj)
        self.assertEqual(out["totals"]["final_total"], "6312.36")


class TestV21Forms(unittest.TestCase):
    def test_field_and_acceptance_use_edited_forms(self):
        import tempfile
        from pathlib import Path

        import docx
        from backend.db import Database
        from backend.doc_generator import generate_acceptance_docx, generate_field_measurement_docx

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp), app_version="2.1.0")
            proj = db.create_project({"name": "测试表单整治", "scenario": "pavement_wall"})
            proj["contract_info"] = {
                "field_doc": {"content": "第一处收方", "calc_rows": [], "conclusion": "属实。",
                              "settle_rows": [{"name": "C25路面", "unit": "m³", "qty": "10", "price": "500"}]},
                "acceptance_doc": {"people": "验收组", "rows": [{"name": "C25路面", "unit": "m³", "price": "500", "design_qty": "12", "accept_qty": "11"}]},
            }
            f = docx.Document(str(generate_field_measurement_docx(proj, db.exports_dir)))
            ft = "\n".join(c.text for t in f.tables for r in t.rows for c in r.cells) + "\n".join(p.text for p in f.paragraphs)
            self.assertIn("第一处收方", ft)
            self.assertIn("5,000.00", ft)
            self.assertIn("伍仟元整", ft)
            a = docx.Document(str(generate_acceptance_docx(proj, db.exports_dir)))
            at = "\n".join(c.text for t in a.tables for r in t.rows for c in r.cells)
            self.assertIn("验收人员：验收组", at)
            self.assertIn("5,500.00", at)
