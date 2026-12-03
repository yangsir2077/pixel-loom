# Pixel Loom · 像素织机 (0.8.1)

[English](README.en.md) · [更新记录](CHANGELOG.md) · [架构说明](docs/ARCHITECTURE.md) · [贡献者](CONTRIBUTORS.md)

Pixel Loom 是一套开箱即用的本地像素画创作引擎，包含三套共享同一核心模型的入口：
- **独立 CLI (`pixel-loom-cli`)**：无需后台窗口，直接对图片和 `.pixloom` 工程执行像素化、渲染、绘图、预览与导出。
- **无头优先 MCP (`pixel-loom-mcp`)**：仅 9 个核心工具，默认零弹窗直接运行；如果桌面编辑器正在运行，自动联动实时画布。
- **Tkinter 桌面编辑器 (`pixel-loom`)**：保留直观的多图层画布、时间轴动画、取色板、图片像素化与本地抠图预览。

## 安装与运行

需要 **Python 3.11+**（桌面模式需 Tk）。在 `project/` 目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

### 1. 独立 CLI 示例

```powershell
# 查看内置经典色板 / 生成色相偏移渐变
.\.venv\Scripts\python.exe -m pixel_workbench.cli palettes --name sweetie16
.\.venv\Scripts\python.exe -m pixel_workbench.cli palettes --ramp "#3978a8ff" --steps 5

# 高质量图转像素（自动网格检测 / 防杂边区域采样 / OKLab 量化 / Bayer 抖动 / 自动抠图）
.\.venv\Scripts\python.exe -m pixel_workbench.cli pixelize input.png sprite.png --width 48 --height 48 --palette sweetie16 --dither bayer4 --cleanup --scale 4

# 直接从 JSON 绘图指令出图（PNG / GIF / WebP / APNG / Godot 精灵表），并做质量体检与卡片预览
.\.venv\Scripts\python.exe -m pixel_workbench.cli render ops.json out.webp --width 32 --height 32 --palette pico8 --scale 8 --overwrite
.\.venv\Scripts\python.exe -m pixel_workbench.cli validate work.pixloom
.\.venv\Scripts\python.exe -m pixel_workbench.cli preview work.pixloom card.png --card --scale 8
.\.venv\Scripts\python.exe -m pixel_workbench.cli preview work.pixloom sheet.png --contact-sheet --backdrop dark
.\.venv\Scripts\python.exe -m pixel_workbench.cli setup --client codex --auto
.\.venv\Scripts\python.exe -m pixel_workbench.cli export work.pixloom sheet.png --kind sheet --sheet-format godot
```

### 2. MCP 客户端接入（Codex / Claude Desktop 等）

```powershell
.\.venv\Scripts\python.exe -m pixel_workbench.integration --format both
```

接入后可用 9 个工具：
- `pixel_canvas`：状态查看、新建（支持直接选色板预设）、打开、保存、项目切换、撤销/重做
- `pixel_draw`：原子批量绘图与图层/帧/色板操作（支持 `pixels`、`symmetry`、`gradient`、`auto_shade`、`outline`、`cleanup`、`blend_mode` 等），默认返回高清预览图
- `pixel_pixelize`：一步高质量图转像素（支持预设色板、抖动、自动抠图与去噪）
- `pixel_preview`：放大预览、单层隔离预览、动画接触表
- `pixel_inspect`：读取精确像素网格与色板分布
- `pixel_export`：直接导出 PNG、精灵表（原生 / Aseprite / Godot 4）或 GIF
- `pixel_palettes`：列出内置色板或生成色相偏移渐变
- `pixel_validate`：无副作用预演与前后对比图
- `pixel_help`：查询操作列表或任意操作的精确 Schema 与示例

### 3. 启动桌面编辑器

```powershell
.\.venv\Scripts\python.exe -m pixel_workbench
```

## 测试与检查

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tests.gui_smoke
.\.venv\Scripts\python.exe -m tests.gui_editing_smoke
.\.venv\Scripts\python.exe tools/build_release.py --check
```
