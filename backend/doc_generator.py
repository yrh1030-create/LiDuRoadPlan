"""Authentic python-docx Word & optional PDF generator for LiDu RoadPlan.

Produces:
1. 整治方案报告 / 请示 (.docx):
   - Page 1 (Portrait A4): Official header, title (方正小标宋), addressee, structured body (仿宋).
   - Page 2 (Portrait A4): Site photo grid with captions, closing phrase, attachment line, signature & date.
   - Page 3 (Landscape A4, single page): Complete budget list table with RMB uppercase, formula summary, no footer, no blank pages, non-wrapping money column.
2. 党工委议题审批表 (.docx):
   - Clones exact official 6x6 merged-cell template from 整治方案2026.rar.
   - Supports single-project AND multi-project merged agenda generation.
   - Strictly keeps all three approval opinion boxes blank/original template text.
3. 同源衍生表单 (.docx):
   - 施工合同协议书（草稿）
   - 现场收方记录单（双面打印版）
   - 工程验收清单
"""

from __future__ import annotations

import datetime
import io
import os
import re
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Any

import docx
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image, ImageOps

from .atlas_data import WALL_SECTION_MAP
from .calc_engine import fmt_money, r2, rmb_uppercase, to_decimal

# Simple ASCII slug helper for PRD §7.4 ASCII output filenames
PINYIN_HINT_MAP = {
    "龙塘": "longtang",
    "百荣": "bairong",
    "鱼塘": "yutang",
    "石石路": "shishilu",
    "渝丰": "yufeng",
    "石泉": "shiquan",
    "致韩": "zhihan",
    "韩龙": "hanlong",
    "垭口": "yakou",
    "桂花园": "guihuayuan",
    "山仑": "shanlun",
    "梨园": "liyuan",
    "路面": "road",
    "挡墙": "wall",
    "整治": "repair",
    "滑坡": "landslide",
    "水毁": "flood",
    "议题": "agenda",
    "合并": "merged",
    "合同": "contract",
    "收方": "measure",
    "验收": "acceptance",
}


def make_ascii_filename(title: str, suffix: str, ext: str = "docx") -> str:
    tokens = []
    for cn, en in PINYIN_HINT_MAP.items():
        if cn in title and en not in tokens:
            tokens.append(en)
    ascii_alnum = re.findall(r"[A-Za-z0-9]+", title)
    for t in ascii_alnum:
        tl = t.lower()
        if tl not in tokens:
            tokens.append(tl)
    if not tokens:
        tokens = ["lidu_roadplan"]
    # V2.1：文件名带时分秒，每次导出都是新文件——即使上一次导出的 Word 还开着也不会导出失败，
    # 也不会把修改后的预算写回旧文件。
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    base = "_".join(tokens[:4])
    return f"{base}_{suffix}_{stamp}.{ext}"


def save_docx(doc, out_path: Path) -> Path:
    """Save, never failing just because a file with the same name is open in Word/WPS."""
    out_path = Path(out_path)
    cand = out_path
    for i in range(1, 50):
        try:
            if cand.exists():
                raise PermissionError
            doc.save(str(cand))
            return cand
        except PermissionError:
            cand = out_path.with_name(f"{out_path.stem}_{i}{out_path.suffix}")
    doc.save(str(cand))
    return cand


def _set_run_font(run, cn_font: str = "仿宋", latin_font: str = "Times New Roman", size_pt: float = 15.0, bold: bool = False, color: tuple[int, int, int] = (0, 0, 0)):
    run.font.name = latin_font
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.font.color.rgb = RGBColor(*color)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:eastAsia"), cn_font)
    rfonts.set(qn("w:ascii"), latin_font)
    rfonts.set(qn("w:hAnsi"), latin_font)


def _set_cell_borders(cell, color: str = "333333", sz: str = "4"):
    tcPr = cell._tc.get_or_add_tcPr()
    tcBorders = tcPr.find(qn("w:tcBorders"))
    if tcBorders is None:
        tcBorders = OxmlElement("w:tcBorders")
        tcPr.append(tcBorders)
    for edge in ("top", "left", "bottom", "right"):
        el = tcBorders.find(qn(f"w:{edge}"))
        if el is None:
            el = OxmlElement(f"w:{edge}")
            tcBorders.append(el)
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), sz)
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), color)


def _set_cell_shading(cell, fill_hex: str):
    # V2.1：领导审阅版表格一律白底（不再使用浅蓝/浅灰底色）
    fill_hex = "FFFFFF"
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)
    tcPr.append(shd)


def _set_cell_margins(cell, top: int = 55, bottom: int = 55, left: int = 90, right: int = 90):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tcMar.append(node)
    tcPr.append(tcMar)


def _set_table_no_borders(table):
    tblPr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "none")
        borders.append(el)
    tblPr.append(borders)


def _set_row_cant_split(row):
    trPr = row._tr.get_or_add_trPr()
    trPr.append(OxmlElement("w:cantSplit"))


def _set_row_header(row):
    trPr = row._tr.get_or_add_trPr()
    trPr.append(OxmlElement("w:tblHeader"))


def _prepare_image_stream(photo_path: Path, rotation: int = 0, max_px: int = 1600) -> io.BytesIO:
    with Image.open(photo_path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        if rotation:
            img = img.rotate(-int(rotation), expand=True)
        img.thumbnail((max_px, max_px))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88)
        buf.seek(0)
        return buf


