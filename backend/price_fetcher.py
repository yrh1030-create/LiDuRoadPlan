"""重庆材料信息价：自动下载 + 文件导入解析（V2.0）。

原则：
- 只更新【材料信息价】（M 开头），不改施工综合单价，也不改项目中已手动锁定的单价；
- 解析结果先给用户预览，用户确认后才写入价库；
- 联网失败、网页结构变化或附件为扫描件时如实报告，绝不编造“最新价”；
- 自动下载失败时，可在浏览器中手动下载信息价 PDF / Excel，再用【导入信息价文件】完成同样的更新。
"""

from __future__ import annotations

import datetime
import html as html_lib
import io
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .standard_items import MATERIAL_PRICES

# 默认信息来源（可在【价格库与设置】中修改/追加，一行一个；可直接填写信息价附件下载地址）
DEFAULT_SOURCE_URLS = [
    "http://www.cqsgczjxx.org/",
    "http://cqzj.cqsgczjxx.org/",
    "https://jtj.cq.gov.cn/zwgk_240/zfxxgkml/gggs/tzgg/",
]

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
LINK_KEYWORDS = re.compile(r"信息价|材料价格|价格信息|造价信息|工程造价|材料.*价")
ATTACH_EXT = re.compile(r"\.(pdf|xlsx?|xls)(\?|$)", re.I)
MAX_DOWNLOAD = 40 * 1024 * 1024
NUM_RE = re.compile(r"^-?\d{1,6}(?:,\d{3})*(?:\.\d{1,4})?$")


# --------------------------------------------------------------------------- 网络
def _openers() -> list[tuple[str, urllib.request.OpenerDirector]]:
    """先走系统代理（与浏览器一致），失败再直连。"""
    return [
        ("系统代理", urllib.request.build_opener()),
        ("直连", urllib.request.build_opener(urllib.request.ProxyHandler({}))),
    ]


def _http_get(url: str, timeout: int) -> tuple[bytes, str, str]:
    last: Exception | None = None
    for label, opener in _openers():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
            with opener.open(req, timeout=timeout) as resp:
                data = resp.read(MAX_DOWNLOAD + 1)
                if len(data) > MAX_DOWNLOAD:
                    raise ValueError("文件过大（>40MB）")
                return data, resp.headers.get("Content-Type", ""), resp.geturl()
        except Exception as e:  # noqa: BLE001
            last = e
    raise last or OSError("无法访问")


def _decode_html(data: bytes, ctype: str) -> str:
    m = re.search(r"charset=([\w-]+)", ctype or "", re.I) or re.search(rb'charset=["\']?([\w-]+)', data[:3000], re.I)
    enc = (m.group(1).decode() if isinstance(m.group(1), bytes) else m.group(1)) if m else "utf-8"
    try:
        return data.decode(enc, errors="ignore")
    except LookupError:
        return data.decode("utf-8", errors="ignore")


def _period_score(text: str) -> tuple[int, int]:
    """从链接文字/URL 中估计期次先后，用于挑最新的一期。"""
    m = re.search(r"(20\d\d)\s*年\s*第?\s*(\d{1,2})\s*[期月]", text)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"(20\d\d)[-/._]?(0[1-9]|1[0-2])", text)
    if m:
        return int(m.group(1)), int(m.group(2))
    return 0, 0


def _find_links(page_html: str, base_url: str) -> list[dict[str, Any]]:
    links = []
    for m in re.finditer(r"<a\b[^>]*href\s*=\s*[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", page_html, re.I | re.S):
        href = html_lib.unescape(m.group(1)).strip()
        text = re.sub(r"<[^>]+>", "", m.group(2))
        text = html_lib.unescape(re.sub(r"\s+", " ", text)).strip()
        if href.lower().startswith(("javascript:", "mailto:")):
            continue
        url = urllib.parse.urljoin(base_url, href)
        is_attach = bool(ATTACH_EXT.search(url))
        if is_attach or LINK_KEYWORDS.search(text):
            links.append({"url": url, "text": text, "attach": is_attach, "score": _period_score(text + " " + url)})
    links.sort(key=lambda x: (x["score"], x["attach"]), reverse=True)
    return links


