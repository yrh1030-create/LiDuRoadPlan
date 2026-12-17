"""DeepSeek OpenAI-compatible API client (Vision + Text) with strict offline degradation.

Rules enforced:
- Base URL defaults to https://api.deepseek.com; model defaults to deepseek-flash (configurable).
- API Key is read from Windows DPAPI SecretStore and never logged or written to Word/DB.
- Photo vision analysis returns structured JSON draft only; never fabricates lengths, widths, heights, prices, or totals.
- Any network/auth/timeout error degrades cleanly with clear Chinese user messaging.
"""

from __future__ import annotations

import base64
import io
import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps


class DeepSeekError(RuntimeError):
    """Structured error raised when DeepSeek API is unavailable or misconfigured."""


class DeepSeekClient:
    def __init__(self, api_key: str, base_url: str = "https://api.deepseek.com", model: str = "deepseek-flash"):
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or "https://api.deepseek.com").rstrip("/")
        self.model = (model or "deepseek-flash").strip()

    def _require_key(self) -> None:
        if not self.api_key:
            raise DeepSeekError("AI 功能暂不可用：尚未配置 DeepSeek API Key。请在【设置】中填写后重试（离线算钱和生成 Word 不受影响）。")

    def _request(self, path: str, payload: dict[str, Any] | None = None, timeout: int = 45) -> dict[str, Any]:
        self._require_key()
        url = f"{self.base_url}{path}"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "LiDuRoadPlan/2.0",
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            if e.code == 401:
                raise DeepSeekError("AI 功能不可用：DeepSeek API Key 无效或已过期（HTTP 401）。本地计算和 Word 导出仍正常可用。")
            if e.code == 402:
                raise DeepSeekError("AI 功能不可用：DeepSeek 账户余额不足（HTTP 402）。")
            if e.code == 404:
                raise DeepSeekError(f"AI 功能不可用：模型 {self.model} 或接口路径不存在（HTTP 404），请在设置中核对可用模型名称。")
            raise DeepSeekError(f"AI 接口返回错误（HTTP {e.code}）：{body or e.reason}")
        except urllib.error.URLError as e:
            raise DeepSeekError(f"AI 功能不可用：网络连接失败或已离线（{e.reason}）。您仍可人工填写文字、计算工程量并导出 Word。")
        except TimeoutError:
            raise DeepSeekError("AI 功能不可用：请求超时。您仍可离线完成工程量计算和 Word 文档导出。")
        except Exception as e:
            raise DeepSeekError(f"AI 调用异常：{e}")

    def list_models(self) -> list[str]:
        res = self._request("/models", payload=None, timeout=15)
        items = res.get("data") or []
        return [m.get("id", "") for m in items if m.get("id")]

    def test_connection(self) -> dict[str, Any]:
        models = self.list_models()
        return {
            "ok": True,
            "base_url": self.base_url,
            "configured_model": self.model,
            "model_available": (self.model in models) if models else True,
            "available_models": models[:20],
            "message": f"连接成功！共查询到 {len(models)} 个可用模型。",
        }

    def _encode_image_data_url(self, photo_path: Path, rotation: int = 0) -> str:
        with Image.open(photo_path) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            if rotation:
                img = img.rotate(-int(rotation), expand=True)
            img.thumbnail((1280, 1280))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=82)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return f"data:image/jpeg;base64,{b64}"

    def analyze_photos(self, photos: list[dict[str, Any]], project_name: str, location: str) -> dict[str, Any]:
        """Send user-selected photos to DeepSeek Vision model and return structured disease draft JSON."""
        if not photos:
            raise DeepSeekError("请先勾选至少一张现场照片后再点击【识别照片病害】。")
        content_parts: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": (
                    "你是重庆市涪陵区李渡街道农村公路整治办文辅助助手。"
                    f"当前项目：{project_name}，位置：{location or '待补充'}。\n"
                    "请仅根据提供的现场照片描述肉眼可见的道路或路基边坡病害（如路面破碎、纵横向裂缝、坑槽积水、临空侧路肩坍塌、临水冲刷等）。\n"
                    "严格禁止：禁止估算或编造任何长度、宽度、高度、厚度、工程量、单价或预算金额；禁止把路外坍塌说成已完成勘察设计；禁止擅自新增预算项目。\n"
                    "请严格返回纯 JSON 对象（不要使用 markdown 代码块以外的多余说明），格式如下：\n"
                    "{\n"
                    '  "photo_findings": [{"photo_id": "...", "description": "简短图注建议", "confidence_level": "suggestion"}],\n'
                    '  "suggested_problem_text": "80-160字面向领导的简洁病害现状描述草稿",\n'
                    '  "suggested_measures": ["路面整治（待用户确认）"],\n'
                    '  "unverified_facts": ["实际整治长度与宽度", "基础持力层条件"]\n'
                    "}"
                ),
            }
        ]
        for p in photos[:6]:
            path = Path(p["stored_path"])
            if not path.exists():
                continue
            content_parts.append({"type": "text", "text": f"照片ID: {p['id']}，当前说明: {p.get('caption') or '无'}"})
            content_parts.append({
                "type": "image_url",
                "image_url": {"url": self._encode_image_data_url(path, p.get("rotation", 0))},
            })

        payload = {
            "model": self.model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": "你只输出严格合法的 JSON，绝不编造尺寸、工程量、单价或金额。"},
                {"role": "user", "content": content_parts},
            ],
        }
        res = self._request("/chat/completions", payload=payload, timeout=60)
        text = res["choices"][0]["message"]["content"]
        return self._extract_json(text, photos)

    def _extract_json(self, text: str, photos: list[dict[str, Any]]) -> dict[str, Any]:
        match = re.search(r"\{[\s\S]*\}", text)
        if match:
            try:
                parsed = json.loads(match.group(0))
                if isinstance(parsed, dict):
                    parsed.setdefault("photo_findings", [])
                    parsed.setdefault("suggested_problem_text", "")
                    parsed.setdefault("suggested_measures", [])
                    parsed.setdefault("unverified_facts", ["实际施工尺寸", "基础持力层条件"])
                    return parsed
            except json.JSONDecodeError:
                pass
        return {
            "photo_findings": [
                {"photo_id": p["id"], "description": p.get("caption") or "现场病害照片", "confidence_level": "suggestion"}
                for p in photos
            ],
            "suggested_problem_text": text.strip()[:400],
            "suggested_measures": ["待人工核定整治措施"],
            "unverified_facts": ["实际施工尺寸", "工程量及单价须以本地确定性计算为准"],
        }

    def polish_report_text(self, project: dict[str, Any], baseline_paragraphs: list[str]) -> dict[str, Any]:
        """Polish report narrative using confirmed project facts while strictly forbidding number changes."""
        totals = project.get("totals") or {}
        style = project.get("doc_style", "简洁领导版")
        prompt = (
            f"请将下面农村公路整治方案正文润色为【{style}】公文风格（重庆市涪陵区李渡街道办事处办文口径）。\n"
            "硬性约束：\n"
            f"1. 必须原样保留所有尺寸、工程量、概算金额（{totals.get('final_total_formatted', '0.00')}元）和资金来源（{project.get('funding_source')}），严禁增删任何数字或重新计算。\n"
            "2. 严禁新增原草稿中未列出的工程项目（如泄水孔、围堰、护栏等）。\n"
            "3. 严禁把未实施项目写成已竣工验收。\n"
            "4. 简洁凝练、不堆砌防御性套话，控制在3~5个自然段内，直接输出润色后的正文段落（每段换行分隔）。\n\n"
            "原草稿：\n" + "\n".join(baseline_paragraphs)
        )
        payload = {
            "model": self.model,
            "temperature": 0.25,
            "messages": [
                {"role": "system", "content": "你是基层政府交通公文校核助手，严格忠实于给定数字和项目清单。"},
                {"role": "user", "content": prompt},
            ],
        }
        res = self._request("/chat/completions", payload=payload, timeout=45)
        out_text = res["choices"][0]["message"]["content"].strip()
        paras = [line.strip() for line in out_text.splitlines() if line.strip()]
        return {"paragraphs": paras, "raw_text": out_text}

    def draft_agenda_text(self, projects: list[dict[str, Any]], baseline: dict[str, str]) -> dict[str, str]:
        """Refine Party Committee Agenda sections (background, basics, suggestion) preserving exact figures."""
        prompt = (
            "请润色以下《涪陵区李渡街道党工委议题审批表》的三个栏目内容，使语言简洁庄重、适合党工委会议审议。\n"
            "硬性约束：\n"
            "1. 严格保留所有金额、工程量、资金来源与项目名称，不得修改任何数字。\n"
            "2. 不得生成任何审批意见、领导签字或已通过结论。\n"
            "3. 严格输出 JSON：{\"background\": \"...\", \"basics\": \"...\", \"suggestion\": \"...\"}\n\n"
            f"原内容：\n一、背景及过程：{baseline['background']}\n"
            f"二、基本情况：{baseline['basics']}\n"
            f"建议：{baseline['suggestion']}"
        )
        payload = {
            "model": self.model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": "只返回合法 JSON，忠实保留所有预算金额与工程数据。"},
                {"role": "user", "content": prompt},
            ],
        }
        res = self._request("/chat/completions", payload=payload, timeout=45)
        text = res["choices"][0]["message"]["content"]
        match = re.search(r"\{[\s\S]*\}", text)
        if match:
            try:
                parsed = json.loads(match.group(0))
                return {
                    "background": str(parsed.get("background") or baseline["background"]),
                    "basics": str(parsed.get("basics") or baseline["basics"]),
                    "suggestion": str(parsed.get("suggestion") or baseline["suggestion"]),
                }
            except json.JSONDecodeError:
                pass
        return baseline
