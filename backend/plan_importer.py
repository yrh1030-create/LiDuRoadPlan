"""V2.1 方案导入：把以前编好的整治方案 / 请示 / 报告（Word .docx 或 PDF）自动转换成编制项目。

识别内容：
- 标题 → 项目名称、文种（请示 / 报告）、主送单位；
- 正文 → 现状描述、请示正文（保留原有措辞，可一键恢复为软件自动正文）；
- 工程地点、资金来源；
- 预算清单表格（工程项目 / 单位 / 工程量 / 单价 / 金额）→ 预算清单项，
  安全文明施工费 / 组织费、税金 → 费用设置；
- 文档中的现场照片 → 项目照片。
施工合同（.docx/.pdf）→ 识别承包单位名称、地址、电话、信用代码、开户行、账号，存入“常用施工单位”。
"""

from __future__ import annotations

import difflib
import io
import re
from typing import Any

UNIT_ALIASES = {
    "m3": "m³", "M3": "m³", "立方米": "m³", "立方": "m³", "方": "m³", "m³": "m³",
    "m2": "㎡", "M2": "㎡", "平方米": "㎡", "平米": "㎡", "平方": "㎡", "㎡": "㎡", "m²": "㎡",
    "m": "m", "米": "m", "延米": "m", "km": "km", "公里": "km",
    "t": "t", "吨": "t", "kg": "kg",
    "项": "项", "处": "处", "个": "个", "座": "座", "根": "根", "块": "块", "套": "套", "台班": "台班",
    "工日": "工日", "小时": "小时", "台": "台", "次": "次", "株": "株", "棵": "棵",
}
FEE_ORG = re.compile(r"安全文明|组织费|组织措施|措施费")
FEE_TAX = re.compile(r"税金|税费|增值税|^税")
TOTAL_ROW = re.compile(r"合\s*计|小\s*计|总\s*计|总价合计|工程合计")
STOP_BODY = re.compile(r"^(妥否|特此|请领导|当否|以上请示|以上报告|附件[:：1１]|附件$|附：)")
DATE_LINE = re.compile(r"^\s*(\d{4}|[二〇○零一二三四五六七八九]{4})\s*年\s*\S{1,3}\s*月(\s*\S{1,3}\s*日)?\s*$")
NUM = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?")


# ---------------------------------------------------------------- text helpers
def _clean(t: str) -> str:
    return re.sub(r"[ \t　\xa0]+", " ", (t or "").replace("\r", "")).strip()


def norm_unit(u: str) -> str:
    u = (u or "").strip().replace(" ", "")
    if not u:
        return ""
    if u in UNIT_ALIASES:
        return UNIT_ALIASES[u]
    for k, v in UNIT_ALIASES.items():
        if u.lower() == k.lower():
            return v
    return u[:6]


def _num(text: str) -> float | None:
    m = NUM.search((text or "").replace("，", ","))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _unit_after_number(text: str) -> str:
    m = re.search(r"\d(?:[\d.,]*)\s*([a-zA-Z㎡³²一-龥]{1,3})", text or "")
    return norm_unit(m.group(1)) if m else ""


def _unit_after_yuan(text: str) -> str:
    m = re.search(r"元\s*/\s*([a-zA-Z㎡³²一-龥]{1,3})", text or "")
    return norm_unit(m.group(1)) if m else ""


# ---------------------------------------------------------------- extraction
def _dedupe_cells(cells: list[str]) -> list[str]:
    out: list[str] = []
    for c in cells:
        if out and c == out[-1] and c:
            continue  # merged cells repeat in python-docx
        out.append(c)
    return out