def build_report_paragraphs(project: dict[str, Any]) -> list[str]:
    """Generate deterministic structured official report narrative paragraphs bound strictly to enabled CostItems."""
    name = project.get("name", "农村公路整治项目")
    location = project.get("location") or project.get("road_name") or name
    problem = (project.get("problem_desc") or "").strip()
    if not problem:
        problem = f"经现场踏勘，{location}路段存在明显路面破损或路基安全隐患，影响沿线群众及车辆正常通行，亟需开展整治。"

    enabled_items = [c for c in (project.get("cost_items") or []) if c.get("enabled", True)]
    enabled_keys = {c.get("source_key") or "" for c in enabled_items}
    measures = [m for m in (project.get("measures") or []) if m.get("enabled", True)]
    totals = project.get("totals") or {}
    c_org = project.get("construction_org") or {}

    p1 = f"为及时消除{location}农村公路安全隐患，保障沿线群众安全通行，社区事务服务中心开展了现场踏勘。{problem}"

    # Build measure narrative ONLY from enabled measures & enabled cost items
    measure_sentences: list[str] = []
    for m in measures:
        m_id = m.get("id", "")
        mt = m.get("measure_type")
        cfg = m.get("config") or {}
        if mt == "concrete_pavement":
            segs = [s for s in (cfg.get("segments") or []) if to_decimal(s.get("length_m")) > 0 and to_decimal(s.get("width_m")) > 0]
            if not segs:
                continue
            has_demo = f"{m_id}:concrete_demo" in enabled_keys
            has_pour = f"{m_id}:concrete_pour" in enabled_keys
            if not has_demo and not has_pour:
                continue
            tot_l = sum(to_decimal(s.get("length_m")) for s in segs)
            tot_a = sum(r2(to_decimal(s.get("length_m")) * to_decimal(s.get("width_m"))) for s in segs)
            first_w = to_decimal(segs[0].get("width_m"))
            first_t = to_decimal(segs[0].get("t_new_m", "0.20"))
            thick_cm = int((first_t * 100).to_integral_value())
            mat = cfg.get("material", "C25普通")
            mat_txt = "C25早强水泥混凝土" if mat == "C25早强" else ("C25水泥混凝土" if mat == "C25普通" else mat)
            if len(segs) > 1:
                seg_desc = "、".join(f"{s.get('name') or '分段'}长{s.get('length_m')}米" for s in segs)
                head = f"路面整治共{len(segs)}段（{seg_desc}），合计长{r2(tot_l)}米、宽{first_w}米，整治面积{r2(tot_a)}平方米"
            else:
                head = f"路面整治长{segs[0].get('length_m')}米、宽{first_w}米，面积{r2(tot_a)}平方米"
            acts = []
            if has_demo:
                ci_demo = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:concrete_demo"), None)
                if ci_demo:
                    acts.append(f"破除清理旧路面{ci_demo['effective_qty']}立方米")
            if has_pour:
                ci_pour = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:concrete_pour"), None)
                if ci_pour:
                    ci_base = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:concrete_base"), None)
                    ci_cush = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:concrete_cushion"), None)
                    if ci_cush:
                        acts.append(f"铺设级配碎石垫层{ci_cush['effective_qty']}平方米")
                    if ci_base:
                        acts.append(f"恢复{ci_base['name'].split('（')[0]}{ci_base['effective_qty']}立方米")
                    prep = "" if ci_base else "整平压实基层后"
                    acts.append(f"{prep}浇筑{thick_cm}厘米厚{mat_txt}路面{ci_pour['effective_qty']}立方米，做好与既有路面顺接")
            measure_sentences.append(f"{head}，{'，'.join(acts)}。")

        elif mt == "asphalt_pavement":
            segs = [s for s in (cfg.get("segments") or []) if to_decimal(s.get("length_m")) > 0 and to_decimal(s.get("width_m")) > 0]
            if not segs:
                continue
            ci_surf = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:asphalt_surface"), None)
            ci_base = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:asphalt_base"), None)
            ci_exc = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:asphalt_exc"), None)
            if not any((ci_surf, ci_base, ci_exc)):
                continue
            parts = []
            for s in segs:
                base_txt = f"恢复{int(to_decimal(s.get('t_base_m','0.30'))*100)}cm水稳基层并" if s.get("include_base") else "保留稳定基层、"
                parts.append(f"{s.get('name') or '病害处'}（长{s.get('length_m')}米×宽{s.get('width_m')}米，{base_txt}铺筑沥青面层）")
            detail = f"本次对{'、'.join(parts)}进行处治"
            if ci_exc:
                detail += f"，开挖清运病害结构层{ci_exc['effective_qty']}立方米"
            if ci_base:
                detail += f"，恢复水泥稳定碎石基层{ci_base['effective_qty']}立方米"
            if ci_surf:
                detail += f"，铺筑沥青混凝土面层{ci_surf['effective_qty']}平方米"
            measure_sentences.append(detail + "。")

        elif mt == "retaining_wall":
            ci_wall = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:wall_body"), None)
            if not ci_wall:
                continue
            sec_code = cfg.get("section_code", "TYS3-6-6M")
            sec = WALL_SECTION_MAP.get(sec_code, WALL_SECTION_MAP["TYS3-6-6M"])
            L_w = cfg.get("length_m", "0")
            pos = cfg.get("position", "临空外侧路肩墙")
            mat = cfg.get("material", "C25片石混凝土")
            if sec_code == "CUSTOM":
                sec_txt = f"自定义断面（{cfg.get('custom_vol_per_m', '0')}立方米/延米）"
                h_txt = f"{cfg.get('custom_height_m', '')}米"
            else:
                h_txt = f"{int(sec['height_m']) if float(sec['height_m']).is_integer() else sec['height_m']}米"
                sec_txt = f"参照《重庆市小交通量农村公路设计通用图》{sec['atlas']}（{h_txt}高，每延米{sec['volume_per_m']}立方米）"
            s = f"在{pos}新建{mat}{sec['wall_type']}，长{L_w}米、高{h_txt}，{sec_txt}，墙身工程量{ci_wall['effective_qty']}立方米"
            ci_trench = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:wall_trench"), None)
            if ci_trench:
                s += f"，基槽开挖清运{ci_trench['effective_qty']}立方米"
            ci_rip = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:wall_riprap"), None)
            if ci_rip:
                s += f"，基础片石换填{ci_rip['effective_qty']}立方米"
            ci_bf = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:wall_backfill"), None)
            if ci_bf:
                s += f"，墙背透水性材料回填夯实{ci_bf['effective_qty']}立方米"
            ci_dr = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:wall_drain"), None)
            if ci_dr:
                s += "，同步完善泄水孔、反滤层及沉降缝"
            measure_sentences.append(s + "。")

        elif mt == "guardrail":
            ci_new = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:guardrail_new"), None)
            ci_res = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:guardrail_restore"), None)
            parts = []
            if ci_new:
                if ci_new.get("unit") == "m³":
                    parts.append(f"临空侧新建{ci_new['name']}{ci_new['effective_qty']}立方米")
                elif ci_new.get("price_code") in (None, "", "P10"):
                    parts.append(f"临空侧新建加强型防撞护栏{ci_new['effective_qty']}米（按{ci_new['unit_price']}元/米计列）")
                else:
                    parts.append(f"临空侧新建{ci_new['name']}{ci_new['effective_qty']}米")
            if ci_res:
                parts.append(f"拆除恢复既有护栏{ci_res['effective_qty']}米")
            ci_post = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:guardrail_posts"), None)
            if ci_post:
                parts.append(f"设置示警桩{ci_post['effective_qty']}根")
            if parts:
                measure_sentences.append("为保障行车安全，" + "，".join(parts) + "。")

        elif mt == "culvert_well":
            unit_cn = {"m": "米", "m³": "立方米", "处": "处", "㎡": "平方米"}
            parts = []
            for key, verb in (("culvert_exc", "开挖回填"), ("culvert_bedding", "浇筑"), ("culvert_pipe", "安装"),
                              ("culvert_headwall", "砌筑"), ("sediment_well", "新建")):
                ci = next((c for c in enabled_items if c.get("source_key") == f"{m_id}:{key}"), None)
                if ci:
                    nm = "管涵沟槽" if key == "culvert_exc" else ci["name"]
                    parts.append(f"{verb}{nm}{ci['effective_qty']}{unit_cn.get(ci['unit'], ci['unit'])}")
            if parts:
                measure_sentences.append("排水涵洞整治拟" + "，".join(parts) + "。")

        elif mt == "side_ditch":
            unit_cn = {"m": "米", "m³": "立方米"}
            d_items = [c for c in enabled_items if (c.get("source_key") or "").startswith(f"{m_id}:ditch_")]
            if d_items:
                desc = "，".join(f"{c['name']}{c['effective_qty']}{unit_cn.get(c['unit'], c['unit'])}" for c in d_items)
                measure_sentences.append(f"为完善路基排水，拟实施{cfg.get('ditch_name') or '边沟'}长{cfg.get('length_m', '0')}米：{desc}。")

        elif mt == "std_items":
            unit_cn = {"m": "米", "m³": "立方米", "㎡": "平方米"}
            s_items = [c for c in enabled_items if (c.get("source_key") or "").startswith(f"{m_id}:std:")]
            if s_items:
                desc = "、".join(f"{c['name']}{c['effective_qty']}{unit_cn.get(c['unit'], c['unit'])}" for c in s_items)
                measure_sentences.append(f"同步实施{desc}。")

        elif mt == "emergency_slope":
            em_items = [c for c in enabled_items if (c.get("source_key") or "").startswith(f"{m_id}:em_")]
            if em_items:
                desc = "、".join(f"{c['name']}{c['effective_qty']}{c['unit']}" for c in em_items)
                measure_sentences.append(f"应急抢险主要内容包括：{desc}。")

    # Custom user-added cost items
    custom_enabled = [c for c in enabled_items if not c.get("source_key")]
    if custom_enabled:
        desc = "、".join(f"{c['name']}（{c['effective_qty']}{c['unit']}）" for c in custom_enabled)
        measure_sentences.append(f"另结合现场实际计列{desc}。")

    p2 = "根据现场地形及病害情况，拟实施如下整治措施：" + "".join(measure_sentences) if measure_sentences else "拟按工程量清单组织实施道路安全整治。"

    # Construction org paragraph
    t_mode = c_org.get("traffic_mode", "全封闭施工")
    w_days = (c_org.get("work_days") or "").strip()
    cur_days = (c_org.get("curing_days") or "").strip()
    detour = (c_org.get("detour") or "").strip()
    open_cond = (c_org.get("open_condition") or "").strip()
    org_parts = [f"施工组织实行{t_mode}"]
    if detour:
        org_parts.append(detour)
    if w_days and cur_days:
        try:
            tot_d = int(float(w_days)) + int(float(cur_days))
            org_parts.append(f"预计施工{w_days}日，混凝土养护{cur_days}日，合计{tot_d}日")
        except ValueError:
            org_parts.append(f"预计施工{w_days}日，养护{cur_days}日")
    elif w_days:
        org_parts.append(f"预计工期{w_days}日")
    if open_cond:
        org_parts.append(open_cond.rstrip("。"))
    p3 = "，".join(org_parts) + "。"

    # Budget & funding paragraph
    total_fmt = totals.get("final_total_formatted", "0.00")
    total_cn = totals.get("rmb_uppercase", "零元整")
    funding = project.get("funding_source", "农村公路养护资金")
    dept_short = project.get("dept_name", "李渡街道社区事务服务中心").replace("重庆市涪陵区人民政府", "").replace("重庆市涪陵区", "")
    lump_note = "（双方协商包干控制价）" if totals.get("lump_override_enabled") else ""
    p4 = (
        f"按现有尺寸及综合单价测算，本工程概算{total_fmt}元（大写：人民币{total_cn}）{lump_note}（详见附件），"
        f"最终结算以现场实际收方为准。所需资金拟从{funding}中列支，由{dept_short}组织实施。"
    )
    return [p1, p2, p3, p4]


