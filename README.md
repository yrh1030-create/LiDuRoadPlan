# 李渡街道农村公路整治方案智能编制系统（LiDu RoadPlan）V2.1

开发者：misslsf

面向街道/乡镇农村公路整治的 Windows 桌面软件：录入现场照片和施工尺寸 → 自动计算工程量与概算 → 一键生成请示/报告（含横版预算清单）、党工委议题审批表、施工合同、现场收方记录单、工程验收单。

## 主要功能

- **工程量自动计算**：水泥/沥青路面、水稳基层、挡墙（TYS3-6 通用图断面）、护栏、圆管涵与沉砂井、边沟/排水沟、常用清单项（标准库 87 项）。
- **单价库**：施工综合单价与材料信息价分开管理；可导入重庆工程造价信息（PDF/Excel），先预览、再确认更新。
- **Word 排版页**：请示/报告按公文格式预览，正文可直接修改，右键插入/删除段落、刷新正文、导出 Word。
- **导入旧方案**：把以前的方案/请示/报告（.docx 或文字版 PDF）自动转换成项目（名称、文种、地点、资金来源、预算清单、照片）；导入施工合同可记住施工单位信息。
- **配套文书**：施工合同（含双方地址、电话、账户）、现场收方记录单、工程验收单，与预算同源。
- **数据安全**：数据保存在本机 `%LOCALAPPDATA%\LiDuRoadPlan`，覆盖安装和新版本首次启动前都会自动备份数据库。

## 开发运行

```powershell
pip install python-docx pillow pywebview pymupdf openpyxl xlrd psutil
python desktop_app.py            # 内置窗口（WebView2）
python desktop_app.py --browser  # 改用 Edge 应用窗口
```

## 测试

```powershell
python -m unittest discover -s tests
python -m unittest test_v2
```

## 打包安装程序

需要 PyInstaller 和 Inno Setup 6：

```powershell
python build_exe.py
```

生成 `installer_output\李渡路政整治编制系统_安装包_v2.1.0.exe`。