def extract_docx(data: bytes) -> dict[str, Any]:
    import docx
    from docx.oxml.ns import qn

    d = docx.Document(io.BytesIO(data))
    paras = [_clean(p.text) for p in d.paragraphs]
    paras = [p for p in paras if p]
    tables = []
    for tb in d.tables:
        rows = []
        for r in tb.rows:
            try:
                cells = [_clean(c.text.replace("\n", " ")) for c in r.cells]
            except Exception:
                continue
            rows.append(cells)
        tables.append(rows)
    images: list[tuple[str, bytes]] = []
    seen = set()
    for blip in d.element.body.iter(qn("a:blip")):
        rid = blip.get(qn("r:embed"))
        if not rid or rid in seen:
            continue
        seen.add(rid)
        part = d.part.related_parts.get(rid)
        if part is None or not getattr(part, "content_type", "").startswith("image/"):
            continue
        ext = "." + part.partname.split(".")[-1].lower()
        images.append((f"导入图片{len(images) + 1}{ext}", part.blob))
    return {"paragraphs": paras, "tables": tables, "images": images}


def _join_pdf_lines(lines: list[str]) -> list[str]:
    head = re.compile(r"^([一二三四五六七八九十]+、|（[一二三四五六七八九十]+）|\d+[.、．]|附件|图\s*\d)")
    out: list[str] = []
    for ln in lines:
        ln = _clean(ln)
        if not ln or re.fullmatch(r"[-—\s]*\d+[-—\s]*", ln):
            continue
        if out and not re.search(r"[。！？：:；;）)”」]$", out[-1]) and not head.match(ln) and len(out[-1]) > 18:
            out[-1] += ln
        else:
            out.append(ln)
    return out


def extract_pdf(data: bytes) -> dict[str, Any]:
    import pymupdf

    doc = pymupdf.open(stream=data, filetype="pdf")
    lines: list[str] = []
    tables: list[list[list[str]]] = []
    images: list[tuple[str, bytes]] = []
    seen = set()
    for page in doc:
        table_rects = []
        try:
            for t in page.find_tables().tables:
                rows = [[_clean((c or "").replace("\n", " ")) for c in row] for row in t.extract()]
                if rows:
                    tables.append(rows)
                    table_rects.append(pymupdf.Rect(t.bbox))
        except Exception:
            pass
        for b in page.get_text("blocks"):
            if len(b) > 6 and b[6] != 0:  # image block
                continue
            r = pymupdf.Rect(b[:4])
            if any(r.intersects(tr) for tr in table_rects):
                continue
            lines.extend(str(b[4]).split("\n"))
        for img in page.get_images(full=True):
            xref = img[0]
            if xref in seen or len(images) >= 12:
                continue
            seen.add(xref)
            try:
                info = doc.extract_image(xref)
            except Exception:
                continue
            if info and info.get("width", 0) >= 300 and info.get("height", 0) >= 200 and len(info.get("image", b"")) > 15000:
                ext = "." + (info.get("ext") or "jpg").replace("jpeg", "jpg")
                if ext not in (".jpg", ".png"):
                    continue
                images.append((f"导入图片{len(images) + 1}{ext}", info["image"]))
    text_len = sum(len(x) for x in lines)
    return {"paragraphs": _join_pdf_lines(lines), "tables": tables, "images": images, "scanned": text_len < 60}


# ---------------------------------------------------------------- budget tables
HEADER_KEYS = {
    "name": ("工程项目", "项目名称", "清单项目", "工程内容", "名称", "项目"),
    "unit": ("单位",),
    "qty": ("工程量", "数量", "设计工程量", "暂估工程量"),
    "price": ("单价", "综合单价"),
    "amount": ("金额", "总价", "合价", "小计", "费用"),
    "remark": ("备注", "计算式", "计算", "依据", "说明"),
}


def _map_header(row: list[str]) -> dict[str, int] | None:
    cols: dict[str, int] = {}
    for i, h in enumerate(row):
        h2 = h.replace(" ", "")
        if not h2:
            continue
        for key, words in HEADER_KEYS.items():
            if key in cols:
                continue
            if any(w in h2 for w in words):
                if key == "name" and ("单" in h2 or "量" in h2):
                    continue
                if key == "qty" and "验收" in h2:
                    continue
                cols[key] = i
                break
    if "name" in cols and ("price" in cols or "qty" in cols) and len(cols) >= 2:
        return cols
    return None