def _download_latest(source_url: str, timeout: int) -> dict[str, Any]:
    """从一个来源找到最新一期信息价附件并下载。返回 {data, filename, url, title}。"""
    data, ctype, final_url = _http_get(source_url, timeout)
    if ATTACH_EXT.search(final_url) or "pdf" in ctype or "excel" in ctype or "spreadsheet" in ctype:
        return {"data": data, "filename": final_url.rsplit("/", 1)[-1], "url": final_url, "title": ""}

    page = _decode_html(data, ctype)
    links = _find_links(page, final_url)
    attaches = [l for l in links if l["attach"] and (LINK_KEYWORDS.search(l["text"]) or l["score"][0])]
    if not attaches:
        # 再深入一层：进入最新一期信息价栏目/文章页找附件
        for art in [l for l in links if not l["attach"]][:6]:
            try:
                d2, c2, u2 = _http_get(art["url"], timeout)
            except Exception:  # noqa: BLE001
                continue
            if ATTACH_EXT.search(u2) or "pdf" in c2:
                return {"data": d2, "filename": u2.rsplit("/", 1)[-1], "url": u2, "title": art["text"]}
            sub = [l for l in _find_links(_decode_html(d2, c2), u2) if l["attach"]]
            if sub:
                attaches = [dict(s, text=s["text"] or art["text"]) for s in sub]
                break
    if not attaches:
        raise LookupError("页面已打开，但未找到信息价附件链接（网站结构可能已变化或需要登录）")
    best = attaches[0]
    d3, _c3, u3 = _http_get(best["url"], timeout)
    return {"data": d3, "filename": u3.rsplit("/", 1)[-1], "url": u3, "title": best["text"]}


# --------------------------------------------------------------------------- 解析
def _rows_from_pdf(data: bytes) -> tuple[list[tuple[list[str], bool]], str]:
    import pymupdf  # PyMuPDF

    rows: list[tuple[list[str], bool]] = []
    full_text = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for page in doc:
            text = page.get_text()
            full_text.append(text)
            fuling = "涪陵" in text
            words = page.get_text("words")  # x0,y0,x1,y1,word,block,line,wno
            if not words:
                continue
            words.sort(key=lambda w: (round(w[1] / 3), w[0]))
            lines: list[list[tuple]] = []
            for w in words:
                if lines and abs(lines[-1][0][1] - w[1]) < 3.5:
                    lines[-1].append(w)
                else:
                    lines.append([w])
            for ln in lines:
                ln.sort(key=lambda w: w[0])
                cells: list[str] = []
                last_x1 = None
                for w in ln:
                    if last_x1 is not None and w[0] - last_x1 > 6:
                        cells.append(w[4])
                    elif cells:
                        cells[-1] += w[4]
                    else:
                        cells.append(w[4])
                    last_x1 = w[2]
                rows.append((cells, fuling))
    return rows, "\n".join(full_text)


def _rows_from_excel(data: bytes, filename: str) -> tuple[list[tuple[list[str], bool]], str]:
    rows: list[tuple[list[str], bool]] = []
    texts: list[str] = []
    if filename.lower().endswith(".xls"):
        import xlrd

        book = xlrd.open_workbook(file_contents=data)
        sheets = [(sh.name, [[str(c).strip() for c in sh.row_values(r)] for r in range(sh.nrows)]) for sh in book.sheets()]
    else:
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sheets = [(ws.title, [["" if v is None else str(v).strip() for v in r] for r in ws.iter_rows(values_only=True)]) for ws in wb.worksheets]
    for name, sheet_rows in sheets:
        fuling = "涪陵" in name
        for r in sheet_rows:
            cells = [c for c in r if c != ""]
            if cells:
                rows.append((cells, fuling or any("涪陵" in c for c in cells)))
                texts.append(" ".join(cells))
    return rows, "\n".join(texts)


def _num(s: str) -> float | None:
    s = s.replace(",", "").replace("，", "").strip()
    if NUM_RE.match(s):
        try:
            return float(s)
        except ValueError:
            return None
    return None


