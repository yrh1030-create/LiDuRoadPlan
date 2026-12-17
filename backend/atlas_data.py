"""Built-in TYS3-6 retaining wall atlas library, 2026 LiDu price library, and presets."""

from __future__ import annotations

WALL_SECTIONS = [
    {
        "code": "TYS3-6-3M",
        "atlas": "TYS3-6",
        "category": "官方通用图",
        "wall_type": "衡重式路肩墙",
        "height_m": 3.0,
        "volume_per_m": "3.59",
        "base_width_m": "1.356",
        "top_width_m": "0.50",
        "diagram_file": "tys3_6_drainage.png",
        "is_official": True,
        "needs_structural_check": False,
        "note": "《重庆市小交通量农村公路设计通用图》（涪陵交通发〔2025〕214号）TYS3-6 核定参数。",
    },
    {
        "code": "TYS3-6-6M",
        "atlas": "TYS3-6",
        "category": "官方通用图",
        "wall_type": "衡重式路肩墙",
        "height_m": 6.0,
        "volume_per_m": "11.05",
        "base_width_m": "2.13",
        "top_width_m": "0.50",
        "diagram_file": "tys3_6_drainage.png",
        "is_official": True,
        "needs_structural_check": True,
        "note": "《重庆市小交通量农村公路设计通用图》TYS3-6 6m高断面核定参数；临空外侧高挡墙实施前须核查基础持力层及地基承载力。",
    },
    {
        "code": "TYS3-6-2M-EST",
        "atlas": "TYS3-6参考",
        "category": "方案暂估",
        "wall_type": "重力式路肩墙（2m暂估）",
        "height_m": 2.0,
        "volume_per_m": "1.60",
        "base_width_m": "1.10",
        "top_width_m": "0.50",
        "diagram_file": "hanlong_2m_section.png",
        "is_official": False,
        "needs_structural_check": False,
        "note": "通用图未单列2m墙高断面，参照韩龙村3组方案按墙顶0.50m、墙底1.10m暂估1.60m³/m，施工前结合持力层复核。",
    },
    {
        "code": "REF-BAL-4M",
        "atlas": "衡重式参考表",
        "category": "通用参考表",
        "wall_type": "衡重式挡土墙（4m参考）",
        "height_m": 4.0,
        "volume_per_m": "4.70",
        "base_width_m": "1.22",
        "top_width_m": "0.50",
        "diagram_file": "wall_typical_ref.png",
        "is_official": False,
        "needs_structural_check": False,
        "note": "参照2026归档衡重式挡墙尺寸对照表（基底最大应力260kPa），仅作方案估算参考，非TYS3-6单列断面。",
    },
    {
        "code": "REF-BAL-5M",
        "atlas": "衡重式参考表",
        "category": "通用参考表",
        "wall_type": "衡重式挡土墙（5m参考）",
        "height_m": 5.0,
        "volume_per_m": "7.23",
        "base_width_m": "1.62",
        "top_width_m": "0.50",
        "diagram_file": "wall_typical_ref.png",
        "is_official": False,
        "needs_structural_check": True,
        "note": "参照2026归档衡重式挡墙尺寸对照表（基底最大应力320kPa），施工前须复核地基承载力。",
    },
    {
        "code": "REF-BAL-7M",
        "atlas": "衡重式参考表",
        "category": "通用参考表",
        "wall_type": "衡重式挡土墙（7m参考）",
        "height_m": 7.0,
        "volume_per_m": "13.33",
        "base_width_m": "2.06",
        "top_width_m": "0.50",
        "diagram_file": "wall_typical_ref.png",
        "is_official": False,
        "needs_structural_check": True,
        "note": "参照2026归档衡重式挡墙尺寸对照表（基底最大应力420kPa），高挡墙须经专项复核。",
    },
    {
        "code": "REF-BAL-8M",
        "atlas": "衡重式参考表",
        "category": "通用参考表",
        "wall_type": "衡重式挡土墙（8m参考）",
        "height_m": 8.0,
        "volume_per_m": "16.67",
        "base_width_m": "2.27",
        "top_width_m": "0.50",
        "diagram_file": "wall_typical_ref.png",
        "is_official": False,
        "needs_structural_check": True,
        "note": "参照2026归档衡重式挡墙尺寸对照表（垭口村夏朝房方案对照，基底最大应力500kPa），须经专项设计复核。",
    },
    {
        "code": "CUSTOM",
        "atlas": "自定义断面",
        "category": "自定义",
        "wall_type": "自定义断面（手工输入每延米方量）",
        "height_m": 0.0,
        "volume_per_m": "0.00",
        "base_width_m": "1.50",
        "top_width_m": "0.50",
        "diagram_file": "wall_typical_ref.png",
        "is_official": False,
        "needs_structural_check": True,
        "note": "软件不对未录入墙高进行自动线性插值；请填写经确认的自定义每延米方量。",
    },
]