def parse_budget_tables(tables: list[list[list[str]]]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    fees: dict[str, Any] = {}
    stated_total = None
    found = []
    for rows in tables:
        for i, r in enumerate(rows[:3]):
            m = _map_header(r)
            if m:
                found.append((rows, i, m))
                break
    # 同一文件里既有“工程量表”又有“概算表”时，只取带单价的表，避免重复计入
    if any("price" in m for _, _, m in found):
        found = [f for f in found if "price" in f[2]]
    for rows, hdr_idx, cols in found:
        for r in rows[hdr_idx + 1:]:
            def cell(k):
                j = cols.get(k)
                return r[j] if j is not None and j < len(r) else ""

            name = cell("name")
            joined = " ".join(r)
            if not name or re.fullmatch(r"[\d.]+", name):
                # 合计行常把“合计”放在序号列
                if TOTAL_ROW.search(joined):
                    v = _num(cell("amount")) or max((x for x in (_num(c) for c in r) if x), default=None)
                    stated_total = v or stated_total
                continue
            if TOTAL_ROW.search(name):
                v = _num(cell("amount"))
                if v is None:
                    nums = [x for x in (_num(c) for c in r[1:]) if x]
                    v = max(nums) if nums else None
                stated_total = v or stated_total
                continue
            price_txt, qty_txt, amount_txt = cell("price"), cell("qty"), cell("amount")
            remark = cell("remark")
            amount = _num(amount_txt)
            if FEE_ORG.search(name):
                rate = re.search(r"(\d+(?:\.\d+)?)\s*%", f"{price_txt} {remark} {name}")
                fees["org"] = {"name": name, "rate": rate.group(1) if rate else None, "amount": amount}
                continue
            if FEE_TAX.search(name):
                rate = re.search(r"(\d+(?:\.\d+)?)\s*%", f"{name} {price_txt} {remark}")
                fees["tax"] = {"rate": rate.group(1) if rate else "3", "amount": amount,
                               "on_org": bool(re.search(r"合计|安全文明|组织费", remark))}
                continue
            unit = norm_unit(cell("unit")) or _unit_after_number(qty_txt) or _unit_after_yuan(price_txt) or _unit_after_yuan(name)
            qty = _num(qty_txt)
            price = _num(price_txt)
            if price is None and amount is not None and qty:
                price = round(amount / qty, 2)
            if qty is None and amount is not None and price:
                qty = round(amount / price, 2)
            if qty is None and price is None and amount is None:
                continue
            if qty is None:
                qty_missing = True
            else:
                qty_missing = False
            items.append({
                "name": re.sub(r"^\d+[.、．]\s*", "", name)[:80],
                "unit": unit or "项",
                "qty": qty if qty is not None else 1,
                "price": price,
                "amount": amount,
                "remark": remark[:120],
                "qty_missing": qty_missing,
            })
    return {"items": items, "fees": fees, "stated_total": stated_total}


# ---------------------------------------------------------------- document fields
def _find_title(paras: list[str]) -> tuple[int, str]:
    for i, p in enumerate(paras[:10]):
        if len(p) > 70 or p.endswith("。"):
            continue
        nxt = paras[i + 1] if i + 1 < len(paras) else ""
        if p.startswith("关于") and p.endswith("的") and nxt in ("请示", "报告", "申请"):
            return i + 1, p + nxt  # 标题被分成两行
        if p.startswith("关于") or re.search(r"(方案|请示|报告|申请)$", p) or ("合同" in p and len(p) < 50):
            return i, p
    return 0, paras[0] if paras else "导入的整治方案"


def title_to_name(title: str) -> tuple[str, str]:
    t = title.strip()
    doc_type = "请示" if "请示" in t else ("报告" if "报告" in t else "请示")
    t = re.sub(r"^关于(确定)?", "", t)
    t = re.sub(r"(的)?(请示|报告|申请报告|资金报告|事宜|申请)$", "", t)
    t = re.sub(r"方案（最终版）$|（最终版）$", "", t)
    t = re.sub(r"方案$", "", t).strip(" 　：:")
    return (t or "导入的整治项目")[:60], doc_type


PLACE_STOP = re.compile(r"(农村公路|乡村公路|公路|道路|路基|路面|边坡|滑坡|水毁|塌方|整治|应急|抢险|地质灾害|灾害|坍塌|垮塌|病害|危岩|高切坡|高斜坡|挡墙|漫水|排危|资金|工程|施工)")


def _find_location(text: str, name: str) -> str:
    m = re.search(r"(?:项目地点|工程地点|整治地点|施工地点)[:：][ \t]*([^，。,；;\n]{2,40})", text)
    if m:
        return m.group(1).strip().rstrip("。")
    n = re.sub(r"^(重庆市)?(涪陵区)?(李渡街道)?", "", name)
    n = re.sub(r"^\d{4}年", "", n)
    m = PLACE_STOP.search(n)
    place = n[: m.start()] if m else n
    place = place.strip("、及和与 ")
    # “百荣路路面”→“百荣路”（截断后保留道路名）
    return place if len(place) >= 2 else ""


def _find_funding(text: str, known: list[str]) -> str:
    def tidy(x: str) -> str:
        return re.sub(r"^(资金来源为|资金来源|拟使用|使用|拟从|从|为|由)", "", x.strip())[:30]

    m = re.search(r"资金来源[:：][ \t]*([^，。,；;\n]{2,30})", text)
    if m:
        return tidy(m.group(1))
    m = re.search(r"(?:拟从|从|使用|由)([一-龥0-9（）]{2,24}?资金)(?:中)?(?:列支|解决|安排|支出)", text)
    if m:
        return tidy(m.group(1))
    for k in sorted(known, key=len, reverse=True):
        if k and k in text:
            return k
    m = re.search(r"([一-龥0-9]{2,14}(?:应急|抢险|养护|水毁|灾害)[一-龥]{0,8}资金)", text)
    return tidy(m.group(1)) if m else ""


def _extract_body(paras: list[str], title_idx: int) -> tuple[str, list[str]]:
    recipient = ""
    start = title_idx + 1
    if (start < len(paras) and re.search(r"[:：]$", paras[start]) and len(paras[start]) <= 24
            and re.search(r"办事处|街道|政府|党工委|委员会|局|中心|领导|管委会|镇", paras[start])):
        recipient = paras[start].rstrip(":：")
        start += 1
    body: list[str] = []
    for p in paras[start:]:
        if STOP_BODY.match(p) or DATE_LINE.match(p):
            break
        if re.match(r"^图\s*\d", p) or re.match(r"^--- table", p):
            continue
        body.append(p)
    return recipient, body


def _match_price_code(name: str, unit: str, library: list[dict[str, Any]]) -> dict[str, Any] | None:
    best, best_r = None, 0.0
    for pr in library:
        if pr.get("price_type") != "comprehensive":
            continue
        r = difflib.SequenceMatcher(None, name, pr["name"]).ratio()
        if unit and norm_unit(pr.get("unit", "")) == unit:
            r += 0.08
        if r > best_r:
            best, best_r = pr, r
    return best if best_r >= 0.58 else None


# ---------------------------------------------------------------- contract
def parse_contract(paras: list[str], tables: list[list[list[str]]], owner_hint: str = "李渡") -> dict[str, Any]:
    lines = list(paras)
    for t in tables:
        for r in t:
            lines.extend(_dedupe_cells(r))
    text = "\n".join(lines)
    info: dict[str, str] = {}
    m = re.search(r"承包人[:：][ \t]*([^\n（(：:]{4,40}?(?:公司|合作社|厂|部|中心|队))", text)
    if m:
        info["contractor_name"] = m.group(1).strip()
    addrs = [a.strip() for a in re.findall(r"地址[:：][ \t]*([^\n]{4,60})", text)]
    for a in addrs:
        if owner_hint not in a and "致远路" not in a:
            info["contractor_address"] = a.split("  ")[0].strip()
            break
    phones = re.findall(r"(?:电话|联系电话)[:：][ \t]*([0-9\-－]{7,15})", text)
    for ph in phones:
        if not ph.startswith("023-7210"):
            info["contractor_phone"] = ph
            break
    m = re.search(r"\b([0-9A-Z]{18})\b", text)
    if m:
        info["contractor_credit_code"] = m.group(1)
    m = re.search(r"开户银行[:：][ \t]*([^\n]{4,40})", text)
    if m:
        info["contractor_bank"] = m.group(1).strip()
    m = re.search(r"(?:银行账号|账号)[:：][ \t]*([0-9 ]{8,30})", text)
    if m:
        info["contractor_account"] = m.group(1).replace(" ", "")
    m = re.search(r"工程名称[:：]\s*([^\n。]{4,60})", text)
    project = m.group(1).strip() if m else ""
    return {"contractor": info, "project_name": project}


# ---------------------------------------------------------------- main entry
def parse_plan_document(data: bytes, filename: str, price_library: list[dict[str, Any]] | None = None,
                        known_funding: list[str] | None = None) -> dict[str, Any]:
    fn = (filename or "").lower()
    if fn.endswith(".docx"):
        ext = extract_docx(data)
    elif fn.endswith(".pdf"):
        ext = extract_pdf(data)
    elif fn.endswith((".doc", ".wps")):
        return {"ok": False, "message": "暂不支持旧版 .doc/.wps 格式：请在 Word/WPS 中“另存为 .docx”后再导入。"}
    else:
        return {"ok": False, "message": "请选择 Word（.docx）或 PDF 格式的方案文件。"}

    paras, tables = ext["paragraphs"], ext["tables"]
    if not paras and not tables:
        return {"ok": False, "message": "文件中没有可识别的文字（可能是扫描件或图片版 PDF），请导入 Word 原稿。"}
    warnings: list[str] = []
    if ext.get("scanned"):
        warnings.append("该 PDF 文字很少，可能是扫描件，识别结果可能不完整，建议导入 Word 原稿。")

    title_idx, title = _find_title(paras)
    full_text = "\n".join(paras)

    if "合同" in title and ("发包人" in full_text or "承包人" in full_text):
        c = parse_contract(paras, tables)
        return {"ok": bool(c["contractor"].get("contractor_name")), "kind": "contract", "title": title,
                "contractor": c["contractor"], "project_name": c["project_name"],
                "message": "已识别施工合同中的承包单位信息。" if c["contractor"] else "未能识别合同中的承包单位信息。"}

    name, doc_type = title_to_name(title)
    recipient, body = _extract_body(paras, title_idx)
    budget = parse_budget_tables(tables)
    if not budget["items"] and not re.search(r"整治|抢险|方案|修复|维修|水毁|滑坡|塌方|排危|养护", title):
        return {"ok": False, "message": f"“{title[:30]}”看起来不是整治方案/请示/报告，未导入。"}
    lib = price_library or []
    items = []
    for it in budget["items"]:
        match = _match_price_code(it["name"], it["unit"], lib)
        if it["price"] is None:
            if match:
                it["price"] = float(match["price"])
                warnings.append(f"“{it['name']}”原文没有单价，已按单价库 {match['code']} 暂取 {match['price']} 元/{match['unit']}。")
            else:
                it["price"] = 0.0
                warnings.append(f"“{it['name']}”原文没有单价，请手工补充。")
        it["price_code"] = match["code"] if match else None
        if it.get("qty_missing"):
            warnings.append(f"“{it['name']}”原文没有工程量，已暂按 1{it['unit']} 填入，请修改。")
        items.append(it)
    if not items:
        warnings.append("没有在文件中找到预算清单表格（需含“项目名称/工程项目、单价或工程量”等列），请手工录入清单。")

    is_formal = bool(recipient)  # 有主送单位 → 请示/报告公文
    intro = [p for p in body if not re.match(r"^[一二三四五六七八九十]+、", p)]
    problem = (body[0] if body else "")[:800]
    if not is_formal:
        # 方案类文档：取第一个“一、”之前的导语作为现状描述
        pre = []
        for p in body:
            if re.match(r"^[一二三四五六七八九十]+、", p):
                break
            pre.append(p)
        problem = "".join(pre)[:800] or problem
    return {
        "ok": True,
        "kind": "plan",
        "title": title,
        "name": name,
        "doc_type": doc_type,
        "recipient": recipient,
        "location": _find_location(full_text, name),
        "funding_source": _find_funding(full_text, known_funding or []),
        "problem_desc": problem,
        "report_paragraphs": body[:40] if is_formal else [],
        "intro": intro[:6],
        "items": items,
        "fees": budget["fees"],
        "stated_total": budget["stated_total"],
        "images": ext["images"][:12],
        "warnings": warnings,
    }


def build_project_payload(parsed: dict[str, Any]) -> dict[str, Any]:
    """Turn a parsed plan into create_project / save_full_project fields."""
    import uuid

    batch = uuid.uuid4().hex[:8]
    cost_items = []
    for i, it in enumerate(parsed["items"], 1):
        qty = it["qty"] if it["qty"] is not None else 1
        cost_items.append({
            "id": f"ci_imp_{batch}_{i}",
            "category": "导入清单",
            "name": it["name"],
            "name_locked": True,
            "unit": it["unit"],
            "calc_qty": f"{qty:.2f}",
            "is_manual_qty": True,
            "manual_qty": f"{qty:.2f}",
            "formula_text": "导入原方案工程量",
            "unit_price": f"{(it['price'] or 0):.2f}",
            "price_locked": True,
            "price_source": "导入原方案单价",
            "is_lump_sum": False,
            "lump_sum_amount": "0.00",
            "enabled": True,
            "remark": it.get("remark") or "",
            "remark_locked": True,
            "price_code": it.get("price_code"),
            "sort_order": i,
        })
    fees = parsed.get("fees") or {}
    fee_config: dict[str, Any] = {
        "org_fee_enabled": "org" in fees,
        "org_fee_name": (fees.get("org") or {}).get("name") or "安全文明施工费及施工组织费",
        "org_fee_rate": (fees.get("org") or {}).get("rate") or "3",
        "org_fee_mode": "rate",
        "tax_enabled": "tax" in fees,
        "tax_rate": (fees.get("tax") or {}).get("rate") or "3",
        "tax_base_mode": "direct_plus_org" if (fees.get("tax") or {}).get("on_org", True) else "direct_only",
    }
    org = fees.get("org") or {}
    if org and not org.get("rate") and org.get("amount"):
        fee_config["org_fee_mode"] = "fixed"
        fee_config["org_fee_fixed"] = f"{org['amount']:.2f}"
    payload = {
        "name": parsed["name"],
        "location": parsed.get("location") or "",
        "doc_type": parsed.get("doc_type") or "请示",
        "funding_source": parsed.get("funding_source") or "",
        "problem_desc": parsed.get("problem_desc") or "",
        "scenario": "blank",
        "measures": [],
        "cost_items": cost_items,
    }
    return {"payload": payload, "fee_config": fee_config,
            "report_draft": {"paragraphs": parsed["report_paragraphs"], "source": "imported"} if parsed.get("report_paragraphs") else {},
            "recipient": parsed.get("recipient") or ""}
