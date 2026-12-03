# Pixel Loom · 像素织机 (0.8.1)

**开箱即用的本地 AI 像素画引擎、现代 Web Studio 工作台与独立 CLI。**
支持纯本地高质量图转像素（自动网格检测、无杂边缩放、OKLab 感知量化、Bayer/Floyd 抖动）、像素级 AI 原生绘图（对称、批量像素矩阵、阶梯/抖动渐变、色相偏移色板、`rim_light` 边缘/内腔光、`auto_shade`、选择性描边、去噪/修锯齿、图层混合模式、`split_layers` 按明度拆层、OKLab `ramp_swap` 一键换肤、可组合 `animate_fx` 动效、RotSprite 旋转），以及透明 PNG / 无损 WebP / 无损 APNG / 动画 GIF（可选 `--matte` 去白边）/ 游戏引擎精灵表（原生 / Aseprite / Godot 4）直出。

## 三种开箱用法

### 1. Pixel Loom Studio 现代桌面工作台（0.8.1 默认界面）

直接双击根目录的 `打开像素织机.cmd`，或命令行运行：

```powershell
Set-Location .\project
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m pixel_workbench
```

- **中性炭灰 Studio 界面**：基于本地 `web_studio.py` + `studio_ui/` 零外网静态资源构建，优先以 Edge / Chrome 无地址栏独立应用窗口启动，无色偏干扰调色。
- **面板自由拖拽与布局记忆**：左侧常驻调色板与 5 阶色阶生成、右侧实时预览/图层/快捷动效工坊、底部 Aseprite 式图层×帧矩阵（可切换缩略图条）；支持手柄拖出毛玻璃浮窗、边缘高亮吸附停靠、分割线调宽与 `localStorage` 持久化。
- **实时联动与像素级检查**：内置 `3×3` 无缝平铺预览、画布底色切换（棋盘/深暗/浅灰）、FX 层豁免版 `Pixel Audit` 质量体检，并自动通过本地 `Bridge` 与外部 MCP 实时同步。
- **保留经典桌面端**：传入 `--classic`（`python -m pixel_workbench --classic`）仍可启动传统 Tkinter 界面。

### 2. 无头优先 MCP（9 个精简核心工具，开箱直出）

- **默认无头运行**：无需额外弹窗或 COM 启动；若当前已打开 Web Studio 或桌面编辑器，MCP 会自动连接并实时同步到同一份工程画布。
- **配置命令**（在 `project/` 下生成或自动写入客户端配置）：

```powershell
.\.venv\Scripts\python.exe -m pixel_workbench.integration --format both
```

- **9 个 MCP 工具**：
  1. `pixel_canvas` — 画布状态、新建（可直接选预设色板）、打开、保存、项目切换、撤销/重做
  2. `pixel_draw` — 原子批量绘图与图层/帧编辑（支持 `pixels`、`symmetry`、`gradient`、`auto_shade`、`rim_light`、`split_layers`、`ramp_swap`、`animate_fx`、`outline`、`cleanup`、`blend_mode` 等），返回预览图
  3. `pixel_pixelize` — 一步本地高质量图转像素（可选自动抠图与色板匹配）
  4. `pixel_preview` — 放大预览、单层隔离预览或动画接触表
  5. `pixel_inspect` — 读取精确像素 ASCII 网格与色板统计
  6. `pixel_export` — 直接导出 PNG / 无损 WebP / APNG / GIF / 精灵表（原生 / Aseprite / Godot 4）
  7. `pixel_palettes` — 查看内置精选色板，或从主色生成色相偏移明暗渐变
  8. `pixel_validate` — FX 自动豁免的质量体检、无修改试运行与前后对比图
  9. `pixel_help` — 查询操作目录或单个操作的精确参数 Schema

### 3. 独立 CLI（无需打开窗口或后台服务）

```powershell
Set-Location .\project
.\.venv\Scripts\python.exe -m pixel_workbench.cli palettes
.\.venv\Scripts\python.exe -m pixel_workbench.cli pixelize photo.png sprite.png --width 48 --height 48 --palette sweetie16 --dither bayer4 --cleanup --scale 4
.\.venv\Scripts\python.exe -m pixel_workbench.cli render ops.json out.webp --width 32 --height 32 --palette pico8 --scale 8 --overwrite
.\.venv\Scripts\python.exe -m pixel_workbench.cli validate work.pixloom
.\.venv\Scripts\python.exe -m pixel_workbench.cli preview work.pixloom card.png --card --scale 8
.\.venv\Scripts\python.exe -m pixel_workbench.cli preview work.pixloom sheet.png --contact-sheet --backdrop dark
.\.venv\Scripts\python.exe -m pixel_workbench.cli setup --client codex --auto
.\.venv\Scripts\python.exe -m pixel_workbench.cli export work.pixloom sheet.png --kind sheet --sheet-format godot
```

如正在运行 Studio / 桌面编辑器，可加 `--live` 实时联动画布。

## 目录说明

```text
README.md               使用总览
AGENTS.md / CLAUDE.md   AI 编程助手入口
打开像素织机.cmd         Windows 启动脚本（优先复用活体 Studio 服务）
project/                完整源码、测试、文档与打包工具
```

详细开发与测试命令见 [project/README.md](project/README.md) 与 [project/AGENTS.md](project/AGENTS.md)。采用 [MIT](LICENSE) 开源许可。