def parse_price_document(data: bytes, filename: str, prefer_tax_inclusive: bool = True) -> dict[str, Any]:
    name = (filename or "").lower()
    if data[:4] == b"%PDF" or name.endswith(".pdf"):
        rows, full_text = _rows_from_pdf(data)
        kind = "PDF"
    elif name.endswith((".xlsx", ".xlsm", ".xls")) or data[:2] == b"PK" or data[:4] == b"\xd0\xcf\x11\xe0":
        if data[:4] == b"\xd0\xcf\x11\xe0" and not name.endswith(".xls"):
            filename = (filename or "file") + ".xls"
        rows, full_text = _rows_from_excel(data, filename or "file.xlsx")
        kind = "Excel"
    else:
        return {"ok": False, "message": "不支持的文件格式，请导入信息价 PDF 或 Excel（.xlsx/.xls）文件。", "candidates": []}

    period = ""
    m = re.search(r"(20\d\d)\s*年\s*第\s*(\d{1,2})\s*期", full_text) or re.search(r"(20\d\d)\s*年\s*(\d{1,2})\s*月", full_text)
    if m:
        period = f"{m.group(1)}年第{int(m.group(2))}期" if "期" in m.group(0) else f"{m.group(1)}年{int(m.group(2))}月"

    if len(full_text.strip()) < 50:
        return {"ok": False, "period": period, "candidates": [],
                "message": f"{kind} 中几乎没有可读取的文字，可能是扫描图片版，无法自动识别单价，请手工核对录入。"}

    # 表头中“含税价/除税价”的先后顺序：用“第几个价格数字”选列，避免空单元格导致列错位
    price_order: list[str] = []
    for cells, _ in rows[:400]:
        joined = "".join(cells)
        if ("含税" in joined or "除税" in joined) and ("单位" in joined or "价" in joined):
            for c in cells:
                if "不含税" in c or "除税" in c:
                    price_order.append("notax")
                elif "含税" in c:
                    price_order.append("tax")
            if price_order:
                break
    want = "tax" if prefer_tax_inclusive else "notax"
    want_k = price_order.index(want) if want in price_order else None
    tax_col = 0 if "tax" in price_order else None
    notax_col = 0 if "notax" in price_order else None

    compiled = [(m_item, [re.compile(p, re.I) for p in m_item["match"]]) for m_item in MATERIAL_PRICES]
    best: dict[str, dict[str, Any]] = {}
    for cells, fuling in rows:
        if len(cells) < 2:
            continue
        text_cells = [c for c in cells if _num(c) is None]
        label = " ".join(text_cells)
        if not label or len(label) > 120:
            continue
        for m_item, pats in compiled:
            if not any(p.search(label) for p in pats):
                continue
            unit_idx = None
            for i, c in enumerate(cells):
                if c in m_item["unit_alias"]:
                    unit_idx = i
                    break
            nums = [(i, _num(c)) for i, c in enumerate(cells) if _num(c) is not None]
            if unit_idx is not None:
                nums = [(i, v) for i, v in nums if i > unit_idx]
            nums = [(i, v) for i, v in nums if v and v > 0]
            if not nums:
                continue
            price = None
            if want_k is not None and len(nums) >= len(price_order):
                price = nums[want_k][1]
            if price is None:
                price = nums[0][1]
            unit_txt = cells[unit_idx] if unit_idx is not None else ""
            # 单位与价库不一致（如 t 与 m³）时只提示，不自动换算
            unit_ok = (not unit_txt) or unit_txt in (m_item["unit"], {"m3": "m³", "立方米": "m³", "吨": "t", "米": "m"}.get(unit_txt, unit_txt))
            cand = {
                "code": m_item["code"], "name": m_item["name"], "unit": m_item["unit"],
                "doc_unit": unit_txt, "unit_ok": bool(unit_ok), "new_price": f"{price:.2f}",
                "row_text": " | ".join(cells)[:160], "region_fuling": fuling,
            }
            prev = best.get(m_item["code"])
            # 优先：单位一致 > 涪陵区 > 先出现
            rank = (cand["unit_ok"], cand["region_fuling"])
            if prev is None or rank > (prev["unit_ok"], prev["region_fuling"]):
                best[m_item["code"]] = cand
            break

    cands = sorted(best.values(), key=lambda c: c["code"])
    col_desc = "含税价" if (prefer_tax_inclusive and tax_col is not None) else ("除税价" if notax_col is not None and not prefer_tax_inclusive else "表中第一个价格列")
    msg = (f"已从 {kind} 识别到 {len(cands)} 项材料信息价（{period or '期次未识别'}，取{col_desc}）。请核对后勾选应用。"
           if cands else f"已读取 {kind}，但没有找到与本地材料库对应的条目（名称/格式不匹配），请手工核对。")
    return {"ok": bool(cands), "period": period, "candidates": cands, "message": msg, "kind": kind}


# --------------------------------------------------------------------------- 对外入口
def fetch_public_material_prices(source_urls: list[str] | None = None, timeout: int = 12, tax_inclusive: bool = True) -> dict[str, Any]:
    checked_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    errors: list[str] = []
    for url in [u.strip() for u in (source_urls or DEFAULT_SOURCE_URLS) if u.strip()]:
        try:
            got = _download_latest(url, timeout)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{url}：{_friendly(e)}")
            continue
        parsed = parse_price_document(got["data"], got["filename"], tax_inclusive)
        parsed.update({
            "checked_at": checked_at, "source_url": got["url"], "source_title": got["title"],
            "status": "downloaded", "errors": errors,
        })
        if not parsed.get("period"):
            parsed["period"] = got["title"] or ""
        if parsed.get("ok"):
            parsed["message"] = f"已自动下载：{got['title'] or got['filename']}。" + parsed["message"]
            return parsed
        errors.append(f"{got['url']}：{parsed['message']}")
    return {
        "ok": False, "status": "offline_or_unreachable", "checked_at": checked_at, "candidates": [],
        "errors": errors,
        "message": (
            "未能自动获取最新信息价（网站无法访问、需要登录或页面结构已变化）。"
            "请在浏览器中打开重庆工程造价信息网下载最新一期信息价 PDF/Excel，再点【导入信息价文件】，"
            "软件会自动识别并更新材料价。本地价库未做任何改动。"
        ),
    }


def _friendly(e: Exception) -> str:
    s = str(e)
    if isinstance(e, (TimeoutError,)) or "timed out" in s:
        return "连接超时"
    if isinstance(e, urllib.error.HTTPError):
        return f"网站返回错误 {e.code}"
    if isinstance(e, urllib.error.URLError):
        return f"无法连接（{getattr(e, 'reason', s)}）"
    return s[:120]
