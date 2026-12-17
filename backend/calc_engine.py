"""Deterministic Decimal calculation engine for LiDu RoadPlan.

Strict rules:
- All engineering quantities and currency amounts use Decimal with ROUND_HALF_UP.
- Quantities are quantized to 2 decimal places (or custom precision) before multiplying by unit price,
  matching real engineering BOQ conventions (e.g., 8 * 2.13 * 0.80 = 13.63 -> 13.63 * 50 = 681.50).
- AI never computes or modifies quantities, unit prices, or totals.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from .atlas_data import WALL_SECTION_MAP
from .standard_items import (
    CULVERT_BY_SPEC,
    DITCH_BY_CODE,
    PRICE_BY_CODE,
    RAIL_BY_CODE,
    default_price,
)

Q2 = Decimal("0.01")
Q3 = Decimal("0.001")


def to_decimal(val: Any, default: str = "0") -> Decimal:
    if val is None or val == "":
        return Decimal(default)
    if isinstance(val, Decimal):
        return val
    try:
        s = str(val).strip().replace(",", "")
        return Decimal(s)
    except (InvalidOperation, ValueError):
        return Decimal(default)


def r2(d: Decimal) -> Decimal:
    return d.quantize(Q2, rounding=ROUND_HALF_UP)


def fmt_num(d: Decimal, places: int = 2) -> str:
    q = Decimal("1") if places == 0 else Decimal("0." + "0" * (places - 1) + "1")
    return str(d.quantize(q, rounding=ROUND_HALF_UP))


def fmt_money(d: Decimal) -> str:
    val = r2(d)
    return f"{val:,.2f}"


def rmb_uppercase(amount: Decimal | float | str) -> str:
    """Convert numeric RMB amount to standard Chinese uppercase currency string."""
    val = r2(to_decimal(amount))
    negative = val < 0
    val = abs(val)

    digits = "零壹贰叁肆伍陆柒捌玖"
    int_units = ["", "拾", "佰", "仟"]
    big_units = ["", "万", "亿", "兆"]

    total_cents = int((val * 100).to_integral_value(rounding=ROUND_HALF_UP))
    yuan = total_cents // 100
    jiao = (total_cents % 100) // 10
    fen = total_cents % 10

    if total_cents == 0:
        return "零元整"

    def section_to_cn(num: int) -> str:
        res = []
        zero_flag = False
        i = 0
        while num > 0:
            d = num % 10
            num //= 10
            if d == 0:
                if res and not zero_flag:
                    res.append("零")
                    zero_flag = True
            else:
                res.append(digits[d] + int_units[i])
                zero_flag = False
            i += 1
        return "".join(reversed(res))

    yuan_str = ""
    if yuan > 0:
        sec_idx = 0
        sections = []
        temp = yuan
        while temp > 0:
            sec = temp % 10000
            temp //= 10000
            sections.append((sec, sec_idx))
            sec_idx += 1
        sections.reverse()
        need_zero = False
        for i, (sec, idx) in enumerate(sections):
            if sec == 0:
                need_zero = True
            else:
                part = section_to_cn(sec)
                if i > 0 and (need_zero or sec < 1000):
                    part = "零" + part
                yuan_str += part + big_units[idx]
                need_zero = False
        yuan_str += "元"

    frac_str = ""
    if jiao == 0 and fen == 0:
        frac_str = "整"
    elif jiao > 0 and fen == 0:
        frac_str = f"{digits[jiao]}角整"
    elif jiao == 0 and fen > 0:
        frac_str = (f"零{digits[fen]}分") if yuan > 0 else f"{digits[fen]}分"
    else:
        frac_str = f"{digits[jiao]}角{digits[fen]}分"

    prefix = "负" if negative else ""
    return prefix + yuan_str + frac_str


def _build_derived_cost_items(measures: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any], list[str]]:
    """Convert structured MeasureItems into derived CostItem specs + summary + warnings."""
    derived: list[dict[str, Any]] = []
    warnings: list[str] = []
    summary: dict[str, Any] = {
        "concrete_total_length_m": "0.00",
        "concrete_total_area_m2": "0.00",
        "concrete_demo_vol_m3": "0.00",
        "concrete_new_vol_m3": "0.00",
        "asphalt_total_area_m2": "0.00",
        "asphalt_base_vol_m3": "0.00",
        "asphalt_exc_vol_m3": "0.00",
        "wall_total_length_m": "0.00",
        "wall_total_vol_m3": "0.00",
        "trench_total_vol_m3": "0.00",
        "riprap_total_vol_m3": "0.00",
        "guardrail_new_m": "0.00",
        "guardrail_restore_m": "0.00",
        "formula_notes": [],
        "structural_alerts": [],
    }

    c_len = Decimal("0")
    c_area = Decimal("0")
    c_demo = Decimal("0")
    c_new = Decimal("0")
    a_area = Decimal("0")
    a_base = Decimal("0")
    a_exc = Decimal("0")
    w_len = Decimal("0")
    w_vol = Decimal("0")
    t_vol = Decimal("0")
    r_vol = Decimal("0")
    g_new = Decimal("0")
    g_res = Decimal("0")

    for m in measures:
        if not m.get("enabled", True):
            continue
        m_id = str(m.get("id", "m"))
        m_type = m.get("measure_type", "")
        cfg = m.get("config") or {}

        # 1. 水泥混凝土路面（多段）
        if m_type == "concrete_pavement":
            segments = cfg.get("segments") or []
            material = cfg.get("material", "C25普通")
            do_demo = bool(cfg.get("include_demolition", True))
            do_pour = bool(cfg.get("include_pouring", True))
            seg_len_sum = Decimal("0")
            seg_area_sum = Decimal("0")
            seg_demo_sum = Decimal("0")
            seg_new_sum = Decimal("0")
            demo_parts = []
            new_parts = []
            lens = []
            same_w = True
            same_t_old = True
            same_t_new = True
            first_w = None
            first_t_old = None
            first_t_new = None

            for idx, seg in enumerate(segments):
                L = to_decimal(seg.get("length_m"))
                W = to_decimal(seg.get("width_m"))
                T_old = to_decimal(seg.get("t_old_m", "0.20"))
                T_new = to_decimal(seg.get("t_new_m", "0.20"))
                if L <= 0 or W <= 0:
                    continue
                if first_w is None:
                    first_w, first_t_old, first_t_new = W, T_old, T_new
                else:
                    if W != first_w:
                        same_w = False
                    if T_old != first_t_old:
                        same_t_old = False
                    if T_new != first_t_new:
                        same_t_new = False
                area = r2(L * W)
                v_old = r2(L * W * T_old)
                v_new = r2(L * W * T_new)
                seg_len_sum += L
                seg_area_sum += area
                seg_demo_sum += v_old
                seg_new_sum += v_new
                lens.append(fmt_num(L, 2).rstrip("0").rstrip("."))
                seg_name = seg.get("name") or f"段{idx + 1}"
                demo_parts.append(f"{seg_name}{L}×{W}×{T_old}={v_old}m³")
                new_parts.append(f"{seg_name}{L}×{W}×{T_new}={v_new}m³")

            if seg_area_sum > 0:
                c_len += seg_len_sum
                c_area += seg_area_sum
                if same_w and len(lens) > 1:
                    len_expr = f"({'+'.join(lens)})"
                    demo_formula = f"{len_expr}×{first_w}×{first_t_old} = {r2(seg_demo_sum)}m³" if same_t_old else " + ".join(demo_parts)
                    new_formula = f"{len_expr}×{first_w}×{first_t_new} = {r2(seg_new_sum)}m³" if same_t_new else " + ".join(new_parts)
                elif len(lens) == 1:
                    demo_formula = f"{lens[0]}×{first_w}×{first_t_old} = {r2(seg_demo_sum)}m³"
                    new_formula = f"{lens[0]}×{first_w}×{first_t_new} = {r2(seg_new_sum)}m³"
                else:
                    demo_formula = " + ".join(demo_parts) + f" = {r2(seg_demo_sum)}m³"
                    new_formula = " + ".join(new_parts) + f" = {r2(seg_new_sum)}m³"

                thick_cm = int((first_t_new * 100).to_integral_value(rounding=ROUND_HALF_UP)) if first_t_new else 20
                mat_label = f"{material}混凝土路面" if "混凝土" not in material else material
                if material == "C25早强":
                    pour_name = f"{thick_cm}cm厚C25水泥混凝土路面（早强）"
                    pour_remark = f"{new_formula.split('=')[0].strip()}；面积{r2(seg_area_sum)}㎡（早强混凝土）"
                elif material == "C25普通":
                    pour_name = f"{thick_cm}cm厚C25水泥混凝土路面"
                    pour_remark = f"{new_formula.split('=')[0].strip()}；面积{r2(seg_area_sum)}㎡"
                else:
                    pour_name = f"{thick_cm}cm厚{mat_label}"
                    pour_remark = f"{new_formula.split('=')[0].strip()}；面积{r2(seg_area_sum)}㎡"

                if do_demo and seg_demo_sum > 0:
                    c_demo += seg_demo_sum
                    derived.append({
                        "source_key": f"{m_id}:concrete_demo",
                        "measure_id": m_id,
                        "category": "路面工程",
                        "name": "原破损路面破除、清理及转运",
                        "unit": "m³",
                        "calc_qty": str(r2(seg_demo_sum)),
                        "formula_text": demo_formula,
                        "default_price": "30.00",
                        "default_remark": f"{demo_formula.split('=')[0].strip()}；含清理转运",
                        "price_code": "P01",
                    })
                if do_pour and seg_new_sum > 0:
                    c_new += seg_new_sum
                    derived.append({
                        "source_key": f"{m_id}:concrete_pour",
                        "measure_id": m_id,
                        "category": "路面工程",
                        "name": pour_name,
                        "unit": "m³",
                        "calc_qty": str(r2(seg_new_sum)),
                        "formula_text": new_formula,
                        "default_price": "500.00",
                        "default_remark": pour_remark,
                        "price_code": "P07",
                    })
                    summary["formula_notes"].append(f"路面{new_formula}")

                # V2.0：水泥混凝土路面下设水泥稳定碎石基层（可选）
                if cfg.get("include_base"):
                    t_base = to_decimal(cfg.get("t_base_m", "0.20"))
                    if t_base > 0:
                        base_vol = r2(seg_area_sum * t_base)
                        base_cm = int((t_base * 100).to_integral_value(rounding=ROUND_HALF_UP))
                        derived.append({
                            "source_key": f"{m_id}:concrete_base",
                            "measure_id": m_id,
                            "category": "路面基层",
                            "name": f"{base_cm}cm厚水泥稳定碎石基层（5.5%水泥）",
                            "unit": "m³",
                            "calc_qty": str(base_vol),
                            "formula_text": f"{r2(seg_area_sum)}㎡ × {t_base} = {base_vol}m³",
                            "default_price": "320.00",
                            "default_remark": "含拌和料、运输、摊铺、碾压等",
                            "price_code": "P08",
                        })
                        summary["formula_notes"].append(f"水稳基层{r2(seg_area_sum)}×{t_base}={base_vol}m³")
                # V2.0：级配碎石垫层（可选，按面积计）
                if cfg.get("include_cushion"):
                    derived.append({
                        "source_key": f"{m_id}:concrete_cushion",
                        "measure_id": m_id,
                        "category": "路面基层",
                        "name": "10cm厚级配碎石垫层（碾压密实）",
                        "unit": "㎡",
                        "calc_qty": str(r2(seg_area_sum)),
                        "formula_text": f"垫层面积 = {r2(seg_area_sum)}㎡",
                        "default_price": "14.00",
                        "default_remark": "100mm级配碎石碾压密实",
                        "price_code": "P31",
                    })

        # 2. 沥青路面与水稳基层（多段）
        elif m_type == "asphalt_pavement":
            segments = cfg.get("segments") or []
            asphalt_spec = cfg.get("asphalt_spec", "7cm AC-16沥青混凝土面层")
            base_spec = cfg.get("base_spec", "30cm水泥稳定碎石基层（5.5%水泥含量）")
            do_exc = bool(cfg.get("include_excavation", True))
            seg_area_sum = Decimal("0")
            seg_base_sum = Decimal("0")
            seg_exc_sum = Decimal("0")
            area_parts, base_parts, exc_parts = [], [], []
            for idx, seg in enumerate(segments):
                L = to_decimal(seg.get("length_m"))
                W = to_decimal(seg.get("width_m"))
                t_a = to_decimal(seg.get("t_asphalt_m", "0.07"))
                has_base = bool(seg.get("include_base", True))
                t_b = to_decimal(seg.get("t_base_m", "0.30")) if has_base else Decimal("0")
                if L <= 0 or W <= 0:
                    continue
                area = r2(L * W)
                v_base = r2(area * t_b) if has_base else Decimal("0")
                v_exc = r2(area * (t_a + t_b))
                seg_area_sum += area
                seg_base_sum += v_base
                seg_exc_sum += v_exc
                label = seg.get("name") or f"K段{idx+1}"
                area_parts.append(f"{label}({L}×{W}={area}㎡)")
                if has_base:
                    base_parts.append(f"{label}({area}×{t_b}={v_base}m³)")
                exc_parts.append(f"{label}({area}×{t_a + t_b}={v_exc}m³)")

            if seg_area_sum > 0:
                a_area += seg_area_sum
                a_base += seg_base_sum
                a_exc += seg_exc_sum
                if do_exc and seg_exc_sum > 0:
                    derived.append({
                        "source_key": f"{m_id}:asphalt_exc",
                        "measure_id": m_id,
                        "category": "沥青路面",
                        "name": "病害路面及基层开挖、清理、转运",
                        "unit": "m³",
                        "calc_qty": str(r2(seg_exc_sum)),
                        "formula_text": " + ".join(exc_parts) + f" = {r2(seg_exc_sum)}m³",
                        "default_price": "100.00",
                        "default_remark": "按实际收方",
                        "price_code": "P03",
                    })
                if seg_base_sum > 0:
                    derived.append({
                        "source_key": f"{m_id}:asphalt_base",
                        "measure_id": m_id,
                        "category": "沥青路面",
                        "name": base_spec,
                        "unit": "m³",
                        "calc_qty": str(r2(seg_base_sum)),
                        "formula_text": " + ".join(base_parts) + f" = {r2(seg_base_sum)}m³",
                        "default_price": "320.00",
                        "default_remark": "含拌和料、运输、摊铺、碾压等",
                        "price_code": "P08",
                    })
                derived.append({
                    "source_key": f"{m_id}:asphalt_surface",
                    "measure_id": m_id,
                    "category": "沥青路面",
                    "name": asphalt_spec,
                    "unit": "㎡",
                    "calc_qty": str(r2(seg_area_sum)),
                    "formula_text": " + ".join(area_parts) + f" = {r2(seg_area_sum)}㎡",
                    "default_price": "150.00",
                    "default_remark": "含粘层/透层、摊铺碾压及接缝处理",
                    "price_code": "P09",
                })
                summary["formula_notes"].append(f"沥青面层合计{r2(seg_area_sum)}㎡" + (f"、水稳基层{r2(seg_base_sum)}m³" if seg_base_sum > 0 else ""))

        # 3. 挡墙工程（TYS3-6 及参考断面）
        elif m_type == "retaining_wall":
            sec_code = cfg.get("section_code", "TYS3-6-6M")
            sec = WALL_SECTION_MAP.get(sec_code, WALL_SECTION_MAP["TYS3-6-6M"])
            L_w = to_decimal(cfg.get("length_m"))
            if sec_code == "CUSTOM":
                vol_per_m = to_decimal(cfg.get("custom_vol_per_m"))
                H_w = to_decimal(cfg.get("custom_height_m"))
                atlas_desc = "自定义断面"
            else:
                vol_per_m = to_decimal(sec["volume_per_m"])
                H_w = Decimal(str(sec["height_m"]))
                atlas_desc = f"{sec['atlas']}（{fmt_num(H_w, 0)}m高，{vol_per_m}m³/延米）"

            position = cfg.get("position", "临空外侧路肩墙")
            material = cfg.get("material", "C25片石混凝土")
            wall_vol = r2(L_w * vol_per_m)

            if L_w > 0 and vol_per_m > 0:
                w_len += L_w
                w_vol += wall_vol
                wall_formula = f"{L_w} × {vol_per_m} = {wall_vol}m³"
                wall_name = f"{material}{sec['wall_type']}" if sec_code != "CUSTOM" else f"{material}挡墙（自定义断面）"
                # 基槽（默认不勾选）
                if cfg.get("include_trench"):
                    trench_mode = cfg.get("trench_mode", "dims")
                    if trench_mode == "direct":
                        tv = r2(to_decimal(cfg.get("trench_direct_qty")))
                        t_formula = f"直接输入 = {tv}m³"
                        t_rem = "按现场收方控制"
                    else:
                        tl = to_decimal(cfg.get("trench_length_m", L_w))
                        tw = to_decimal(cfg.get("trench_width_m"))
                        td = to_decimal(cfg.get("trench_depth_m"))
                        if tw <= 0 or td <= 0:
                            warnings.append(f"挡墙[{m.get('title', '挡墙')}]已勾选基槽开挖，请补充基槽宽度和开挖深度（系统不自动编造）。")
                            tv = Decimal("0")
                            t_formula = "待填写基槽宽与深"
                            t_rem = "请填写宽与深"
                        else:
                            tv = r2(tl * tw * td)
                            t_formula = f"{tl} × {tw} × {td} = {tv}m³"
                            t_rem = f"{tl}×{tw}×{td}；按概算控制断面"
                    if tv > 0:
                        t_vol += tv
                        derived.append({
                            "source_key": f"{m_id}:wall_trench",
                            "measure_id": m_id,
                            "category": "挡墙工程",
                            "name": "挡墙基槽开挖、清理及弃置",
                            "unit": "m³",
                            "calc_qty": str(tv),
                            "formula_text": t_formula,
                            "default_price": "50.00",
                            "default_remark": t_rem,
                            "price_code": "P04",
                        })
                        summary["formula_notes"].append(f"基槽开挖{t_formula}")

                # 片石换填（默认不勾选）
                if cfg.get("include_riprap"):
                    rl = to_decimal(cfg.get("riprap_length_m", L_w))
                    rw = to_decimal(cfg.get("riprap_width_m"))
                    rd = to_decimal(cfg.get("riprap_depth_m"))
                    if rw <= 0 or rd <= 0:
                        warnings.append(f"挡墙[{m.get('title', '挡墙')}]已勾选片石换填，请填写换填宽度与深度。")
                    else:
                        rv = r2(rl * rw * rd)
                        r_vol += rv
                        r_formula = f"{rl} × {rw} × {rd} = {rv}m³"
                        derived.append({
                            "source_key": f"{m_id}:wall_riprap",
                            "measure_id": m_id,
                            "category": "挡墙工程",
                            "name": "片石换填（包工包料含运输）",
                            "unit": "m³",
                            "calc_qty": str(rv),
                            "formula_text": r_formula,
                            "default_price": "60.00",
                            "default_remark": f"{rl}×{rw}×{rd}；含片石、运输、抛填及压实",
                            "price_code": "P12",
                        })
                        summary["formula_notes"].append(f"片石换填{r_formula}")

                derived.append({
                    "source_key": f"{m_id}:wall_body",
                    "measure_id": m_id,
                    "category": "挡墙工程",
                    "name": wall_name,
                    "unit": "m³",
                    "calc_qty": str(wall_vol),
                    "formula_text": wall_formula,
                    "default_price": {"C20片石混凝土": "550.00", "C25混凝土": "560.00", "浆砌片石": "420.00"}.get(material, "500.00"),
                    "default_remark": f"{L_w}×{vol_per_m}，{position}，{atlas_desc}",
                    "price_code": {"C20片石混凝土": "P06", "C25混凝土": "P68", "浆砌片石": "P69"}.get(material, "P05"),
                })
                summary["formula_notes"].append(f"挡墙{wall_formula}")

                # 墙背透水回填（可选，默认不勾选）
                if cfg.get("include_backfill"):
                    bv = r2(to_decimal(cfg.get("backfill_qty_m3")))
                    if bv > 0:
                        derived.append({
                            "source_key": f"{m_id}:wall_backfill",
                            "measure_id": m_id,
                            "category": "挡墙工程",
                            "name": "墙背透水性材料回填及分层夯实",
                            "unit": "m³",
                            "calc_qty": str(bv),
                            "formula_text": f"暂估回填 = {bv}m³",
                            "default_price": "15.00",
                            "default_remark": "含材料、运输、分层夯实",
                            "price_code": "P13",
                        })

                # 泄水孔/反滤及沉降缝（可选，默认不勾选）
                if cfg.get("include_drain"):
                    drain_cnt = r2(to_decimal(cfg.get("drain_count", "1")))
                    if drain_cnt > 0:
                        derived.append({
                            "source_key": f"{m_id}:wall_drain",
                            "measure_id": m_id,
                            "category": "挡墙工程",
                            "name": "Φ100 PVC泄水孔、反滤层及沉降缝",
                            "unit": "项",
                            "calc_qty": str(drain_cnt),
                            "formula_text": f"按墙长{L_w}m配设 = {drain_cnt}项",
                            "default_price": "120.00",
                            "default_remark": "参照TYS3-6排水构造",
                            "price_code": "P67",
                        })

                # HRB400钢筋（可选，默认不勾选）
                if cfg.get("include_rebar"):
                    rebar_t = r2(to_decimal(cfg.get("rebar_tons")))
                    if rebar_t > 0:
                        derived.append({
                            "source_key": f"{m_id}:wall_rebar",
                            "measure_id": m_id,
                            "category": "挡墙工程",
                            "name": "HRB400钢筋（主筋Φ16、分布筋Φ12）",
                            "unit": "t",
                            "calc_qty": str(rebar_t),
                            "formula_text": f"暂定工程量 = {rebar_t}t",
                            "default_price": "3000.00",
                            "default_remark": "暂定工程量，按实际收方",
                            "price_code": "P17",
                        })

                # 独立结构安全校核提示（不塞满报告正文）
                if sec.get("needs_structural_check") or H_w >= Decimal("5") or "临空" in position or "临水" in position:
                    alert = (
                        f"结构复核提示：{position}（高{fmt_num(H_w, 1)}m、长{L_w}m，{atlas_desc}）"
                        "属于关键受力/临空或临水支挡结构，图集选型仅作方案概算参考，不能冒充专项施工图；"
                        "实施前须现场验槽并确保基础进入稳定持力层。"
                    )
                    summary["structural_alerts"].append(alert)

        # 4. 护栏工程（V2.0：多种护栏类型 + 示警桩）
        elif m_type == "guardrail":
            new_l = r2(to_decimal(cfg.get("new_length_m")))
            res_l = r2(to_decimal(cfg.get("restore_length_m")))
            rail_code = cfg.get("rail_type") or "P10"
            rail = RAIL_BY_CODE.get(rail_code, RAIL_BY_CODE["P10"])
            if cfg.get("include_new", True) and new_l > 0:
                g_new += new_l
                if rail["unit"] == "m³":
                    sec = to_decimal(cfg.get("wall_section_m2", "0.40"))
                    qty = r2(new_l * sec)
                    formula = f"{new_l}m × {sec}m²/m = {qty}m³"
                    remark = f"防撞墙长{new_l}m，断面{sec}m²"
                else:
                    qty = new_l
                    formula = f"新建护栏 = {new_l}m"
                    remark = f"护栏{new_l}m"
                derived.append({
                    "source_key": f"{m_id}:guardrail_new",
                    "measure_id": m_id,
                    "category": "安防护栏",
                    "name": rail["label"],
                    "unit": rail["unit"],
                    "calc_qty": str(qty),
                    "formula_text": formula,
                    "default_price": default_price(rail["code"], "200.00"),
                    "default_remark": remark,
                    "price_code": rail["code"],
                })
            if cfg.get("include_restore", False) and res_l > 0:
                g_res += res_l
                derived.append({
                    "source_key": f"{m_id}:guardrail_restore",
                    "measure_id": m_id,
                    "category": "安防护栏",
                    "name": "既有护栏拆除恢复",
                    "unit": "m",
                    "calc_qty": str(res_l),
                    "formula_text": f"拆除恢复 = {res_l}m",
                    "default_price": "55.00",
                    "default_remark": "按实际收方",
                    "price_code": "P11",
                })
            posts = r2(to_decimal(cfg.get("post_count")))
            if cfg.get("include_posts") and posts > 0:
                derived.append({
                    "source_key": f"{m_id}:guardrail_posts",
                    "measure_id": m_id,
                    "category": "安防护栏",
                    "name": "示警桩/警示柱",
                    "unit": "根",
                    "calc_qty": str(posts),
                    "formula_text": f"示警桩 = {posts}根",
                    "default_price": default_price("P73", "80.00"),
                    "default_remark": "反光膜警示桩",
                    "price_code": "P73",
                })

        # 5. 圆管涵与沉砂井（V2.0：D300~D1500 全规格、管基、洞口、开挖回填、沉砂井按尺寸计算）
        elif m_type == "culvert_well":
            pipe_len = r2(to_decimal(cfg.get("culvert_length_m")))
            pipe_spec = cfg.get("culvert_spec", "D1000")
            spec_info = CULVERT_BY_SPEC.get(pipe_spec, CULVERT_BY_SPEC["D1000"])
            if cfg.get("include_culvert", True) and pipe_len > 0:
                is_d1000 = pipe_spec == "D1000"
                derived.append({
                    "source_key": f"{m_id}:culvert_pipe",
                    "measure_id": m_id,
                    "category": "涵洞工程",
                    "name": f"{pipe_spec}钢筋砼圆管涵（国标Ⅲ级管）",
                    "unit": "m",
                    "calc_qty": str(pipe_len),
                    "formula_text": f"管涵长度 = {pipe_len}m",
                    "default_price": default_price(spec_info["code"], "990.00"),
                    "default_remark": "含开挖回填及人工费用" if is_d1000 else "国标Ⅲ级管，含安装接缝",
                    "price_code": spec_info["code"],
                })
                if cfg.get("include_bedding"):
                    derived.append({
                        "source_key": f"{m_id}:culvert_bedding",
                        "measure_id": m_id,
                        "category": "涵洞工程",
                        "name": "管涵C20混凝土垫层/管基",
                        "unit": "m",
                        "calc_qty": str(pipe_len),
                        "formula_text": f"按管长 = {pipe_len}m",
                        "default_price": default_price("P59", "70.00"),
                        "default_remark": "按管涵延米计",
                        "price_code": "P59",
                    })
            exc_q = r2(to_decimal(cfg.get("culvert_exc_m3")))
            if cfg.get("include_culvert_exc") and exc_q > 0:
                derived.append({
                    "source_key": f"{m_id}:culvert_exc",
                    "measure_id": m_id,
                    "category": "涵洞工程",
                    "name": "管涵开挖及回填",
                    "unit": "m³",
                    "calc_qty": str(exc_q),
                    "formula_text": f"开挖回填 = {exc_q}m³",
                    "default_price": default_price("P62", "30.00"),
                    "default_remark": "D1000单价已含挖填时勿重复计",
                    "price_code": "P62",
                })
            head_q = r2(to_decimal(cfg.get("headwall_m3")))
            if cfg.get("include_headwall") and head_q > 0:
                derived.append({
                    "source_key": f"{m_id}:culvert_headwall",
                    "measure_id": m_id,
                    "category": "涵洞工程",
                    "name": "涵洞洞口八字墙/端墙（C20片石混凝土）",
                    "unit": "m³",
                    "calc_qty": str(head_q),
                    "formula_text": f"洞口圬工 = {head_q}m³",
                    "default_price": default_price("P60", "480.00"),
                    "default_remark": "进出口八字墙/端墙",
                    "price_code": "P60",
                })
            if cfg.get("include_well", False):
                well_unit = cfg.get("well_unit", "m³")
                if cfg.get("well_mode") == "dims" and well_unit == "m³":
                    iL = to_decimal(cfg.get("well_l_m", "2.0"))
                    iW = to_decimal(cfg.get("well_w_m", "1.8"))
                    iH = to_decimal(cfg.get("well_h_m", "2.2"))
                    wt = to_decimal(cfg.get("well_wall_m", "0.20"))
                    wb = to_decimal(cfg.get("well_floor_m", "0.30"))
                    outer = (iL + 2 * wt) * (iW + 2 * wt) * (iH + wb)
                    well_qty = r2(outer - iL * iW * iH)
                    well_formula = f"({iL}+2×{wt})×({iW}+2×{wt})×({iH}+{wb}) − {iL}×{iW}×{iH} = {well_qty}m³"
                else:
                    well_qty = r2(to_decimal(cfg.get("well_qty")))
                    well_formula = f"沉砂井 = {well_qty}{well_unit}"
                if well_qty > 0:
                    derived.append({
                        "source_key": f"{m_id}:sediment_well",
                        "measure_id": m_id,
                        "category": "涵洞工程",
                        "name": "矩形C30混凝土沉砂井" if well_unit == "m³" else "沉沙井（小型，按处包干）",
                        "unit": well_unit,
                        "calc_qty": str(well_qty),
                        "formula_text": well_formula,
                        "default_price": "595.00" if well_unit == "m³" else "1000.00",
                        "default_remark": "含模板、内壁抹面及接缝封堵",
                        "price_code": "P16" if well_unit == "m³" else "P61",
                    })

        # 5b. 边沟 / 排水沟 / 截水沟（V2.0 新增，按断面自动算方量）
        elif m_type == "side_ditch":
            dtype = DITCH_BY_CODE.get(cfg.get("ditch_type", "rect_c20"), DITCH_BY_CODE["rect_c20"])
            label = cfg.get("ditch_name") or "边沟"
            L = r2(to_decimal(cfg.get("length_m")))
            b = to_decimal(cfg.get("b_m", dtype["b"]))
            h = to_decimal(cfg.get("h_m", dtype["h"]))
            t = to_decimal(cfg.get("t_m", dtype["t"]))
            tb = to_decimal(cfg.get("tb_m", dtype["tb"]))
            slope = to_decimal(cfg.get("slope_m", dtype["m"]))
            shape = dtype["shape"]
            if L > 0:
                if shape == "clean":
                    derived.append({
                        "source_key": f"{m_id}:ditch_clean",
                        "measure_id": m_id,
                        "category": "排水工程",
                        "name": f"{label}清淤疏通",
                        "unit": "m",
                        "calc_qty": str(L),
                        "formula_text": f"清淤长度 = {L}m",
                        "default_price": default_price("P51", "8.00"),
                        "default_remark": "人工清淤",
                        "price_code": "P51",
                    })
                else:
                    if shape == "trap":
                        side = (Decimal(1) + slope * slope).sqrt()
                        lining = r2(b * tb + 2 * t * h * side + 2 * t * tb)
                        top_w = b + 2 * slope * h + 2 * t
                        exc_per_m = r2(((b + 2 * t) + top_w) / 2 * (h + tb))
                        sec_desc = f"底宽{b}×深{h}，边坡1:{slope}，壁厚{t}、底厚{tb}"
                        lining_expr = f"[{b}×{tb}+2×{t}×{h}×√(1+{slope}²)+2×{t}×{tb}]"
                    else:
                        outer_w = b + 2 * t
                        outer_h = h + tb
                        lining = r2(outer_w * outer_h - b * h)
                        exc_per_m = r2(outer_w * outer_h)
                        sec_desc = f"净宽{b}×净深{h}，壁厚{t}、底厚{tb}"
                        lining_expr = f"[({b}+2×{t})×({h}+{tb})−{b}×{h}]"
                    if cfg.get("include_excavation", True):
                        ev = r2(L * exc_per_m)
                        derived.append({
                            "source_key": f"{m_id}:ditch_exc",
                            "measure_id": m_id,
                            "category": "排水工程",
                            "name": f"{label}开挖及清运",
                            "unit": "m³",
                            "calc_qty": str(ev),
                            "formula_text": f"{L} × {exc_per_m} = {ev}m³",
                            "default_price": default_price("P45", "30.00"),
                            "default_remark": f"{L}×{exc_per_m}m³/m；按实际收方",
                            "price_code": "P45",
                        })
                    if shape == "u":
                        derived.append({
                            "source_key": f"{m_id}:ditch_body",
                            "measure_id": m_id,
                            "category": "排水工程",
                            "name": f"U型预制混凝土{label}（{b}×{h}）",
                            "unit": "m",
                            "calc_qty": str(L),
                            "formula_text": f"{label}长度 = {L}m",
                            "default_price": default_price("P48", "180.00"),
                            "default_remark": "含垫层及安装",
                            "price_code": "P48",
                        })
                    else:
                        bv = r2(L * lining)
                        mat = "C20混凝土" if dtype["price_code"] == "P46" else "M7.5浆砌片石"
                        derived.append({
                            "source_key": f"{m_id}:ditch_body",
                            "measure_id": m_id,
                            "category": "排水工程",
                            "name": f"{mat}{label}（{'梯形' if shape == 'trap' else '矩形'}）",
                            "unit": "m³",
                            "calc_qty": str(bv),
                            "formula_text": f"{L} × {lining_expr} = {L} × {lining} = {bv}m³",
                            "default_price": default_price(dtype["price_code"], "480.00"),
                            "default_remark": f"{sec_desc}；{lining}m³/m",
                            "price_code": dtype["price_code"],
                        })
                        summary["formula_notes"].append(f"{label}{L}×{lining}={bv}m³")
                    if cfg.get("include_cover"):
                        cl = r2(to_decimal(cfg.get("cover_length_m", str(L))))
                        if cl > 0:
                            derived.append({
                                "source_key": f"{m_id}:ditch_cover",
                                "measure_id": m_id,
                                "category": "排水工程",
                                "name": f"{label}C25钢筋混凝土盖板",
                                "unit": "m",
                                "calc_qty": str(cl),
                                "formula_text": f"盖板长度 = {cl}m",
                                "default_price": default_price("P49", "160.00"),
                                "default_remark": "预制安装",
                                "price_code": "P49",
                            })
                if cfg.get("include_clean") and shape != "clean":
                    cln = r2(to_decimal(cfg.get("clean_length_m", "0")))
                    if cln > 0:
                        derived.append({
                            "source_key": f"{m_id}:ditch_clean",
                            "measure_id": m_id,
                            "category": "排水工程",
                            "name": f"既有{label}清淤疏通",
                            "unit": "m",
                            "calc_qty": str(cln),
                            "formula_text": f"清淤长度 = {cln}m",
                            "default_price": default_price("P51", "8.00"),
                            "default_remark": "人工清淤",
                            "price_code": "P51",
                        })

        # 5c. 标准清单项（V2.0 新增：从标准库勾选，按 数量 / 长 / 长×宽 / 长×宽×厚 计量）
        elif m_type == "std_items":
            for row in cfg.get("rows") or []:
                code = row.get("code")
                info = PRICE_BY_CODE.get(code)
                if not info:
                    continue
                dims = [to_decimal(row.get(k)) for k in ("l", "w", "h")]
                used = [d for d in dims if d > 0]
                if row.get("mode") == "dims" and used:
                    qty = Decimal(1)
                    for d in used:
                        qty *= d
                    qty = r2(qty)
                    formula = " × ".join(str(d) for d in used) + f" = {qty}{info['unit']}"
                else:
                    qty = r2(to_decimal(row.get("qty")))
                    formula = f"数量 = {qty}{info['unit']}"
                if qty <= 0:
                    continue
                rid = row.get("rid") or code
                derived.append({
                    "source_key": f"{m_id}:std:{rid}",
                    "measure_id": m_id,
                    "category": info["category"],
                    "name": row.get("name") or info["name"],
                    "unit": info["unit"],
                    "calc_qty": str(qty),
                    "formula_text": formula,
                    "default_price": info["price"],
                    "default_remark": row.get("note") or "按实际收方",
                    "price_code": code,
                })

        # 6. 边坡滑坡/危岩应急抢险（V1.2新增）
        elif m_type == "emergency_slope":
            exc_shifts = r2(to_decimal(cfg.get("excavator_shifts")))
            labor_days = r2(to_decimal(cfg.get("labor_days")))
            earth_vol = r2(to_decimal(cfg.get("earth_vol_m3")))
            haul_dist = to_decimal(cfg.get("haul_distance_km", "1"))
            mob_fee = to_decimal(cfg.get("mobilization_fee"))
            traffic_fee = to_decimal(cfg.get("traffic_fee"))

            if exc_shifts > 0:
                derived.append({
                    "source_key": f"{m_id}:em_excavator",
                    "measure_id": m_id,
                    "category": "应急排危",
                    "name": "215挖机坡面排危",
                    "unit": "台班/日",
                    "calc_qty": str(exc_shifts),
                    "formula_text": f"机械排危 = {exc_shifts}台班",
                    "default_price": "2080.00",
                    "default_remark": "按现场台班签证",
                    "price_code": "P18",
                })
            if labor_days > 0:
                derived.append({
                    "source_key": f"{m_id}:em_labor",
                    "measure_id": m_id,
                    "category": "应急排危",
                    "name": "人工排危",
                    "unit": "工日",
                    "calc_qty": str(labor_days),
                    "formula_text": f"人工排危 = {labor_days}工日",
                    "default_price": "500.00",
                    "default_remark": "按现场实记工日",
                    "price_code": "P19",
                })
            if earth_vol > 0:
                derived.append({
                    "source_key": f"{m_id}:em_earth",
                    "measure_id": m_id,
                    "category": "应急排危",
                    "name": "挖土石方（含外运1km）",
                    "unit": "m³",
                    "calc_qty": str(earth_vol),
                    "formula_text": f"土石方量 = {earth_vol}m³",
                    "default_price": "18.00",
                    "default_remark": "不含弃渣费",
                    "price_code": "P20",
                })
                extra_km = haul_dist - Decimal("1")
                if extra_km > 0:
                    extra_vol_km = r2(earth_vol * extra_km)
                    derived.append({
                        "source_key": f"{m_id}:em_overhaul",
                        "measure_id": m_id,
                        "category": "应急排危",
                        "name": f"外运土石方超运距（超出1km部分，增运{extra_km}km）",
                        "unit": "m³·km",
                        "calc_qty": str(extra_vol_km),
                        "formula_text": f"{earth_vol}m³ × ({haul_dist}-1)km = {extra_vol_km}m³·km",
                        "default_price": "3.00",
                        "default_remark": f"总运距{haul_dist}km；首公里已含；3元/m³/km",
                        "price_code": "P21",
                    })
            if traffic_fee > 0:
                derived.append({
                    "source_key": f"{m_id}:em_traffic",
                    "measure_id": m_id,
                    "category": "应急排危",
                    "name": "交通组织及施工措施费",
                    "unit": "项",
                    "calc_qty": "1.00",
                    "formula_text": "按项计取",
                    "default_price": str(r2(traffic_fee)),
                    "default_remark": "临时围挡、警示标志及现场转运",
                    "price_code": "P22",
                })
            if mob_fee > 0:
                derived.append({
                    "source_key": f"{m_id}:em_mob",
                    "measure_id": m_id,
                    "category": "应急排危",
                    "name": "机械进出场费",
                    "unit": "项",
                    "calc_qty": "1.00",
                    "formula_text": "按项计取",
                    "default_price": str(r2(mob_fee)),
                    "default_remark": "挖机拖车进出场",
                    "price_code": "P22",
                })

    summary["concrete_total_length_m"] = str(r2(c_len))
    summary["concrete_total_area_m2"] = str(r2(c_area))
    summary["concrete_demo_vol_m3"] = str(r2(c_demo))
    summary["concrete_new_vol_m3"] = str(r2(c_new))
    summary["asphalt_total_area_m2"] = str(r2(a_area))
    summary["asphalt_base_vol_m3"] = str(r2(a_base))
    summary["asphalt_exc_vol_m3"] = str(r2(a_exc))
    summary["wall_total_length_m"] = str(r2(w_len))
    summary["wall_total_vol_m3"] = str(r2(w_vol))
    summary["trench_total_vol_m3"] = str(r2(t_vol))
    summary["riprap_total_vol_m3"] = str(r2(r_vol))
    summary["guardrail_new_m"] = str(r2(g_new))
    summary["guardrail_restore_m"] = str(r2(g_res))

    return derived, summary, warnings


def sync_and_calculate(project_data: dict[str, Any], price_map: dict[str, str] | None = None) -> dict[str, Any]:
    """Synchronize MeasureItems -> CostItems (preserving user manual prices/overrides) and calculate exact totals."""
    measures = project_data.get("measures") or []
    existing_costs = project_data.get("cost_items") or []
    fee_config = project_data.get("fee_config") or {}

    derived_specs, measure_summary, warnings = _build_derived_cost_items(measures)

    existing_by_key = {
        c["source_key"]: c for c in existing_costs if c.get("source_key")
    }
    custom_items = [c for c in existing_costs if not c.get("source_key")]

    synced_items: list[dict[str, Any]] = []
    sort_idx = 1

    for spec in derived_specs:
        key = spec["source_key"]
        prev = existing_by_key.get(key)
        if prev:
            item = dict(prev)
            # Update formula & calculated qty; preserve manual qty override if set
            item["measure_id"] = spec["measure_id"]
            item["category"] = spec["category"]
            item["calc_qty"] = spec["calc_qty"]
            item["formula_text"] = spec["formula_text"]
            old_code = prev.get("price_code")
            new_code = spec.get("price_code")
            item["price_code"] = new_code
            if old_code and new_code and old_code != new_code:
                # V2.0：规格/类型变更（如 D1000→D600、波形护栏→防撞墙），清单项随之换为新规格单价和单位；
                # 用户锁定的单价不动。
                item["unit"] = spec["unit"]
                if not item.get("price_locked"):
                    lib_price = (price_map or {}).get(new_code)
                    item["unit_price"] = str(lib_price) if lib_price not in (None, "") else spec["default_price"]
                    item["price_source"] = "本地综合价库"
                if not item.get("name_locked"):
                    item["name"] = spec["name"]
            item.setdefault("unit", spec["unit"])
            item.setdefault("is_manual_qty", False)
            item.setdefault("manual_qty", spec["calc_qty"])
            item.setdefault("price_locked", False)
            item.setdefault("price_source", "本地综合价库")
            item.setdefault("is_lump_sum", False)
            item.setdefault("lump_sum_amount", "0.00")
            item.setdefault("enabled", True)
            if not item.get("name_locked") or not item.get("name"):
                item["name"] = spec["name"]
            if not item.get("remark_locked") or "remark" not in item:
                item["remark"] = spec["default_remark"]
            # Preserve unit_price (especially if price_locked)
            if item.get("unit_price") is None or item.get("unit_price") == "":
                item["unit_price"] = spec["default_price"]
        else:
            # V2.0：新生成的清单项优先采用本地单价库（含导入的最新价），否则用内置默认价
            lib_price = (price_map or {}).get(spec.get("price_code") or "")
            if lib_price not in (None, ""):
                spec = dict(spec, default_price=str(lib_price))
            item = {
                "id": f"ci_{key.replace(':', '_')}",
                "source_key": key,
                "measure_id": spec["measure_id"],
                "category": spec["category"],
                "name": spec["name"],
                "name_locked": False,
                "unit": spec["unit"],
                "calc_qty": spec["calc_qty"],
                "is_manual_qty": False,
                "manual_qty": spec["calc_qty"],
                "formula_text": spec["formula_text"],
                "unit_price": spec["default_price"],
                "price_locked": False,
                "price_source": "本地综合价库",
                "is_lump_sum": False,
                "lump_sum_amount": "0.00",
                "enabled": True,
                "remark": spec["default_remark"],
                "remark_locked": False,
                "price_code": spec.get("price_code"),
                "sort_order": sort_idx,
            }
        sort_idx += 1
        synced_items.append(item)

    for c in custom_items:
        item = dict(c)
        if not item.get("id"):
            item["id"] = f"ci_custom_{sort_idx}"
        item.setdefault("category", "其他工程")
        item.setdefault("enabled", True)
        item.setdefault("is_manual_qty", True)
        item.setdefault("price_locked", True)
        item.setdefault("is_lump_sum", False)
        item.setdefault("formula_text", "自定义项目")
        sort_idx += 1
        synced_items.append(item)

    # Sort by existing sort_order while keeping stable order
    synced_items.sort(key=lambda x: x.get("sort_order", 9999))
    for i, item in enumerate(synced_items, 1):
        item["sort_order"] = i

    # Calculate each CostItem exact amount
    direct_total = Decimal("0.00")
    category_totals: dict[str, Decimal] = {}

    for item in synced_items:
        eff_qty = to_decimal(item["manual_qty"] if item.get("is_manual_qty") else item.get("calc_qty"))
        eff_qty = r2(eff_qty)
        up = r2(to_decimal(item.get("unit_price")))
        if item.get("is_lump_sum"):
            amt = r2(to_decimal(item.get("lump_sum_amount")))
        else:
            amt = r2(eff_qty * up)

        item["effective_qty"] = str(eff_qty)
        item["unit_price"] = str(up)
        item["amount"] = str(amt)

        if item.get("enabled", True):
            direct_total += amt
            cat = item.get("category") or "其他工程"
            category_totals[cat] = category_totals.get(cat, Decimal("0.00")) + amt

    direct_total = r2(direct_total)

    # 安全文明施工费及施工组织费
    org_enabled = bool(fee_config.get("org_fee_enabled", True))
    org_rate = to_decimal(fee_config.get("org_fee_rate", "3"))
    org_mode = fee_config.get("org_fee_mode", "rate")  # 'rate' or 'fixed'
    org_name = fee_config.get("org_fee_name") or "安全文明施工费及施工组织费"
    if org_enabled:
        if org_mode == "fixed":
            org_amount = r2(to_decimal(fee_config.get("org_fee_fixed", "0")))
        else:
            org_amount = r2(direct_total * org_rate / Decimal("100"))
    else:
        org_amount = Decimal("0.00")

    # 税金
    tax_enabled = bool(fee_config.get("tax_enabled", True))
    tax_rate = to_decimal(fee_config.get("tax_rate", "3"))
    tax_base_mode = fee_config.get("tax_base_mode", "direct_plus_org")  # or 'direct_only'
    tax_base = (direct_total + org_amount) if tax_base_mode == "direct_plus_org" else direct_total
    if tax_enabled:
        tax_amount = r2(tax_base * tax_rate / Decimal("100"))
    else:
        tax_amount = Decimal("0.00")

    grand_total = r2(direct_total + org_amount + tax_amount)

    # 包干控制（可选小额包干价）
    lump_override_enabled = bool(fee_config.get("lump_override_enabled", False))
    lump_override_amount = r2(to_decimal(fee_config.get("lump_override_amount", "0")))
    final_total = lump_override_amount if (lump_override_enabled and lump_override_amount > 0) else grand_total

    # 总价控制上限校验（只提醒，不擅自压价或删项）
    budget_cap = to_decimal(project_data.get("budget_cap", "0"))
    cap_exceeded = budget_cap > 0 and final_total > budget_cap
    cap_diff = r2(final_total - budget_cap) if cap_exceeded else Decimal("0.00")

    totals = {
        "direct_total": str(direct_total),
        "org_fee_enabled": org_enabled,
        "org_fee_name": org_name,
        "org_fee_rate": str(org_rate),
        "org_fee_amount": str(org_amount),
        "tax_enabled": tax_enabled,
        "tax_rate": str(tax_rate),
        "tax_base_mode": tax_base_mode,
        "tax_base": str(r2(tax_base)),
        "tax_amount": str(tax_amount),
        "grand_total": str(grand_total),
        "lump_override_enabled": lump_override_enabled,
        "final_total": str(final_total),
        "final_total_formatted": fmt_money(final_total),
        "final_total_wan": str(r2(final_total / Decimal("10000"))),
        "rmb_uppercase": rmb_uppercase(final_total),
        "category_totals": {k: str(r2(v)) for k, v in category_totals.items()},
        "budget_cap": str(r2(budget_cap)) if budget_cap > 0 else "",
        "cap_exceeded": cap_exceeded,
        "cap_diff": str(cap_diff),
    }

    # Deterministic fingerprint for staleness detection between project <-> report <-> agenda
    fp_payload = {
        "name": project_data.get("name", ""),
        "location": project_data.get("location", ""),
        "funding_source": project_data.get("funding_source", ""),
        "enabled_items": [
            (i["name"], i["unit"], i["effective_qty"], i["unit_price"], i["amount"])
            for i in synced_items if i.get("enabled", True)
        ],
        "final_total": totals["final_total"],
    }
    fingerprint = hashlib.sha256(
        json.dumps(fp_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]

    return {
        "cost_items": synced_items,
        "totals": totals,
        "measure_summary": measure_summary,
        "warnings": warnings,
        "data_fingerprint": fingerprint,
    }