WALL_SECTION_MAP = {item["code"]: item for item in WALL_SECTIONS}

ATLAS_CONSTRUCTION_NOTES = [
    "依据：《重庆市小交通量农村公路设计通用图》（涪陵交通发〔2025〕214号转发）TYS3-6 及《公路路基设计规范》（JTG D30-2015）。",
    "基础埋深要求：挡墙基础必须置于稳定持力层上；硬质岩层最小埋深 ≥0.60m，软质岩层 ≥1.00m，土层 ≥1.00m。",
    "片石混凝土要求：片石掺入量不得大于20%，片石应洁净、无风化、无裂缝，强度等级不低于MU30，不得贴靠模板或集中堆叠。",
    "排水及伸缩缝：泄水孔采用Φ100mm PVC管，间距2~3m、外倾坡度2%~4%，最低一排高出墙前地面≥30cm，进水口设粗颗粒反滤层；每10~15m设一道2cm宽沉降伸缩缝（沥青麻絮填塞）。",
    "墙背回填要求：待墙身达到设计强度75%以上方可分层夯实透水性材料（砂砾/碎石），严禁重型机械贴墙强振冲击。",
]

# V2.0：综合单价库与材料信息价统一维护在 standard_items.py
from .standard_items import DEFAULT_PRICE_LIBRARY  # noqa: E402,F401

FUNDING_SOURCES = [
    "农村公路养护资金",
    "应急抢险资金",
    "自然灾害应急救助资金",
    "2026年中央自然灾害应急资金",
    "区级乡村公路水毁补助资金",
    "街道财政统筹资金",
]

DEFAULT_CONSTRUCTION_SNIPPETS = [
    "施工期间实行全封闭施工，提前设置施工公告、封闭设施及交通警示和绕行指示标志，待混凝土达到规定通车强度并经验收合格后开放交通。",
    "施工期间采取分段、半幅施工方式，设置明显警示标志、锥桶及临时围挡，安排专人交通疏导，完工验收合格后全面恢复通行。",
    "施工组织实行危险路段全封闭管理，先进行基础开挖及挡墙施工，再恢复路基和路面，待工程验收合格并达到通行条件后开放交通。",
]

SCENARIO_PRESETS = {
    "pavement_wall": {
        "label": "路面＋挡墙整治（常用）",
        "description": "水泥混凝土路面破除恢复 + TYS3-6 衡重式路肩挡墙 + 可选护栏/边沟",
    },
    "concrete_only": {
        "label": "仅水泥混凝土路面（支持多段）",
        "description": "破损水泥路面多段合并计算，不附带挡墙或排水杂项",
    },
    "asphalt_base": {
        "label": "沥青路面＋水稳基层",
        "description": "多段桩号按需配置30cm/25cm水稳基层与7cm AC-16沥青面层",
    },
    "wall_only": {
        "label": "仅挡墙整治",
        "description": "单编路肩/路堑/临水挡墙，可选基槽、换填、泄水孔",
    },
    "culvert_well": {
        "label": "圆管涵与沉砂井",
        "description": "D1000/φ30国标Ⅲ级钢筋砼圆管涵、矩形C30沉砂井及局部路面恢复",
    },
    "emergency_slope": {
        "label": "边坡滑坡/危岩应急抢险",
        "description": "挖机/人工排危、土石方含1km外运及超运距外运、机械进出场",
    },
    "ditch_drainage": {
        "label": "边沟/排水沟整治",
        "description": "矩形/梯形/U型边沟按断面自动算方量，含开挖、盖板、清淤疏通",
    },
    "pavement_drainage": {
        "label": "路面＋边沟＋管涵综合整治",
        "description": "水泥路面（可选水稳基层/级配碎石垫层）+ 边沟 + 圆管涵，水毁修复常用组合",
    },
    "pavement_repair": {
        "label": "路面养护修补（坑槽/裂缝/清理）",
        "description": "坑槽冷补、裂缝灌缝、路面清淤及沟渠疏通等小额养护",
    },
    "safety_facilities": {
        "label": "护栏与交通安全设施",
        "description": "波形护栏/防撞墙、示警桩、标志牌、减速带、标线、凸面镜",
    },
    "custom": {
        "label": "空白自定义项目",
        "description": "不预置任何工程项，由用户自由勾选添加",
    },
}