def build_agenda_sections(projects: list[dict[str, Any]]) -> dict[str, str]:
    """Generate Party Committee Agenda text for single or multiple merged projects."""
    if len(projects) == 1:
        p = projects[0]
        totals = p.get("totals") or {}
        title = f"关于确定李渡街道{p['name']}方案的事宜"
        bg = (
            f"为及时消除{p.get('location') or p['name']}道路安全隐患，保障群众安全通行，"
            f"社区事务服务中心开展了现场踏勘。{(p.get('problem_desc') or '').strip()} "
            f"结合现场实测尺寸及《重庆市小交通量农村公路设计通用图》（涪陵交通发〔2025〕214号），"
            f"形成《{p['name']}方案》。"
        )
        enabled_items = [c for c in (p.get("cost_items") or []) if c.get("enabled", True)]
        item_brief = "，".join(f"{c['name']}{c['effective_qty']}{c['unit']}" for c in enabled_items[:6])
        basics = (
            f"项目位于{p.get('location') or p['name']}，主要建设内容包括：{item_brief or '详见预算清单'}。"
            f"工程概算{totals.get('final_total_formatted', '0.00')}元（大写：人民币{totals.get('rmb_uppercase', '零元整')}），"
            f"资金来源为{p.get('funding_source', '农村公路养护资金')}，最终按工程量清单及现场实际收方据实结算。"
        )
        suggestion = (
            f"建议：同意实施《{p['name']}方案》，资金从{p.get('funding_source', '农村公路养护资金')}中列支，"
            f"由社区事务服务中心组织实施，施工单位采用比选方式确定，按工程量清单据实收方结算。"
        )
        return {"title": title, "background": bg, "basics": basics, "suggestion": suggestion}

    # Multi-project merged Party Committee Agenda (like 百荣路路面 + 鱼塘处路面及挡墙合并上会)
    cn_nums = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]
    names_joined = "、".join(f"《{p['name']}方案》" for p in projects)
    title = f"关于确定李渡街道{projects[0]['name']}等{len(projects)}项整治方案的事宜"
    bg = (
        f"为及时消除辖区农村公路路面破损及路基坍塌等安全隐患，保障群众安全通行，"
        f"社区事务服务中心对相关路段开展了现场踏勘，分别形成{names_joined}。"
    )
    basics_parts = []
    grand = Decimal("0.00")
    fundings = []
    for idx, p in enumerate(projects):
        t = p.get("totals") or {}
        amt = to_decimal(t.get("final_total", "0"))
        grand += amt
        fs = p.get("funding_source", "农村公路养护资金")
        if fs not in fundings:
            fundings.append(fs)
        enabled_items = [c for c in (p.get("cost_items") or []) if c.get("enabled", True)]
        brief = "，".join(f"{c['name']}{c['effective_qty']}{c['unit']}" for c in enabled_items[:4])
        num_cn = cn_nums[idx] if idx < len(cn_nums) else str(idx + 1)
        basics_parts.append(
            f"{num_cn}是{p['name']}：{brief}，概算{t.get('final_total_formatted', '0.00')}元，资金来源为{fs}。"
        )
    grand = r2(grand)
    basics = (
        "".join(basics_parts)
        + f"以上{len(projects)}项概算合计{fmt_money(grand)}元（大写：人民币{rmb_uppercase(grand)}），最终按实际收方据实结算。"
    )
    suggestion = (
        f"建议：按照{names_joined}，分别使用{'和'.join(fundings)}，"
        "由社区事务服务中心组织实施，施工单位采用比选方式确定，按工程量清单据实收方结算。"
    )
    return {"title": title, "background": bg, "basics": basics, "suggestion": suggestion}


def generate_report_docx(project: dict[str, Any], output_dir: Path, custom_paragraphs: list[str] | None = None) -> Path:
    """Generate the 3-page standard official Report/Qingshi + Landscape 1-page Budget List."""
    output_dir.mkdir(parents=True, exist_ok=True)
    doc = docx.Document()

    # Section 0: Portrait A4 (Page 1: official body; Page 2: photos + closing + signature)
    sec0 = doc.sections[0]
    sec0.orientation = WD_ORIENT.PORTRAIT
    sec0.page_width = Cm(21.0)
    sec0.page_height = Cm(29.7)
    sec0.top_margin = Cm(2.0)
    sec0.bottom_margin = Cm(1.8)
    sec0.left_margin = Cm(2.5)
    sec0.right_margin = Cm(2.4)
    sec0.header_distance = Cm(0.8)
    sec0.footer_distance = Cm(0.8)

    # Ensure no footer text
    sec0.footer.is_linked_to_previous = False

    dept_name = project.get("dept_name") or "重庆市涪陵区李渡街道社区事务服务中心"
    doc_type = project.get("doc_type") or "报告"
    proj_name = project.get("name") or "农村公路整治"
    title_text = f"关于{proj_name}方案的{doc_type}" if not proj_name.endswith("方案") else f"关于{proj_name}的{doc_type}"
    recipient = project.get("recipient") or "李渡街道办事处"
    if not recipient.endswith("："):
        recipient += "："

    # Header unit name
    p_hdr = doc.add_paragraph()
    p_hdr.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_hdr.paragraph_format.space_before = Pt(0)
    p_hdr.paragraph_format.space_after = Pt(6)
    r_hdr = p_hdr.add_run(dept_name)
    _set_run_font(r_hdr, "方正小标宋_GBK", "Times New Roman", 18.0, bold=True)

    # Title
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_before = Pt(2)
    p_title.paragraph_format.space_after = Pt(14)
    r_title = p_title.add_run(title_text)
    _set_run_font(r_title, "方正小标宋_GBK", "Times New Roman", 17.0, bold=True)

    # Addressee
    p_rec = doc.add_paragraph()
    p_rec.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p_rec.paragraph_format.space_after = Pt(8)
    r_rec = p_rec.add_run(recipient)
    _set_run_font(r_rec, "仿宋", "Times New Roman", 15.0)

    # Body paragraphs (Page 1)
    paragraphs = custom_paragraphs if custom_paragraphs else build_report_paragraphs(project)
    for text in paragraphs:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.first_line_indent = Pt(30)
        p.paragraph_format.line_spacing = Pt(26)
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(6)
        r = p.add_run(text)
        _set_run_font(r, "仿宋", "Times New Roman", 15.0)

    # Explicit page break -> Page 2 (Site Photos + Closing + Signature)
    doc.add_page_break()

    selected_photos = [
        ph for ph in (project.get("photos") or [])
        if ph.get("include_in_report", True) and ph.get("stored_path") and Path(ph["stored_path"]).exists()
    ]

    p_ph_title = doc.add_paragraph()
    p_ph_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_ph_title.paragraph_format.space_before = Pt(0)
    p_ph_title.paragraph_format.space_after = Pt(10)
    r_pht = p_ph_title.add_run(f"{proj_name}现场照片")
    _set_run_font(r_pht, "黑体", "Times New Roman", 15.0, bold=True)

    if selected_photos:
        # Layout photos cleanly on Page 2 without overflowing onto an extra page
        n_ph = len(selected_photos)
        if n_ph == 1:
            img_w = Cm(13.5)
            p_img = doc.add_paragraph()
            p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_img.paragraph_format.space_after = Pt(4)
            p_img.add_run().add_picture(
                _prepare_image_stream(Path(selected_photos[0]["stored_path"]), selected_photos[0].get("rotation", 0)),
                width=img_w,
            )
            p_cap = doc.add_paragraph()
            p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_cap.paragraph_format.space_after = Pt(14)
            rc = p_cap.add_run(f"图1  {selected_photos[0].get('caption') or '现场病害照片'}")
            _set_run_font(rc, "仿宋", "Times New Roman", 11.0)
        else:
            # 2-column compact photo grid (max 4 photos on Page 2 to guarantee strict 2-page portrait body+photos)
            show_photos = selected_photos[:4]
            rows_needed = (len(show_photos) + 1) // 2
            img_h = Cm(7.2) if rows_needed == 1 else Cm(5.6)
            img_w = Cm(7.4)
            tbl_ph = doc.add_table(rows=rows_needed * 2, cols=2)
            tbl_ph.alignment = WD_TABLE_ALIGNMENT.CENTER
            _set_table_no_borders(tbl_ph)
            for idx, ph in enumerate(show_photos):
                r_img_idx = (idx // 2) * 2
                c_idx = idx % 2
                cell_img = tbl_ph.cell(r_img_idx, c_idx)
                cell_cap = tbl_ph.cell(r_img_idx + 1, c_idx)
                cell_img.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                pi = cell_img.paragraphs[0]
                pi.alignment = WD_ALIGN_PARAGRAPH.CENTER
                pi.paragraph_format.space_before = Pt(2)
                pi.paragraph_format.space_after = Pt(2)
                stream = _prepare_image_stream(Path(ph["stored_path"]), ph.get("rotation", 0))
                with Image.open(stream) as im_check:
                    w_px, h_px = im_check.size
                stream.seek(0)
                if w_px / max(h_px, 1) >= (7.4 / (7.2 if rows_needed == 1 else 5.6)):
                    pi.add_run().add_picture(stream, width=img_w)
                else:
                    pi.add_run().add_picture(stream, height=img_h)
                pc = cell_cap.paragraphs[0]
                pc.alignment = WD_ALIGN_PARAGRAPH.CENTER
                pc.paragraph_format.space_before = Pt(2)
                pc.paragraph_format.space_after = Pt(8)
                rc = pc.add_run(f"图{idx + 1}  {ph.get('caption') or '现场照片'}")
                _set_run_font(rc, "仿宋", "Times New Roman", 10.5)
    else:
        p_empty = doc.add_paragraph()
        p_empty.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_empty.paragraph_format.space_before = Pt(24)
        p_empty.paragraph_format.space_after = Pt(24)
        re_run = p_empty.add_run("（本项目暂未选择插入现场照片，可在左侧导入并勾选照片后重新导出）")
        _set_run_font(re_run, "仿宋", "Times New Roman", 12.0, color=(120, 120, 120))

    # Closing phrase, Attachment line, Signature & Date on bottom of Page 2
    closing_phrase = "妥否，请批示。" if doc_type == "请示" else "请领导审批。"
    p_close = doc.add_paragraph()
    p_close.paragraph_format.first_line_indent = Pt(30)
    p_close.paragraph_format.space_before = Pt(14)
    p_close.paragraph_format.space_after = Pt(10)
    _set_run_font(p_close.add_run(closing_phrase), "仿宋", "Times New Roman", 15.0)

    p_att = doc.add_paragraph()
    p_att.paragraph_format.first_line_indent = Pt(30)
    p_att.paragraph_format.space_after = Pt(22)
    _set_run_font(p_att.add_run(f"附件：{proj_name}工程预算清单"), "仿宋", "Times New Roman", 15.0)

    p_sig = doc.add_paragraph()
    p_sig.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_sig.paragraph_format.space_after = Pt(4)
    _set_run_font(p_sig.add_run(dept_name), "仿宋", "Times New Roman", 15.0)

    p_dt = doc.add_paragraph()
    p_dt.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_dt.paragraph_format.space_after = Pt(0)
    _set_run_font(p_dt.add_run(project.get("doc_date") or datetime.datetime.now().strftime("%Y年%m月%d日")), "仿宋", "Times New Roman", 15.0)

    # Section 1: Page 3 — Landscape A4 Single-Page Budget List Attachment
    sec1 = doc.add_section(WD_SECTION.NEW_PAGE)
    sec1.orientation = WD_ORIENT.LANDSCAPE
    sec1.page_width = Cm(29.7)
    sec1.page_height = Cm(21.0)
    sec1.top_margin = Cm(1.1)
    sec1.bottom_margin = Cm(1.0)
    sec1.left_margin = Cm(1.4)
    sec1.right_margin = Cm(1.4)
    sec1.footer.is_linked_to_previous = False

    totals = project.get("totals") or {}
    enabled_items = [c for c in (project.get("cost_items") or []) if c.get("enabled", True)]

    p_bt = doc.add_paragraph()
    p_bt.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_bt.paragraph_format.space_before = Pt(0)
    p_bt.paragraph_format.space_after = Pt(6)
    _set_run_font(p_bt.add_run(f"附件：{proj_name}工程预算清单"), "方正小标宋_GBK", "Times New Roman", 15.0, bold=True)

    # Compact summary lines above table
    p_sum1 = doc.add_paragraph()
    p_sum1.paragraph_format.space_before = Pt(0)
    p_sum1.paragraph_format.space_after = Pt(3)
    _set_run_font(
        p_sum1.add_run(f"概算合计：{totals.get('final_total_formatted', '0.00')}元（人民币{totals.get('rmb_uppercase', '零元整')}）"),
        "黑体", "Times New Roman", 10.5, bold=True,
    )

    ms = project.get("measure_summary") or {}
    f_notes = ms.get("formula_notes") or []
    if f_notes:
        p_sum2 = doc.add_paragraph()
        p_sum2.paragraph_format.space_before = Pt(0)
        p_sum2.paragraph_format.space_after = Pt(4)
        _set_run_font(
            p_sum2.add_run("工程量算式：" + "；".join(f_notes) + "。"),
            "仿宋", "Times New Roman", 10.5,
        )

    # Build budget rows
    rows_data: list[tuple[str, str, str, str, str, str, str]] = []
    seq = 1
    for c in enabled_items:
        qty_str = c["effective_qty"] if not c.get("is_lump_sum") else "1"
        price_str = fmt_money(to_decimal(c["unit_price"])) if not c.get("is_lump_sum") else "—"
        amt_str = fmt_money(to_decimal(c["amount"]))
        rem = c.get("remark") or ""
        if c.get("is_manual_qty"):
            rem = (rem + "（手动工程量）").strip("；")
        rows_data.append((str(seq), c["name"], c["unit"], qty_str, price_str, amt_str, rem))
        seq += 1

    if totals.get("org_fee_enabled"):
        rows_data.append((
            str(seq),
            totals.get("org_fee_name") or "安全文明施工费及施工组织费",
            "项",
            "1",
            "—",
            fmt_money(to_decimal(totals.get("org_fee_amount", "0"))),
            f"按实体工程费的{totals.get('org_fee_rate', '3')}%计",
        ))
        seq += 1

    if totals.get("tax_enabled"):
        base_desc = "含组织费金额" if totals.get("tax_base_mode") == "direct_plus_org" else "实体工程费"
        rows_data.append((
            str(seq),
            f"税金（{totals.get('tax_rate', '3')}%）",
            "项",
            "1",
            "—",
            fmt_money(to_decimal(totals.get("tax_amount", "0"))),
            f"按{base_desc}的{totals.get('tax_rate', '3')}%计",
        ))
        seq += 1

    # Total row
    total_note = "协商包干控制价" if totals.get("lump_override_enabled") else "含税工程概算"
    rows_data.append(("", "合计", "", "", "", totals.get("final_total_formatted", "0.00"), total_note))

    # Adjust font size slightly if many rows to strictly guarantee 1 single landscape page
    tbl_font_pt = 12.0 if len(rows_data) <= 10 else (11.0 if len(rows_data) <= 14 else (10.5 if len(rows_data) <= 18 else 9.5))
    tbl = doc.add_table(rows=len(rows_data) + 1, cols=7)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False

    # Total usable width = 29.7 - 2.8 = 26.9 cm; ample money width (3.4 cm) ensures zero wrapping!
    col_widths = [Cm(1.4), Cm(7.6), Cm(1.8), Cm(2.4), Cm(2.8), Cm(3.4), Cm(7.5)]
    headers = ["序号", "工程项目", "单位", "工程量", "单价（元）", "金额（元）", "备注"]

    # Header row
    _set_row_header(tbl.rows[0])
    _set_row_cant_split(tbl.rows[0])
    for ci, h_text in enumerate(headers):
        cell = tbl.rows[0].cells[ci]
        cell.width = col_widths[ci]
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        _set_cell_borders(cell)
        _set_cell_shading(cell, "E8EEF5")
        _set_cell_margins(cell, top=60, bottom=60, left=70, right=70)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        _set_run_font(p.add_run(h_text), "黑体", "Times New Roman", tbl_font_pt, bold=True)

    # Data rows
    for ri, row_vals in enumerate(rows_data, 1):
        row = tbl.rows[ri]
        _set_row_cant_split(row)
        is_total = (ri == len(rows_data))
        for ci, val in enumerate(row_vals):
            cell = row.cells[ci]
            cell.width = col_widths[ci]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            _set_cell_borders(cell)
            if is_total:
                _set_cell_shading(cell, "F5F7FA")
            _set_cell_margins(cell, top=48, bottom=48, left=70, right=70)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            if ci in (0, 2):
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            elif ci in (3, 4, 5):
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            else:
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            _set_run_font(
                p.add_run(val),
                "黑体" if is_total else "仿宋",
                "Times New Roman",
                tbl_font_pt,
                bold=is_total,
            )

    # Footer note below budget table (inside page 3 body, NOT page footer)
    p_note = doc.add_paragraph()
    p_note.paragraph_format.space_before = Pt(6)
    p_note.paragraph_format.space_after = Pt(0)
    note_txt = "说明：本预算清单为方案阶段控制性概算，工程量最终以现场实际收方、隐蔽工程签证资料及审定结果为准；技术构造参照《重庆市小交通量农村公路设计通用图》（涪陵交通发〔2025〕214号）。"
    _set_run_font(p_note.add_run(note_txt), "仿宋", "Times New Roman", 10.5, color=(0, 0, 0))

    out_path = save_docx(doc, output_dir / make_ascii_filename(proj_name, "report", "docx"))
    return out_path


def generate_party_agenda_docx(
    projects: list[dict[str, Any]],
    template_path: Path,
    output_dir: Path,
    agenda_overrides: dict[str, str] | None = None,
) -> Path:
    """Generate Party Committee Agenda Approval Form by cloning the exact official 6x6 Word template.

    Strictly preserves approval opinion cells blank/unapproved per PRD §8.1.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    doc = docx.Document(str(template_path))
    base = build_agenda_sections(projects)
    ov = agenda_overrides or {}

    title = (ov.get("title") or base["title"]).strip()
    dept = (ov.get("dept") or projects[0].get("dept_name") or "李渡街道社区事务服务中心").replace("重庆市涪陵区人民政府", "").replace("重庆市涪陵区", "")
    proposer = (ov.get("proposer") or projects[0].get("proposer") or "").strip()
    submit_date = (ov.get("submit_date") or datetime.datetime.now().strftime("%Y.%m.%d")).strip()
    background = (ov.get("background") or base["background"]).strip()
    basics = (ov.get("basics") or base["basics"]).strip()
    suggestion = (ov.get("suggestion") or base["suggestion"]).strip()

    tbl = doc.tables[0]

    def set_cell_text(cell, lines: list[tuple[str, bool]], size_pt: float = 13.0, align=WD_ALIGN_PARAGRAPH.LEFT):
        # Clear existing paragraphs cleanly while keeping table cell formatting
        for p in cell.paragraphs[1:]:
            p._element.getparent().remove(p._element)
        p0 = cell.paragraphs[0]
        p0.text = ""
        for idx, (txt, is_bold) in enumerate(lines):
            p = p0 if idx == 0 else cell.add_paragraph()
            p.alignment = align
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = Pt(20)
            if idx > 0 and not is_bold:
                p.paragraph_format.first_line_indent = Pt(24)
            run = p.add_run(txt)
            _set_run_font(run, "仿宋_GB2312", "Times New Roman", size_pt, bold=is_bold)

    # Row 0: 议题题目 (cell 1 spans cols 1..5)
    set_cell_text(tbl.rows[0].cells[1], [(title, False)], size_pt=13.5, align=WD_ALIGN_PARAGRAPH.CENTER)
    # Row 1: 提请单位 (col 1), 提请人员 (col 3), 提请时间 (col 5)
    set_cell_text(tbl.rows[1].cells[1], [(dept, False)], size_pt=12.5, align=WD_ALIGN_PARAGRAPH.CENTER)
    set_cell_text(tbl.rows[1].cells[3], [(proposer, False)], size_pt=12.5, align=WD_ALIGN_PARAGRAPH.CENTER)
    set_cell_text(tbl.rows[1].cells[5], [(submit_date, False)], size_pt=12.5, align=WD_ALIGN_PARAGRAPH.CENTER)

    # Row 2: 议题主要内容 (cell 1 spans cols 1..5)
    sug_text = suggestion if suggestion.startswith("建议") else f"建议：{suggestion}"
    content_lines = [
        ("一、背景及过程", True),
        (background, False),
        ("二、基本情况", True),
        (basics, False),
        (sug_text, False),
    ]
    set_cell_text(tbl.rows[2].cells[1], content_lines, size_pt=12.5, align=WD_ALIGN_PARAGRAPH.JUSTIFY)

    # Rows 3, 4, 5: 部门负责人意见 / 分管领导意见 / 主要领导意见 -> STRICTLY KEEP BLANK ORIGINAL TEMPLATE!
    # Do NOT touch rows 3..5 so official approval lines remain completely blank for signatures.

    slug_src = projects[0]["name"] if len(projects) == 1 else f"{projects[0]['name']}_合并"
    out_path = save_docx(doc, output_dir / make_ascii_filename(slug_src, "party_agenda", "docx"))
    return out_path


# ---------------------------------------------------------------- 施工合同（V2.1：按街道历年合同格式，含双方地址）
DEFAULT_OWNER = {
    "owner_name": "重庆市涪陵区人民政府李渡街道办事处",
    "owner_address": "重庆市涪陵区李渡街道致远路36号",
    "owner_phone": "023-72101660",
}


def build_contract_content(project: dict[str, Any]) -> str:
    """建设内容：按启用的清单项目自动生成（主要工程量），可在界面中改写。"""
    items = [c for c in (project.get("cost_items") or []) if c.get("enabled", True)]
    parts = []
    for c in items:
        qty = c.get("effective_qty") or c.get("manual_qty") or ""
        try:
            qd = to_decimal(qty)
            qty_txt = f"{qd.normalize():f}" if qd == qd.to_integral() else f"{r2(qd)}"
        except Exception:
            qty_txt = str(qty)
        unit = c.get("unit") or ""
        parts.append(f"{c['name']}{'' if unit in ('项',) and qty_txt in ('1',) else qty_txt + unit}")
    return "、".join(parts) or "详见工程预算清单"


def _contract_place(project: dict[str, Any]) -> str:
    loc = (project.get("location") or "").strip()
    if not loc:
        return "李渡街道"
    return loc if loc.startswith(("李渡", "重庆", "涪陵")) else f"李渡街道{loc}"


def generate_contract_docx(project: dict[str, Any], output_dir: Path) -> Path:
    """施工合同协议书：格式参照李渡街道已签订的农村公路整治施工合同（含发包人/承包人地址、电话、账户）。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    doc = docx.Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(2.5)
    sec.bottom_margin = Cm(2.2)
    sec.left_margin = Cm(2.6)
    sec.right_margin = Cm(2.4)

    ci = project.get("contract_info") or {}
    owner = dict(DEFAULT_OWNER)
    owner.update({k: v for k, v in (project.get("_owner") or {}).items() if v})
    totals = project.get("totals") or {}
    c_org = project.get("construction_org") or {}

    name = project.get("name") or "农村公路整治"
    proj_name = name if name.startswith(("涪陵区", "李渡街道", "重庆市")) else f"涪陵区李渡街道{name}"
    if not proj_name.endswith("工程"):
        proj_name += "工程"
    blank = "__________________"
    contractor = ci.get("contractor_name") or blank
    work_days = ci.get("contract_days") or c_org.get("work_days") or "10"
    pay_days = ci.get("pay_days") or "5"
    content = (ci.get("content") or "").strip() or build_contract_content(project)
    total_fmt = totals.get("final_total_formatted", "0.00").replace(",", "")
    upper = totals.get("rmb_uppercase", "零元整")
    price_mode = ci.get("price_mode") or "暂定价"

    def para(text, size=14.0, font="仿宋", bold=False, indent=True, align=None, before=0, after=2, line=26):
        p = doc.add_paragraph()
        pf = p.paragraph_format
        pf.space_before = Pt(before)
        pf.space_after = Pt(after)
        pf.line_spacing = Pt(line)
        if indent:
            pf.first_line_indent = Pt(size * 2)
        if align is not None:
            p.alignment = align
        _set_run_font(p.add_run(text), font, "Times New Roman", size, bold=bold)
        return p

    para(f"{proj_name}施工合同", 20.0, "方正小标宋_GBK", indent=False, align=WD_ALIGN_PARAGRAPH.CENTER, after=4, line=32)
    para("协议书", 16.0, "黑体", indent=False, align=WD_ALIGN_PARAGRAPH.CENTER, after=10, line=28)
    para(f"发包人：{owner['owner_name']}", indent=False)
    para("（以下简称甲方）", indent=False)
    para(f"承包人：{contractor}", indent=False)
    para("（以下简称乙方）", indent=False, after=6)
    para(f"依照《中华人民共和国民法典》、《中华人民共和国建筑法》、《中华人民共和国公路法》及其他有关法律、行政法规，双方在遵循自愿、公平和诚实信用的原则上，对{proj_name}事项协商一致，订立本合同。")

    if price_mode == "包干价":
        price_line = f"5.包干价格人民币{total_fmt}元（{upper}）。合同价包含：工程费用、安全文明施工费、税费、管理费及工程保险费。"
        settle_line = "完成合同约定的全部建设内容并经甲方现场验收合格后一次性结算。"
    else:
        price_line = (f"5.暂定合同价人民币{total_fmt}元（{upper}）。合同价包含：工程费用、安全文明施工费、税费、管理费及工程保险费，"
                      "工程量按工程量清单及现场实际收方据实结算，最终结算金额以实际完成并验收合格的工程量为准。")
        settle_line = "工程完工后，由甲方组织现场验收和工程量收方。结算按照工程量清单综合单价及现场实际收方工程量据实计算，乙方应按甲方要求完善收方、签证、验收及结算资料。"

    sections = [
        ("一、工程概况", [
            f"1.工程名称：{proj_name}。",
            f"2.工程地点：{_contract_place(project)}。",
            f"3.资金来源：{project.get('funding_source') or '农村公路养护资金'}。",
            f"4.建设内容：{content.rstrip('。')}。具体施工内容及工程量按工程量清单和现场实际情况实施。",
            price_line,
        ]),
        ("二、合同工期", [f"工程工期为{work_days}日历天。"]),
        ("三、工程结算", [settle_line]),
        ("四、付款方式", [f"项目完工经甲方验收合格后在{pay_days}个工作日内将验收确定金额的100%支付至乙方指定账户。"]),
        ("五、竣工验收", [
            "1.乙方必须按工程合同工期、合同约定的承包范围等按时、优质、安全全面完成工程建设内容。涉及基槽开挖、基层修复、挡墙基础等隐蔽工程的，应在隐蔽前报甲方检查、收方并留存影像资料，经确认后方可进入下一道工序。",
            "2.工程完工后，由承包方向发包方提出书面申请，发包方组织相关部门对工程进行全面验收，相关单位及人员签字认可后方可交付使用。",
            "3.验收质量标准：达到国家现行有关施工质量验收规范要求的合格工程。",
            "4.工程竣工资料由乙方编制完成完整的竣工资料，一式三套，交付给甲方。",
        ]),
        ("六、材料及设备供应", [
            "1.工程所需的材料、成品及半成品、设备设施全部由乙方负责采购合格产品。",
            "2.乙方所采购的材料及设备必须为环保、合格产品。",
        ]),
        ("七、安全责任", [
            "1.乙方应严格落实安全生产主体责任，按照国家、行业及地方有关安全生产规定组织施工，对本项目施工现场安全、作业人员安全、机械设备安全、交通组织安全及第三方人身财产安全承担全部管理责任。",
            "2.乙方进场前应结合现场实际制定安全作业方案和应急处置措施，明确现场负责人、安全管理人员、作业流程、防护措施、警戒范围、机械作业半径、人员撤离路线及突发情况处置方式，并向作业人员进行安全技术交底。",
            "3.乙方应为作业人员配备符合要求的安全帽、安全带、防滑鞋、反光背心等劳动防护用品；高处临边、陡坡排危等作业应落实防坠落、防滑移、防落石、防机械伤害等措施，严禁违章指挥、违章操作。",
            "4.乙方应在施工区域设置明显警示标志、安全围挡和警戒线，安排专人值守，做好临时交通管制和疏导，禁止无关人员和车辆进入危险区域。",
            "5.遇强降雨、大风、夜间视线不足、坡体持续变形等不具备安全施工条件的情形，乙方应立即停止作业并组织人员撤离，待安全条件具备后方可恢复施工。",
            "6.甲方有权对施工现场安全情况进行监督检查，发现安全隐患或违章作业的，有权要求乙方立即停工整改。施工期间因乙方原因造成的安全事故、第三方损失、行政处罚及赔偿责任，均由乙方依法依规自行承担。",
        ]),
        ("八、甲方的责任和义务", ["负责施工期间相关协调事务，保障乙方顺利施工。"]),
        ("九、乙方的责任和义务", [
            "1.乙方加强施工组织管理，确保工程质量、安全、工期按合同要求完成，并签订安全责任书，编制可行的项目施工组织实施方案。",
            "2.施工过程中确保工程质量，否则造成的后果由乙方全部负责。涉及单项隐蔽工程，在施工中必须第一时间向建设单位申请并验收。",
            "3.施工用水及用电由村社协调水、电搭接源头，搭接源头至施工现场由乙方自行负责，施工用电过程中的所有安全责任均由乙方自行负责。",
            "4.乙方积极配合建设单位对项目进行全面监督管理。乙方违反国家现行施工规范、操作规程的违章作业，建设单位发现一次视情节处以乙方200-1000元的罚款。",
        ]),
        ("十、违约责任", ["合同签订后，双方任意一方若违约，应向另一方支付总合同价的10%作为违约金。合同工期除不可抗力因素外（自然灾害），乙方必须按合同约定时间完成工程任务。"]),
        ("十一、附则", [
            "1.本合同一式四份，甲方两份、乙方两份，双方代表签字盖章后立即生效。",
            "2.本合同在履行过程中发生的争议，由双方当事人协商解决，协商不成的提请重庆仲裁委员会按照规则进行仲裁，仲裁裁决对合同双方均有约束力。",
        ]),
    ]
    for heading, lines in sections:
        para(heading, 14.0, "黑体", indent=False, before=6, after=2)
        for ln in lines:
            para(ln)

    # 签署栏：左发包人、右承包人（均含地址、电话）
    left = [
        "发包人：（单位公章）",
        "法定代表人或其委托代理人：",
        "（签字）",
        f"地址：{owner['owner_address']}",
        "部门负责人：",
        "经办人：",
        f"电话：{owner['owner_phone']}",
    ]
    right = [
        "承包人：（单位公章）",
        "法定代表人或其委托代理人：" + (ci.get("contractor_legal") or ""),
        "（签字）",
        f"地址：{ci.get('contractor_address') or blank}",
        f"电话：{ci.get('contractor_phone') or blank}",
        f"统一社会信用代码：{ci.get('contractor_credit_code') or blank}",
        f"开户银行：{ci.get('contractor_bank') or blank}",
        f"银行账号：{ci.get('contractor_account') or blank}",
    ]
    doc.add_paragraph().paragraph_format.space_after = Pt(4)
    tbl = doc.add_table(rows=max(len(left), len(right)), cols=2)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_no_borders(tbl)
    for ri in range(len(tbl.rows)):
        for cj, col in enumerate((left, right)):
            cell = tbl.rows[ri].cells[cj]
            cell.width = Cm(8.0)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            if ri < len(col):
                _set_run_font(p.add_run(col[ri]), "仿宋", "Times New Roman", 12.0)
    para("签约时间：      年      月      日", 13.0, indent=False, before=12)

    out_path = save_docx(doc, output_dir / make_ascii_filename(project["name"], "contract", "docx"))
    return out_path


# ---------------------------------------------------------------- 收方单 / 验收单（V2.1：界面中可编辑，导出时按编辑内容生成）
def _num_or_none(v):
    try:
        if v in (None, ""):
            return None
        return to_decimal(str(v).replace(",", ""))
    except Exception:
        return None


def _fmt_qty(v) -> str:
    d = _num_or_none(v)
    if d is None:
        return str(v or "")
    return f"{r2(d):.2f}"


def default_field_doc(project: dict[str, Any]) -> dict[str, Any]:
    items = [c for c in (project.get("cost_items") or []) if c.get("enabled", True)]
    calc_rows = []
    for c in items:
        formula = (c.get("formula_text") or "").split("=")[0].strip() if "=" in (c.get("formula_text") or "") else (c.get("formula_text") or "")
        calc_rows.append({"part": "", "item": c["name"], "formula": formula, "unit": c.get("unit", ""),
                          "qty": c.get("effective_qty", ""), "remark": "现场实测"})
    settle_rows = [{"name": c["name"], "unit": c.get("unit", ""), "qty": c.get("effective_qty", ""), "price": c.get("unit_price", "")} for c in items]
    return {
        "content": f"{project.get('name', '')}工程量现场收方",
        "calc_rows": calc_rows,
        "settle_rows": settle_rows,
        "conclusion": "经建设单位、监督单位、施工单位现场共同测量，上述工程量属实。",
    }


def default_acceptance_doc(project: dict[str, Any]) -> dict[str, Any]:
    items = [c for c in (project.get("cost_items") or []) if c.get("enabled", True)]
    return {
        "people": "",
        "time": "",
        "rows": [{"name": c["name"], "unit": c.get("unit", ""), "price": c.get("unit_price", ""),
                  "design_qty": c.get("effective_qty", ""), "accept_qty": ""} for c in items],
        "opinion": "",
    }


def _new_a4(top=2.2, bottom=2.0, lr=2.2):
    doc = docx.Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(top)
    sec.bottom_margin = Cm(bottom)
    sec.left_margin = Cm(lr)
    sec.right_margin = Cm(lr)
    return doc


def _grid(doc, headers, rows, widths, size=12.0, bold_last=False, aligns=None):
    tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_row_header(tbl.rows[0])
    for j, h in enumerate(headers):
        cell = tbl.rows[0].cells[j]
        cell.width = widths[j]
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        _set_cell_borders(cell)
        _set_cell_margins(cell, top=70, bottom=70, left=70, right=70)
        para = cell.paragraphs[0]
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _set_run_font(para.add_run(h), "黑体", "Times New Roman", size, bold=True)
    for i, vals in enumerate(rows, 1):
        last = bold_last and i == len(rows)
        _set_row_cant_split(tbl.rows[i])
        for j, v in enumerate(vals):
            cell = tbl.rows[i].cells[j]
            cell.width = widths[j]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            _set_cell_borders(cell)
            _set_cell_margins(cell, top=70, bottom=70, left=70, right=70)
            para = cell.paragraphs[0]
            al = (aligns or ["c"] * len(headers))[j]
            para.alignment = {"c": WD_ALIGN_PARAGRAPH.CENTER, "l": WD_ALIGN_PARAGRAPH.LEFT, "r": WD_ALIGN_PARAGRAPH.RIGHT}[al]
            _set_run_font(para.add_run(str(v)), "黑体" if last else "仿宋", "Times New Roman", size, bold=last)
    return tbl


def _heading(doc, text, size=14.0, before=10, after=4):
    ph = doc.add_paragraph()
    ph.paragraph_format.space_before = Pt(before)
    ph.paragraph_format.space_after = Pt(after)
    _set_run_font(ph.add_run(text), "黑体", "Times New Roman", size, bold=True)
    return ph


def _text(doc, text, size=13.0, indent=True, before=0, after=2, line=24):
    for ln in [x for x in str(text or "").split("\n")] or [""]:
        pp = doc.add_paragraph()
        pf = pp.paragraph_format
        pf.space_before = Pt(before)
        pf.space_after = Pt(after)
        pf.line_spacing = Pt(line)
        if indent:
            pf.first_line_indent = Pt(size * 2)
        _set_run_font(pp.add_run(ln), "仿宋", "Times New Roman", size)


def generate_field_measurement_docx(project: dict[str, Any], output_dir: Path) -> Path:
    """现场收方记录单：格式参照街道已用收方单（工程名称 / 收方简图 / 工程量计算表 / 结算价格 / 收方结论 / 签认栏）。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    fd = dict(default_field_doc(project))
    fd.update({k: v for k, v in ((project.get("contract_info") or {}).get("field_doc") or {}).items() if v is not None})
    name = project.get("name") or "农村公路整治"
    proj_name = name if name.startswith(("涪陵区", "李渡街道")) else f"涪陵区李渡街道{name}"
    if not proj_name.endswith("工程"):
        proj_name += "工程"

    doc = _new_a4(1.8, 1.8, 2.0)
    pt = doc.add_paragraph()
    pt.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pt.paragraph_format.space_after = Pt(10)
    _set_run_font(pt.add_run("现场收方记录单"), "方正小标宋_GBK", "Times New Roman", 20.0, bold=True)

    head = doc.add_table(rows=2, cols=2)
    head.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, (k, v) in enumerate((("工程名称：", proj_name), ("工程内容、部位、签证事项：", fd.get("content") or ""))):
        for j, t in enumerate((k, v)):
            cell = head.rows[i].cells[j]
            cell.width = Cm(4.6) if j == 0 else Cm(12.4)
            _set_cell_borders(cell)
            _set_cell_margins(cell, top=80, bottom=80)
            _set_run_font(cell.paragraphs[0].add_run(t), "黑体" if j == 0 else "仿宋", "Times New Roman", 12.0)

    _heading(doc, "一、现场收方简图")
    box = doc.add_table(rows=1, cols=1)
    box.alignment = WD_TABLE_ALIGNMENT.CENTER
    bc = box.rows[0].cells[0]
    bc.width = Cm(17.0)
    _set_cell_borders(bc)
    bp = bc.paragraphs[0]
    bp.paragraph_format.space_after = Pt(110)
    _set_run_font(bp.add_run("（现场测量示意图，可手绘或粘贴照片）"), "仿宋", "Times New Roman", 11.0, color=(120, 120, 120))

    _heading(doc, "二、工程量计算表")
    calc = fd.get("calc_rows") or []
    _grid(doc, ["序号", "部位", "计算项目", "计算式", "单位", "工程量", "备注"],
          [[str(i), r.get("part", ""), r.get("item", ""), r.get("formula", ""), r.get("unit", ""), _fmt_qty(r.get("qty")), r.get("remark", "")]
           for i, r in enumerate(calc, 1)] or [["", "", "", "", "", "", ""]],
          [Cm(1.2), Cm(2.0), Cm(4.0), Cm(3.6), Cm(1.4), Cm(2.0), Cm(2.8)], 11.0,
          aligns=["c", "c", "l", "l", "c", "r", "l"])

    _heading(doc, "三、结算价格")
    rows, total = [], Decimal("0")
    for i, r in enumerate(fd.get("settle_rows") or [], 1):
        q, pr = _num_or_none(r.get("qty")), _num_or_none(r.get("price"))
        amt = r2(q * pr) if q is not None and pr is not None else None
        if amt is not None:
            total += amt
        rows.append([str(i), r.get("name", ""), r.get("unit", ""), _fmt_qty(r.get("qty")),
                     fmt_money(r2(pr)) if pr is not None else "", fmt_money(amt) if amt is not None else ""])
    total = r2(total)
    rows.append(["", "结算合计", "", "", "", fmt_money(total)])
    _grid(doc, ["序号", "工程项目", "单位", "结算工程量", "单价（元）", "金额（元）"], rows,
          [Cm(1.2), Cm(6.6), Cm(1.6), Cm(2.4), Cm(2.4), Cm(2.8)], 12.0, bold_last=True,
          aligns=["c", "l", "c", "r", "r", "r"])
    _text(doc, f"结算金额（小写）：¥{fmt_money(total)}元    （大写）：人民币{rmb_uppercase(total)}", 12.5, indent=False, before=6)

    _heading(doc, "四、收方结论")
    _text(doc, fd.get("conclusion") or "", 12.5)

    _heading(doc, "五、签认栏")
    sig = doc.add_table(rows=2, cols=3)
    sig.alignment = WD_TABLE_ALIGNMENT.CENTER
    for j, label in enumerate(["建设单位：", "监督单位：", "施工单位："]):
        c0, c1 = sig.rows[0].cells[j], sig.rows[1].cells[j]
        for cc in (c0, c1):
            cc.width = Cm(5.6)
            _set_cell_borders(cc)
        _set_cell_margins(c0, top=80, bottom=520)
        _set_run_font(c0.paragraphs[0].add_run(label), "仿宋", "Times New Roman", 12.0)
        p1 = c1.paragraphs[0]
        p1.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        _set_run_font(p1.add_run("年    月    日"), "仿宋", "Times New Roman", 12.0)

    return save_docx(doc, output_dir / make_ascii_filename(project["name"], "field_measurement", "docx"))


def generate_acceptance_docx(project: dict[str, Any], output_dir: Path) -> Path:
    """工程验收单：格式参照街道已用验收单（项目名称 / 单价 / 设计工程量 / 验收工程量 / 总价）；界面中编辑的内容一并导出。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    ci = project.get("contract_info") or {}
    ad = dict(default_acceptance_doc(project))
    ad.update({k: v for k, v in (ci.get("acceptance_doc") or {}).items() if v is not None})
    name = project.get("name") or "农村公路整治"
    title = name if name.startswith("李渡街道") else f"李渡街道{name}"
    title = title if title.endswith("工程") else title + "工程"

    doc = _new_a4(2.2, 2.0, 2.2)
    pt = doc.add_paragraph()
    pt.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pt.paragraph_format.space_after = Pt(12)
    _set_run_font(pt.add_run(f"{title}验收单"), "方正小标宋_GBK", "Times New Roman", 20.0, bold=True)

    meta = doc.add_table(rows=2, cols=2)
    _set_table_no_borders(meta)
    vals = [(f"验收人员：{ad.get('people') or ''}", f"施工单位：{ci.get('contractor_name') or ''}"),
            (f"验收时间：{ad.get('time') or '      年    月    日'}", f"工程地点：{_contract_place(project)}")]
    for i, (l, r_) in enumerate(vals):
        for j, v in enumerate((l, r_)):
            para = meta.rows[i].cells[j].paragraphs[0]
            para.paragraph_format.space_after = Pt(4)
            _set_run_font(para.add_run(v), "仿宋", "Times New Roman", 13.0)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)

    rows, total, any_acc = [], Decimal("0"), False
    for i, r in enumerate(ad.get("rows") or [], 1):
        pr, aq = _num_or_none(r.get("price")), _num_or_none(r.get("accept_qty"))
        unit = r.get("unit") or ""
        amt = r2(pr * aq) if pr is not None and aq is not None else None
        if amt is not None:
            total += amt
            any_acc = True
        rows.append([str(i), r.get("name", ""), f"{fmt_money(r2(pr))}元/{unit}" if pr is not None else "",
                     f"{_fmt_qty(r.get('design_qty'))}{unit}" if r.get("design_qty") not in (None, "") else "",
                     f"{_fmt_qty(aq)}{unit}" if aq is not None else "", fmt_money(amt) if amt is not None else ""])
    rows.append(["", "合计", "", "", "", fmt_money(r2(total)) if any_acc else ""])
    _grid(doc, ["序号", "项目名称", "单价", "设计工程量", "验收工程量", "总价（元）"], rows,
          [Cm(1.3), Cm(6.0), Cm(2.6), Cm(2.6), Cm(2.4), Cm(2.6)], 12.0, bold_last=True,
          aligns=["c", "l", "c", "c", "c", "r"])

    _text(doc, "验收意见：" + (ad.get("opinion") or ""), 13.0, indent=False, before=14, line=26)
    if not ad.get("opinion"):
        _text(doc, "\n", 13.0, indent=False)
    sig = doc.add_table(rows=2, cols=3)
    _set_table_no_borders(sig)
    for j, label in enumerate(["建设单位（签字）：", "村（社区）（签字）：", "施工单位（签字）："]):
        _set_run_font(sig.rows[0].cells[j].paragraphs[0].add_run(label), "仿宋", "Times New Roman", 13.0)
        p1 = sig.rows[1].cells[j].paragraphs[0]
        p1.paragraph_format.space_before = Pt(24)
        _set_run_font(p1.add_run("    年   月   日"), "仿宋", "Times New Roman", 12.0)

    return save_docx(doc, output_dir / make_ascii_filename(project["name"], "acceptance", "docx"))


def convert_docx_to_pdf_windows(docx_path: Path) -> tuple[Path | None, str]:
    """Optional PDF conversion via local Microsoft Word COM automation on Windows."""
    if os.name != "nt":
        return None, "当前非 Windows 环境，已跳过 Word COM 转 PDF。"
    pdf_path = docx_path.with_suffix(".pdf")
    ps_script = (
        "$ErrorActionPreference='Stop';"
        "$word = New-Object -ComObject Word.Application;"
        "$word.Visible = $false;"
        "try {"
        f"  $doc = $word.Documents.Open('{str(docx_path)}', $false, $true);"
        f"  $doc.SaveAs([ref]'{str(pdf_path)}', [ref]17);"
        "  $doc.Close($false);"
        "} finally {"
        "  $word.Quit();"
        "}"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=40,
        )
        if proc.returncode == 0 and pdf_path.exists():
            return pdf_path, ""
        err = (proc.stderr or proc.stdout or "Word COM 转换返回非零状态").strip()
        return None, f"PDF 转换失败（已保留可编辑 .docx）：{err[:200]}"
    except Exception as e:
        return None, f"PDF 转换未完成（已保留可编辑 .docx）：{e}"
