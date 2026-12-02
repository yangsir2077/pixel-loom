"""Native desktop presentation: tool icons, compact panels and discoverable workflows."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path

from PIL import Image, ImageDraw, ImageTk

from . import __version__
from .model import Document, PixelError
from .paths import RUNTIME, WORKSPACE
from .pixel_art import PALETTES, audit_pixel_art
from .updates import check_update_status
from .workflows import animation_plan
from .sheet_export import FORMAT_LABELS, check_sidecars, export_paths
from .messages import user_error

BG = "#0b0f17"
PANEL = "#111723"
FIELD = "#171f30"
HOVER = "#212d45"
ACTIVE_BG = "#1b3352"
EDGE = "#243047"
EDGE_BRIGHT = "#364a6e"
FG = "#edf2fa"
MUTED = "#8797b3"
ACCENT = "#38bdf8"
ACCENT_HOVER = "#67d2ff"
ACCENT_FG = "#06131f"
GREEN = "#34d399"
AMBER = "#fbbf24"
DANGER = "#f87171"
FONT = ("Microsoft YaHei UI", 9)
SMALL = ("Microsoft YaHei UI", 9)
TOOL_INFO = {
    "pen": ("铅笔", "B", "拖动绘画；右键取色。支持对称绘画。"),
    "eraser": ("橡皮", "E", "擦除当前图层；选区内擦除。"),
    "fill": ("填充", "G", "单击填充相连的同色区域。"),
    "picker": ("取色", "I", "从可见画面读取颜色，自动加入调色板。"),
    "line": ("直线", "L", "拖出起点与终点，松开提交。"),
    "rect": ("矩形", "R", "拖出矩形；可切换实心或空心。"),
    "ellipse": ("椭圆", "O", "拖出椭圆；可切换实心或空心。"),
    "polygon": ("多边形", "P", "逐点单击；Enter / 右键完成，Esc 取消。"),
    "bezier": ("曲线", "Q", "放置 3 或 4 个控制点；Enter 完成。"),
    "select": ("选区", "S", "拖出矩形；Ctrl+C / X / V 复制、剪切、粘贴。"),
    "move": ("移动", "M", "拖动当前图层；有选区时只移动选中部分。"),
}


def bind_scroll_wheel(widget, command, units=3, horizontal=None):
    """A nested scroller consumes its wheel; siblings and the artwork do not move."""
    def scroll(event):
        delta, button = getattr(event, "delta", 0), getattr(event, "num", None)
        if delta or button in (4, 5):
            direction = -1 if button == 4 or delta > 0 else 1
            steps = max(1, int(abs(delta) / 120)) if delta else 1
            target = horizontal if horizontal and getattr(event, "state", 0) & 1 else command
            target(direction * steps * units, "units")
        return "break"
    widget._owns_mousewheel = True
    for sequence in ("<MouseWheel>", "<Shift-MouseWheel>", "<Button-4>", "<Button-5>"):
        widget.bind(sequence, scroll)


def scrollable_widget(parent, widget_type, *, horizontal=False, **options):
    """Return a container and a native list/text widget with reachable overflow."""
    frame = tk.Frame(parent, bg=parent.cget("bg"))
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    widget = widget_type(frame, **options)
    widget.grid(row=0, column=0, sticky="nsew")
    vertical = ttk.Scrollbar(frame, orient="vertical", command=widget.yview)
    vertical.grid(row=0, column=1, sticky="ns")
    widget.config(yscrollcommand=vertical.set)
    widget.vertical_scrollbar = vertical
    horizontal_command = widget.xview_scroll if horizontal else None
    for item in (widget, vertical):
        bind_scroll_wheel(item, widget.yview_scroll, horizontal=horizontal_command)
    if horizontal:
        bar = ttk.Scrollbar(frame, orient="horizontal", command=widget.xview)
        bar.grid(row=1, column=0, sticky="ew")
        widget.config(xscrollcommand=bar.set)
        widget.horizontal_scrollbar = bar
        bind_scroll_wheel(bar, widget.xview_scroll)
    return frame, widget


def place_dialog(dialog, parent, width, height):
    width = min(width, parent.winfo_screenwidth()-60)
    height = min(height, parent.winfo_screenheight()-85)
    x = max(0, min(parent.winfo_screenwidth()-width-20, parent.winfo_rootx()+(parent.winfo_width()-width)//2))
    y = max(0, min(parent.winfo_screenheight()-height-60, parent.winfo_rooty()+(parent.winfo_height()-height)//2))
    dialog.geometry(f"{width}x{height}+{x}+{y}")
    dialog.update_idletasks()
    dark_titlebar(dialog)
    dialog.after(15, lambda: dark_titlebar(dialog) if dialog.winfo_exists() else None)


def dark_titlebar(window):
    """Best-effort native chrome; unsupported desktops keep their normal title bar."""
    import sys
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.user32.GetParent.argtypes = [ctypes.c_void_p]
        ctypes.windll.user32.GetParent.restype = ctypes.c_void_p
        ctypes.windll.dwmapi.DwmSetWindowAttribute.argtypes = [ctypes.c_void_p,ctypes.c_ulong,ctypes.c_void_p,ctypes.c_ulong]
        window.update_idletasks()
        handle = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        enabled = ctypes.c_int(1)
        for attribute in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, attribute,
                    ctypes.byref(enabled), ctypes.sizeof(enabled)) == 0:
                break
    except (AttributeError, OSError, tk.TclError):
        pass


class Tooltip:
    def __init__(self, widget, text):
        self.widget, self.text, self.job, self.window = widget, text, None, None
        widget.bind("<Enter>", self.schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def schedule(self, event=None):
        self.hide()
        self.job = self.widget.after(500, self.show)

    def show(self):
        self.job = None
        if not self.widget.winfo_exists():
            return
        self.window = tk.Toplevel(self.widget)
        self.window.overrideredirect(True)
        self.window.configure(bg=EDGE_BRIGHT)
        self.window.geometry(f"+{self.widget.winfo_rootx()+10}+{self.widget.winfo_rooty()+self.widget.winfo_height()+6}")
        tk.Label(self.window, text=self.text, bg="#192234", fg=FG, padx=10, pady=6, font=SMALL, justify="left").pack(padx=1, pady=1)

    def hide(self, event=None):
        if self.job:
            self.widget.after_cancel(self.job)
            self.job = None
        if self.window:
            self.window.destroy()
            self.window = None


def tool_icon(name):
    # 4x supersampled (80x80 -> 20x20 LANCZOS) for crisp modern studio icons
    image = Image.new("RGBA", (80, 80))
    d = ImageDraw.Draw(image)
    ink = FG
    hi = ACCENT
    w = 6
    if name == "pen":
        d.polygon([(16, 62), (22, 42), (56, 10), (68, 22), (34, 54)], outline=ink, width=w)
        d.line((46, 20, 58, 32), fill=hi, width=w)
        d.line((16, 62, 30, 56), fill=hi, width=w)
    elif name == "eraser":
        d.polygon([(14, 48), (44, 16), (68, 38), (38, 68), (22, 68)], outline=ink, width=w)
        d.line((28, 34, 52, 56), fill=hi, width=w)
    elif name == "select":
        for n in (14, 34, 54):
            d.line((n, 14, n + 10, 14), fill=hi, width=w)
            d.line((n, 66, n + 10, 66), fill=hi, width=w)
            d.line((14, n, 14, n + 10), fill=hi, width=w)
            d.line((66, n, 66, n + 10), fill=hi, width=w)
    elif name == "rect":
        d.rectangle((14, 18, 66, 62), outline=ink, width=w)
    elif name == "ellipse":
        d.ellipse((12, 18, 68, 62), outline=ink, width=w)
    elif name == "line":
        d.line((16, 64, 64, 16), fill=ink, width=w)
        for x, y in [(16, 64), (64, 16)]:
            d.ellipse((x - 7, y - 7, x + 7, y + 7), fill=hi)
    elif name == "polygon":
        d.polygon([(14, 60), (26, 16), (66, 30), (54, 64)], outline=ink, width=w)
        for x, y in [(26, 16), (66, 30)]:
            d.ellipse((x - 5, y - 5, x + 5, y + 5), fill=hi)
    elif name == "bezier":
        d.arc((12, 14, 68, 76), 190, 350, fill=ink, width=w)
        d.line((16, 56, 32, 16, 64, 56), fill=MUTED, width=3)
        for x, y in [(16, 56), (32, 16), (64, 56)]:
            d.ellipse((x - 5, y - 5, x + 5, y + 5), fill=hi)
    elif name == "picker":
        d.line((22, 58, 56, 24), fill=ink, width=10)
        d.line((44, 14, 66, 36), fill=ink, width=w)
        d.line((14, 66, 24, 56), fill=hi, width=w)
    elif name == "fill":
        d.polygon([(14, 38), (40, 12), (62, 34), (36, 60)], outline=ink, width=w)
        d.line((14, 38, 62, 38), fill=ink, width=4)
        d.ellipse((56, 50, 70, 68), fill=hi)
    else:
        d.line((10, 40, 70, 40), fill=ink, width=w)
        d.line((40, 10, 40, 70), fill=ink, width=w)
        for points in [[(8, 40), (22, 28), (22, 52)], [(72, 40), (58, 28), (58, 52)],
                       [(40, 8), (28, 22), (52, 22)], [(40, 72), (28, 58), (52, 58)]]:
            d.polygon(points, fill=hi)
    return ImageTk.PhotoImage(image.resize((20, 20), Image.Resampling.LANCZOS))


def contact_preview(doc, frames, columns=4):
    """Bounded UI thumbnails with one-based frame labels, independent of canvas size."""
    columns = min(columns, len(frames))
    sheet = Image.new("RGBA", (columns*136, ((len(frames)+columns-1)//columns)*130), BG)
    draw = ImageDraw.Draw(sheet)
    for n, frame in enumerate(frames):
        im = doc.preview(frame, scale=1)
        ratio = min(124/im.width, 96/im.height)
        im = im.resize((max(1, int(im.width*ratio)), max(1, int(im.height*ratio))), Image.Resampling.NEAREST)
        x, y = (n%columns)*136, (n//columns)*130
        draw.rectangle((x+2, y+2, x+132, y+126), fill=FIELD)
        sheet.paste(im, (x+(136-im.width)//2, y+8+(96-im.height)//2))
        draw.text((x+9, y+109), f"{frame+1:02d}  {doc.durations[frame]}ms", fill=FG)
    return sheet


class DesktopUI:
    def _check(self, parent, text, variable, command=None):
        return tk.Checkbutton(parent, text=text, variable=variable, command=command, bg=parent.cget("bg"),
                              fg=MUTED, selectcolor="#0c111b", activebackground=parent.cget("bg"), activeforeground=FG,
                              bd=0, padx=3, cursor="hand2", font=SMALL)

    def _entry(self, parent, variable, width=7):
        return tk.Entry(parent, textvariable=variable, width=width, bg="#0c111b", fg=FG, insertbackground=ACCENT,
                        relief="flat", highlightthickness=1, highlightbackground=EDGE, highlightcolor=ACCENT)

    def _option(self, parent, variable, choices, command=None):
        widget = tk.OptionMenu(parent, variable, *choices, command=command)
        widget.config(bg=FIELD, fg=FG, activebackground=HOVER, activeforeground=FG, highlightthickness=1,
                      highlightbackground=EDGE, relief="flat", bd=0, padx=8, pady=4, font=SMALL, cursor="hand2")
        widget["menu"].config(bg=FIELD, fg=FG, activebackground=ACTIVE_BG, activeforeground=ACCENT, bd=0, font=SMALL)
        return widget

    def _section(self, parent, title, subtitle=None):
        frame = tk.Frame(parent, bg=PANEL)
        frame.pack(fill="x", pady=(12, 6))
        self.label(frame, title, FG, ("Microsoft YaHei UI", 9, "bold")).pack(side="left")
        if subtitle:
            self.label(frame, subtitle, MUTED, ("Segoe UI", 8)).pack(side="right")
        tk.Frame(parent, bg=EDGE, height=1).pack(fill="x", pady=(0, 8))
        return frame

    def _scroll_panel(self, parent):
        canvas = tk.Canvas(parent, bg=PANEL, highlightthickness=0)
        scroll = ttk.Scrollbar(parent, command=canvas.yview)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        canvas.config(yscrollcommand=scroll.set)
        frame = tk.Frame(canvas, bg=PANEL, padx=14, pady=2)
        frame._dock_canvas = canvas
        window = canvas.create_window(0, 0, window=frame, anchor="nw")
        frame.bind("<Configure>", lambda e: canvas.config(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(window, width=e.width))
        # Local bindings: scrolling this dock must never change the canvas zoom.
        def bind_scroll(widget):
            if not getattr(widget, "_owns_mousewheel", False):
                bind_scroll_wheel(widget, canvas.yview_scroll, units=1)
            for child in widget.winfo_children():
                bind_scroll(child)
        self.root.after_idle(lambda: bind_scroll(frame) if frame.winfo_exists() else None)
        frame.bind("<Map>", lambda e: bind_scroll(frame), add="+")
        return frame

    def bind_panel_scroll(self, widget):
        parent = widget.master
        while parent is not None:
            canvas = getattr(parent, "_dock_canvas", None)
            if canvas is not None:
                bind_scroll_wheel(widget, canvas.yview_scroll, units=1)
                return
            parent = parent.master

    def _build(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TNotebook", background=PANEL, borderwidth=0, tabmargins=0,
                        bordercolor=PANEL, lightcolor=PANEL, darkcolor=PANEL)
        style.configure("TNotebook.Tab", background=PANEL, foreground=MUTED, padding=(14, 9), font=SMALL,
                        borderwidth=0, bordercolor=PANEL, lightcolor=PANEL, darkcolor=PANEL, focuscolor=FIELD)
        style.map("TNotebook.Tab", background=[("selected", FIELD)], foreground=[("selected", ACCENT)])
        self._tab_surfaces = []
        for background, line in ((PANEL, EDGE), (FIELD, ACCENT)):
            surface = tk.PhotoImage(master=self.root, width=4, height=4)
            surface.put(background, to=(0, 0, 4, 4))
            surface.put(line, to=(0, 3, 4, 4))
            self._tab_surfaces.append(surface)
        style.element_create("LoomNotebook.tab", "image", self._tab_surfaces[0],
                             ("selected", self._tab_surfaces[1]), border=(0, 0, 0, 2), sticky="nsew")
        style.layout("TNotebook.Tab", [("LoomNotebook.tab", {"sticky": "nsew", "children": [
            ("Notebook.padding", {"sticky": "nsew", "children": [("Notebook.label", {"sticky": "nsew"})]})]})])
        for orientation in ("Vertical", "Horizontal"):
            name = orientation + ".TScrollbar"
            element = orientation + ".Scrollbar."
            style.layout(name, [(element + "trough", {"sticky": "nswe", "children": [
                (element + "thumb", {"expand": "1", "sticky": "nswe"})]})])
            style.configure(name, background=EDGE, troughcolor=BG, bordercolor=BG, lightcolor=EDGE,
                            darkcolor=EDGE, arrowcolor=MUTED, width=8, borderwidth=0, gripcount=0)
            style.map(name, background=[("active", EDGE_BRIGHT), ("pressed", ACCENT)])
        self.symmetry_var = tk.StringVar(value="关闭对称")
        self.duration_var = tk.IntVar(value=100)
        self.opacity_var = tk.IntVar(value=255)
        self.zoom_var = tk.StringVar(value="100%")
        self._palette_signature = None
        self._frame_signature = None
        self.frame_buttons = []

        # --- Top Studio Header Bar ---
        top = tk.Frame(self.root, bg=PANEL, padx=14, pady=8)
        self.header = self.workflow_bar = top
        top.pack(fill="x")
        logo = tk.Canvas(top, width=22, height=22, bg=PANEL, highlightthickness=0)
        logo.pack(side="left", padx=(0, 9))
        for x, y, color in [(1, 1, ACCENT), (11, 1, GREEN), (1, 11, "#818cf8"), (11, 11, AMBER)]:
            logo.create_rectangle(x, y, x + 8, y + 8, fill=color, outline="")
        self.label(top, "PIXEL LOOM", FG, ("Segoe UI", 11, "bold")).pack(side="left")
        ver_badge = tk.Label(top, text=f"v{__version__}", bg=FIELD, fg=MUTED, font=("Segoe UI", 8),
                             padx=6, pady=2, highlightthickness=1, highlightbackground=EDGE)
        ver_badge.pack(side="left", padx=(8, 14))

        menu_opts = dict(bg=PANEL, fg=FG, activebackground=FIELD, activeforeground=ACCENT,
                         relief="flat", bd=0, font=SMALL, padx=8, pady=5, cursor="hand2")
        file_button = tk.Menubutton(top, text="文件 ▾", **menu_opts)
        file_menu = tk.Menu(file_button, tearoff=False, bg=FIELD, fg=FG, activebackground=ACTIVE_BG, activeforeground=ACCENT, bd=0)
        for text, callback in [("新建工程  Ctrl+N", self.new_dialog), ("打开工程 / PNG  Ctrl+O", self.open_dialog),
                               ("导入普通图片", self.reference_dialog), ("保存工程  Ctrl+S", self.save),
                               ("另存为  Ctrl+Shift+S", self.save_as), ("导出素材 / 动图", self.export_dialog)]:
            file_menu.add_command(label=text, command=callback)
        file_button.config(menu=file_menu)
        file_button.pack(side="left", padx=(0, 4))

        shelf_menu = tk.Menubutton(top, text="项目 ▾", **menu_opts)
        self.project_menu = tk.Menu(shelf_menu, tearoff=False, bg=FIELD, fg=FG, activebackground=ACTIVE_BG, activeforeground=ACCENT, bd=0)
        shelf_menu.config(menu=self.project_menu)
        shelf_menu.pack(side="left")

        workflow = tk.Frame(top, bg=BG, padx=3, pady=3, highlightthickness=1, highlightbackground=EDGE)
        workflow.pack(side="left", padx=14)
        self.mode_buttons = {}
        for mode, title in [("preview", "预览"), ("manual", "手动绘画")]:
            b = self.button(workflow, title, lambda m=mode: self.set_workspace_mode(m), font=SMALL,
                            pady=3, padx=12, bg=BG, fg=MUTED, highlightthickness=0, hover=False)
            b.pack(side="left", padx=1)
            self.mode_buttons[mode] = b

        for text, callback, accent in [("导出", self.export_dialog, True), ("保存", self.save, False),
                                       ("导入参考", self.reference_dialog, False)]:
            self.button(top, text, callback, accent, pady=5, padx=11).pack(side="right", padx=3)

        more = tk.Menubutton(top, text="更多 ▾", bg=PANEL, fg=MUTED, activebackground=FIELD, activeforeground=FG,
                             relief="flat", bd=0, font=SMALL, padx=8, pady=5, cursor="hand2")
        more_menu = tk.Menu(more, tearoff=False, bg=FIELD, fg=FG, activebackground=ACTIVE_BG, activeforeground=ACCENT, bd=0)
        for text, callback in [("像素质量体检", self.audit_dialog), ("动画总览", self.overview_dialog),
                               ("MCP 首次接入配置", self.connection_dialog), ("协作记录", self.activity_dialog),
                               ("搜索全部命令  Ctrl+K", self.command_palette), ("检查新版本", self.check_updates_dialog),
                               ("使用指南与恢复", self.help_dialog)]:
            more_menu.add_command(label=text, command=callback)
        more.config(menu=more_menu)
        more.pack(side="right", padx=4)
        tk.Frame(self.root, bg=EDGE, height=1).pack(fill="x")

        # --- Project Tab Shelf ---
        shelf = tk.Frame(self.root, bg=BG, padx=12, pady=5)
        self.project_shelf = shelf
        shelf.pack(fill="x")
        self.project_scroll_left = self.button(shelf, "‹", lambda: self.scroll_projects(-1), font=SMALL, padx=7, pady=3)
        self.project_scroll_left.pack(side="left", padx=(0, 4))
        self.project_all_button = self.button(shelf, "全部项目", self.manage_projects_dialog, font=SMALL, padx=9, pady=3)
        self.project_all_button.pack(side="right", padx=(6, 0))
        self.project_scroll_right = self.button(shelf, "›", lambda: self.scroll_projects(1), font=SMALL, padx=7, pady=3)
        self.project_scroll_right.pack(side="right", padx=(4, 0))
        self.project_tabs_view = tk.Frame(shelf, bg=BG)
        self.project_tabs_view.pack(side="left", fill="x", expand=True)
        self.project_tabs_canvas = tk.Canvas(self.project_tabs_view, bg=BG, height=30, highlightthickness=0, xscrollincrement=1)
        self.project_tabs_canvas.pack(fill="x", expand=True)
        self.project_scrollbar = ttk.Scrollbar(self.project_tabs_view, orient="horizontal",
                                               command=self.project_tabs_canvas.xview)
        self.project_tabs_canvas.config(xscrollcommand=self.project_scroll_changed)
        self.project_tabs = tk.Frame(self.project_tabs_canvas, bg=BG)
        self.project_tabs_canvas.create_window((0, 0), window=self.project_tabs, anchor="nw")
        self.project_tab_buttons = {}
        self.project_active_id = None
        for widget in (self.project_tabs_canvas, self.project_tabs):
            self.bind_project_scroll(widget)
        self.project_tabs_canvas.bind("<Configure>", self.project_view_resized)
        Tooltip(self.project_scroll_left, "向前查看项目")
        Tooltip(self.project_scroll_right, "向后查看项目")
        Tooltip(self.project_all_button, "打开完整项目列表，可滚动查看和切换全部项目。")
        self.project_tabs_signature = None

        # --- Bottom Status Footer & Vertical Split ---
        footer = tk.Frame(self.root, bg=PANEL, padx=14, pady=5)
        footer.pack(side="bottom", fill="x")
        tk.Frame(self.root, bg=EDGE, height=1).pack(side="bottom", fill="x")
        self.status_label = self.label(footer, "就绪 · 所有绘画操作均可撤销", MUTED, SMALL)
        self.status_label.pack(side="left")
        self.coordinates_label = self.label(footer, "", MUTED, ("Consolas", 9))
        self.coordinates_label.pack(side="right")

        self.main_panes = tk.PanedWindow(self.root, orient="vertical", bg=BG, bd=0,
                                         sashwidth=5, sashrelief="flat", opaqueresize=True)
        self.main_panes.pack(fill="both", expand=True, padx=10, pady=(2, 4))

        timeline = tk.Frame(self.main_panes, bg=PANEL, padx=12, pady=6, highlightthickness=1, highlightbackground=EDGE)
        self.timeline = timeline
        row = tk.Frame(timeline, bg=PANEL)
        row.pack(fill="x")
        self.label(row, "时间轴", FG, ("Microsoft YaHei UI", 9, "bold")).pack(side="left", padx=(0, 10))
        self.play_button = self.button(row, "▶ 播放", self.toggle_play, True, pady=3, padx=10, hover=False)
        self.play_button.pack(side="left", padx=2)
        stop = self.button(row, "■", self.stop_animation, pady=3, padx=7)
        stop.pack(side="left", padx=3)
        Tooltip(stop, "停止播放，回到第一帧")
        self.speed_menu = self._option(row, self.playback_speed,
                                       ["0.25×", "0.5×", "0.75×", "1×", "1.25×", "1.5×", "2×", "3×", "4×"],
                                       command=self.set_playback_speed)
        self.speed_menu.pack(side="left", padx=(2, 6))
        self._entry(row, self.duration_var, 5).pack(side="left", padx=(4, 3), ipady=3)
        self.label(row, "ms", MUTED, SMALL).pack(side="left")
        duration_button = self.button(row, "应用", self.apply_duration, pady=3, padx=8, font=SMALL)
        duration_button.pack(side="left", padx=(4, 10))
        Tooltip(duration_button, "设置当前帧时长；批量修改可用右侧“操作”")
        for text, callback in [("+ 帧", lambda: self.apply([{"op": "frame_add"}], "复制动画帧")),
                               ("动画设置", self.tags_dialog), ("逐帧总览", self.overview_dialog)]:
            self.button(row, text, callback, pady=3, padx=8).pack(side="left", padx=2)
        self.tag_menu = self._option(row, self.tag_var, ["全部帧"])
        self.tag_menu.pack(side="left", padx=6)
        self.frame_info = self.label(row, "", ACCENT, ("Consolas", 9))
        self.frame_info.pack(side="right")
        self.timing_hint = self.label(row, "", MUTED, ("Segoe UI", 8))
        self.timing_hint.pack(side="right", padx=10)
        self.frame_canvas = tk.Canvas(timeline, bg=PANEL, height=84, highlightthickness=0, xscrollincrement=1)
        self.frame_canvas.pack(fill="both", expand=True, pady=(6, 0))
        scroll = ttk.Scrollbar(timeline, orient="horizontal", command=self.frame_canvas.xview)
        scroll.pack(fill="x", pady=(2, 0))
        self.frame_canvas.config(xscrollcommand=scroll.set)
        self.frames_widget = tk.Frame(self.frame_canvas, bg=PANEL)
        self.frame_canvas.create_window((0, 0), window=self.frames_widget, anchor="nw")
        bind_scroll_wheel(self.frame_canvas, self.frame_canvas.xview_scroll, units=83)
        bind_scroll_wheel(self.frames_widget, self.frame_canvas.xview_scroll, units=83)
        self.frame_canvas.bind("<Configure>", self.frame_view_resized)

        workspace = tk.Frame(self.main_panes, bg=BG)
        self.workspace = workspace
        self.main_panes.add(workspace, minsize=200, stretch="always")
        self.main_panes.add(timeline, minsize=108, height=self.layout_size("timeline_height", 148, 108, 350), stretch="never")
        self.main_panes.bind("<ButtonRelease-1>", self.save_ui_layout)

        # --- Left Tool Rail ---
        rail = tk.Frame(workspace, bg=PANEL, padx=6, pady=8, highlightthickness=1, highlightbackground=EDGE)
        self.tool_rail = rail
        rail.pack(side="left", fill="y", padx=(0, 8))
        self.rail_title = self.label(rail, "工具", MUTED, ("Microsoft YaHei UI", 8))
        self.rail_title.pack(pady=(0, 6))
        grid = tk.Frame(rail, bg=PANEL)
        grid.pack()
        self.tool_buttons, self.tool_icons = {}, {}
        for index, (tool, (name, key, hint)) in enumerate(TOOL_INFO.items()):
            icon = tool_icon(tool)
            self.tool_icons[tool] = icon
            button = self.button(grid, name, lambda t=tool: self.choose_tool(t),
                                 image=icon, compound="top", width=40, height=40, padx=2, pady=3,
                                 font=("Microsoft YaHei UI", 8), bg=PANEL, highlightthickness=1,
                                 highlightbackground=PANEL, hover=False)
            button.grid(row=index // 2, column=index % 2, padx=2, pady=2)
            Tooltip(button, f"{name}  [{key}]\n{hint}")
            self.tool_buttons[tool] = button
        self.tool_more = tk.Menubutton(rail, text="更多 ▾", bg=FIELD, fg=FG, activebackground=HOVER,
                                       activeforeground=ACCENT, font=SMALL, relief="flat", bd=0,
                                       highlightthickness=1, highlightbackground=EDGE, pady=6, cursor="hand2")
        tool_menu = tk.Menu(self.tool_more, tearoff=False, bg=FIELD, fg=FG, activebackground=ACTIVE_BG, activeforeground=ACCENT, bd=0)
        for name in ("line", "rect", "ellipse", "polygon", "bezier"):
            title, key, _ = TOOL_INFO[name]
            tool_menu.add_command(label=f"{title}  {key}", command=lambda t=name: self.choose_tool(t))
        tool_menu.add_separator()
        for text, callback in [("水平翻转", self.flip_selection), ("旋转90°", self.rotate_selection),
                               ("描边预览", lambda: self.automation_dialog("outline"))]:
            tool_menu.add_command(label=text, command=callback)
        self.tool_more.config(menu=tool_menu)
        self.tool_more.pack(fill="x", pady=6)
        self.button(rail, "使用指南", self.help_dialog, font=SMALL, pady=4).pack(side="bottom", fill="x", pady=(8, 0))

        self.editor_panes = tk.PanedWindow(workspace, orient="horizontal", bg=BG, bd=0,
                                           sashwidth=6, sashrelief="flat", opaqueresize=True)
        self.editor_panes.pack(side="left", fill="both", expand=True)
        self.editor_panes.bind("<ButtonRelease-1>", self.save_ui_layout)

        # --- Right Inspector Dock ---
        dock = tk.Frame(self.editor_panes, bg=PANEL, width=320, highlightthickness=1, highlightbackground=EDGE)
        self.editor_dock = dock
        dock.pack_propagate(False)
        preview = tk.Frame(dock, bg=PANEL, padx=12, pady=8)
        self.navigator_panel = preview
        preview.pack(fill="x")
        nav_head = tk.Frame(preview, bg=PANEL)
        nav_head.pack(fill="x")
        self.label(nav_head, "缩略预览", MUTED, ("Microsoft YaHei UI", 8)).pack(side="left")
        self.preview_info = self.label(nav_head, "", MUTED, ("Consolas", 8))
        self.preview_info.pack(side="right")
        preview_well = tk.Frame(preview, bg="#0b0f17", highlightthickness=1, highlightbackground=EDGE, padx=4, pady=4)
        preview_well.pack(fill="x", pady=(5, 2))
        self.preview_widget = tk.Label(preview_well, bg="#0b0f17", height=0, cursor="hand2")
        self.preview_widget.pack(fill="x")
        self.preview_widget.bind("<Button-1>", lambda e: self.fit())
        Tooltip(self.preview_widget, "单击适应窗口；动画播放时同步预览")

        notebook = ttk.Notebook(dock)
        self.control_notebook = notebook
        notebook.pack(fill="both", expand=True, pady=(2, 0))
        layers = tk.Frame(notebook, bg=PANEL, padx=12, pady=10)
        notebook.add(layers, text="图层")
        self.layers_page = layers
        panels = []
        for title in ("调色", "操作"):
            frame = tk.Frame(notebook, bg=PANEL)
            notebook.add(frame, text=title)
            panels.append(self._scroll_panel(frame))
        props, automate = panels
        self.palette_page = notebook.tabs()[1]
        self.manual_tab = notebook.tabs()[0]

        # Palette tab (note: self.palette_frame stays direct child of props for scroll wheel tests)
        self._section(props, "调色板", "无锁自由配")
        pal_head = tk.Frame(props, bg=FIELD, padx=8, pady=6, highlightthickness=1, highlightbackground=EDGE)
        pal_head.pack(fill="x", pady=(0, 8))
        self.palette_swatch_preview = tk.Frame(pal_head, width=22, height=22, bg=ACCENT,
                                               highlightthickness=1, highlightbackground=FG)
        self.palette_swatch_preview.pack(side="left", padx=(0, 8))
        self.palette_swatch_preview.pack_propagate(False)
        self.color_label = self.label(pal_head, "", FG, ("Consolas", 8))
        self.color_label.pack(side="left", fill="x", expand=True)

        preset_row = tk.Frame(props, bg=PANEL)
        preset_row.pack(fill="x", pady=(0, 8))
        self.label(preset_row, "预设", MUTED, SMALL).pack(side="left", padx=(0, 6))
        self._option(preset_row, self.preset_var, list(PALETTES.keys())).pack(side="left", fill="x", expand=True)
        self.button(preset_row, "加载", self.load_palette_preset, font=SMALL, padx=8, pady=3).pack(side="left", padx=(6, 0))

        self.palette_frame = tk.Frame(props, bg=PANEL)
        self.palette_frame.pack(fill="x")
        pal_actions = tk.Frame(props, bg=PANEL)
        pal_actions.pack(fill="x", pady=(10, 4))
        self.button(pal_actions, "+ 添加颜色", self.add_color, font=SMALL, pady=4, padx=10).pack(side="left")
        self.palette_constraint = tk.BooleanVar(value=False)
        self._check(props, "仅使用调色板颜色（严控模式）", self.palette_constraint,
                    lambda: self.apply([{"op": "palette_lock", "enabled": self.palette_constraint.get()}], "设置颜色约束")).pack(anchor="w", pady=(6, 0))

        # Layers tab
        layer_head = tk.Frame(layers, bg=PANEL)
        layer_head.pack(fill="x", pady=(0, 6))
        self.layer_count_label = self.label(layer_head, "图层", FG, ("Microsoft YaHei UI", 9, "bold"))
        self.layer_count_label.pack(side="left")
        self.label(layer_head, "右键更多操作", MUTED, ("Microsoft YaHei UI", 8)).pack(side="right")
        layer_footer = tk.Frame(layers, bg=PANEL)
        layer_footer.pack(side="bottom", fill="x", pady=(8, 0))
        layer_list, self.layers_widget = scrollable_widget(
            layers, tk.Listbox, horizontal=True, bg="#0c111b", fg=FG, selectbackground=ACTIVE_BG, selectforeground=ACCENT,
            relief="flat", borderwidth=0, highlightthickness=1, highlightbackground=EDGE, height=12, activestyle="none",
            exportselection=False, font=SMALL, selectborderwidth=0)
        layer_list.pack(fill="both", expand=True)
        self.layers_scrollbar = self.layers_widget.vertical_scrollbar
        self.layers_widget.bind("<<ListboxSelect>>", self.layer_selected)
        self.layers_widget.bind("<Double-Button-1>", self.rename_layer)
        self.layers_widget.bind("<Button-3>", self.layer_menu)
        row = tk.Frame(layer_footer, bg=PANEL)
        row.pack(fill="x", pady=6)
        for text, cb in [("+", self.add_layer), ("显隐", self.toggle_layer), ("锁定", self.lock_layer),
                         ("↑", lambda: self.reorder_layer(1)), ("↓", lambda: self.reorder_layer(-1))]:
            self.button(row, text, cb, padx=9, pady=4, font=SMALL).pack(side="left", padx=(0, 4))
        row = tk.Frame(layer_footer, bg=PANEL)
        row.pack(fill="x", pady=3)
        self.label(row, "透明", MUTED, SMALL).pack(side="left")
        self._entry(row, self.opacity_var, 4).pack(side="left", padx=5, ipady=2)
        self.button(row, "应用", self.apply_opacity, pady=2, padx=7, font=SMALL).pack(side="left", padx=(0, 8))
        self._option(row, self.blend_mode_var, ["normal", "multiply", "screen", "overlay", "add"],
                     lambda _: self.apply_blend_mode()).pack(side="right")

        # Operations / Automate tab
        self._section(automate, "智能工具与批量操作", "可预览 · 可撤销")
        self.button(automate, "图片 → 像素底稿", self.reference_dialog, True, font=SMALL, pady=6).pack(fill="x", pady=(0, 8))
        for title, hint, cb, stripe in [
            ("像素质量体检", "检查色数、孤立噪点、FX 层次与建议", self.audit_dialog, GREEN),
            ("自动按明度拆层", "一键将当前图层按明暗拆为 4 个编辑层", self.split_layers_quick, ACCENT),
            ("动画接触表 / 多帧总览", "网格总览全部动画帧并点击跳转", self.overview_dialog, "#818cf8"),
        ]:
            card = tk.Frame(automate, bg=FIELD, highlightthickness=1, highlightbackground=EDGE)
            card.pack(fill="x", pady=3)
            tk.Frame(card, bg=stripe, width=3).pack(side="left", fill="y")
            inner = tk.Frame(card, bg=FIELD, padx=10, pady=7)
            inner.pack(side="left", fill="both", expand=True)
            self.button(inner, title + "  →", cb, padx=0, pady=0, bg=FIELD, highlightthickness=0,
                        font=("Microsoft YaHei UI", 9, "bold"), hover=False).pack(anchor="w")
            self.label(inner, hint, MUTED, ("Microsoft YaHei UI", 8)).pack(anchor="w", pady=(3, 0))

        self._section(automate, "关键帧预设", "一键扩帧")
        for kind, title, hint in [("float", "起伏循环", "复制当前帧，让当前图层周期移动"),
                                  ("travel", "往返位移", "设置终点偏移，自动生成往返动作"),
                                  ("duration", "批量帧时长", "统一指定范围的动画节奏"),
                                  ("duplicate", "复制帧范围", "保留全部图层与原始时长"),
                                  ("outline", "批量像素描边", "当前图层 · 当前颜色 · 指定帧范围")]:
            card = tk.Frame(automate, bg=FIELD, padx=10, pady=7, highlightthickness=1, highlightbackground=EDGE)
            card.pack(fill="x", pady=3)
            self.button(card, title + "  →", lambda k=kind: self.automation_dialog(k), padx=0, pady=0,
                        bg=FIELD, highlightthickness=0, font=("Microsoft YaHei UI", 9, "bold"), hover=False).pack(anchor="w")
            self.label(card, hint, MUTED, ("Microsoft YaHei UI", 8)).pack(anchor="w", pady=(3, 0))

        # --- Center Canvas Stage ---
        center = tk.Frame(self.editor_panes, bg=PANEL, highlightthickness=1, highlightbackground=EDGE)
        self.center_panel = center
        self.editor_panes.add(center, minsize=220, stretch="always")
        tabs = tk.Frame(center, bg=PANEL, padx=12, pady=6)
        self.canvas_header = tabs
        tabs.pack(fill="x")
        self.project_label = self.label(tabs, "", FG, font=("Microsoft YaHei UI", 10, "bold"), width=1, anchor="w")
        self.project_label.pack(side="left", fill="x", expand=True)
        self.tab_label = tk.Label(tabs, text="", bg=FIELD, fg=MUTED, font=("Consolas", 8),
                                  padx=8, pady=3, highlightthickness=1, highlightbackground=EDGE)
        self.tab_label.pack(side="left", padx=(8, 12))

        tk.Frame(center, bg=EDGE, height=1).pack(fill="x")
        settings = tk.Frame(center, bg=PANEL, padx=12, pady=6)
        self.canvas_settings = settings
        settings.pack(fill="x")
        edit_controls = tk.Frame(settings, bg=PANEL)
        self.edit_controls = edit_controls
        edit_controls.pack(side="left")
        self.undo_button = self.button(edit_controls, "↶", self.undo, padx=8, pady=2)
        self.undo_button.pack(side="left")
        self.redo_button = self.button(edit_controls, "↷", self.redo, padx=8, pady=2)
        self.redo_button.pack(side="left", padx=(3, 8))
        Tooltip(self.undo_button, "撤销  Ctrl+Z")
        Tooltip(self.redo_button, "重做  Ctrl+Y")

        self.active_color_chip = tk.Frame(edit_controls, width=18, height=18, bg=ACCENT,
                                          highlightthickness=1, highlightbackground=FG, cursor="hand2")
        self.active_color_chip.pack(side="left", padx=(0, 6))
        self.active_color_chip.pack_propagate(False)
        self.active_color_chip.bind("<Button-1>", lambda e: self.control_notebook.select(self.palette_page))
        Tooltip(self.active_color_chip, "当前画笔颜色（点击切换调色板）")

        self.tool_name_label = self.label(edit_controls, "铅笔", ACCENT, ("Microsoft YaHei UI", 9, "bold"))
        self.tool_name_label.pack(side="left", padx=(0, 8))
        tk.Spinbox(edit_controls, from_=1, to=16, width=3, textvariable=self.stroke_size, bg="#0c111b", fg=FG,
                   buttonbackground=FIELD, relief="flat", highlightthickness=1, highlightbackground=EDGE,
                   insertbackground=ACCENT).pack(side="left")
        self._check(edit_controls, "实心", self.filled).pack(side="left", padx=6)
        self._option(edit_controls, self.symmetry_var, ["关闭对称", "左右对称", "上下对称", "四向对称"], lambda _: self.render()).pack(side="left")

        self.button(tabs, "适应", self.fit, pady=3, padx=8, font=SMALL).pack(side="right")
        self.button(tabs, "−", lambda: self.change_zoom(-1), pady=3, padx=7).pack(side="right", padx=2)
        self.zoom_label = self.label(tabs, "100%", ACCENT, ("Consolas", 9))
        self.zoom_label.pack(side="right", padx=4)
        self.button(tabs, "+", lambda: self.change_zoom(1), pady=3, padx=7).pack(side="right", padx=2)
        view_button = tk.Menubutton(tabs, text="视图 ▾", bg=FIELD, fg=FG, activebackground=HOVER,
                                    activeforeground=ACCENT, relief="flat", bd=0, highlightthickness=1,
                                    highlightbackground=EDGE, font=SMALL, padx=8, pady=3, cursor="hand2")
        view_menu = tk.Menu(view_button, tearoff=False, bg=FIELD, fg=FG, activebackground=ACTIVE_BG, activeforeground=ACCENT, bd=0)
        for text, var in [("像素网格", self.show_grid), ("洋葱皮", self.onion), ("部位标记", self.show_regions), ("参考叠加", self.show_reference)]:
            view_menu.add_checkbutton(label=text, variable=var, command=self.render)
        view_menu.add_separator()
        for label_text, bg_key in [("背景：棋盘格", "checker"), ("背景：暗夜舞台", "dark"), ("背景：浅灰舞台", "light")]:
            view_menu.add_radiobutton(label=label_text, variable=self.canvas_backdrop, value=bg_key, command=self.render)
        view_menu.add_separator()
        view_menu.add_command(label="调整画布…", command=self.resize_dialog)
        view_button.config(menu=view_menu)
        view_button.pack(side="right", padx=(0, 6))

        self.canvas = tk.Canvas(center, bg="#080b12", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        for event, handler in [("<Configure>", lambda e: self.render()), ("<Button-1>", self.pointer_down),
                               ("<B1-Motion>", self.pointer_drag), ("<ButtonRelease-1>", self.pointer_up),
                               ("<Motion>", self.pointer_hover), ("<Leave>", lambda e: self.canvas.delete("cursor")),
                               ("<Button-3>", lambda e: self.finish_path() if self.path_points else self.pick(e)),
                               ("<Double-Button-1>", lambda e: self.finish_path() if self.tool == "polygon" else None),
                               ("<MouseWheel>", self.wheel), ("<Button-2>", self.pan_start), ("<B2-Motion>", self.pan_move),
                               ("<Button-4>", lambda e: self.change_zoom(1)), ("<Button-5>", lambda e: self.change_zoom(-1))]:
            self.canvas.bind(event, handler)
        self.tool_hint = self.label(center, "", MUTED, ("Microsoft YaHei UI", 8), anchor="w", padx=12, pady=4)
        self.tool_hint.pack(fill="x")
        self.choose_tool("pen")

    def symmetry_mode(self):
        return {"左右对称": "x", "上下对称": "y", "四向对称": "xy"}.get(self.symmetry_var.get(), "off")

    def frame_view_resized(self, event=None):
        pending = getattr(self, "frame_reveal_job", None)
        if pending:
            self.root.after_cancel(pending)
        def reveal():
            self.frame_reveal_job = None
            self.refresh_playhead(self.play_frame if self.playing else self.doc.active_frame, reveal=True)
        self.frame_reveal_job = self.root.after_idle(reveal)

    def bind_project_scroll(self,widget):
        # Tk child buttons do not bubble wheel events to their containing Canvas.
        for event in ('<MouseWheel>','<Shift-MouseWheel>','<Button-4>','<Button-5>'):
            widget.bind(event,self.project_wheel,add='+')

    def project_wheel(self,event):
        direction=-1 if getattr(event,'num',None)==4 or getattr(event,'delta',0)>0 else 1
        self.project_tabs_canvas.xview_scroll(direction*48,'units')
        return 'break'

    def scroll_projects(self,direction):
        self.project_tabs_canvas.xview_scroll(direction,'pages')

    def project_scroll_changed(self,first,last):
        self.project_scrollbar.set(first,last)
        self.project_scroll_left.config(state='disabled' if float(first)<=.001 else 'normal')
        self.project_scroll_right.config(state='disabled' if float(last)>=.999 else 'normal')

    def project_view_resized(self,event=None):
        self.layout_project_tabs()
        # Windows can clamp/recalculate Canvas.xview after the Configure event.
        # Reveal only after Tk has settled its new viewport and scroll region.
        pending=getattr(self,'project_reveal_job',None)
        if pending:self.root.after_cancel(pending)
        def settled():
            self.project_reveal_job=None
            self.layout_project_tabs()
            self.reveal_active_project()
        self.project_reveal_job=self.root.after_idle(settled)

    def layout_project_tabs(self):
        width=max(1,self.project_tabs.winfo_reqwidth())
        height=max(30,self.project_tabs.winfo_reqheight())
        self.project_tabs_canvas.config(scrollregion=(0,0,width,height),height=height)
        arrow_width=sum(w.winfo_width() for w in (self.project_scroll_left,self.project_scroll_right) if w.winfo_manager())
        capacity=self.project_tabs_canvas.winfo_width()+arrow_width
        overflow=width>capacity+2
        if overflow:
            if not self.project_scroll_left.winfo_manager():
                self.project_scroll_left.pack(side='left',before=self.project_tabs_view,padx=(0,4))
                self.project_scroll_right.pack(side='right',before=self.project_tabs_view,padx=(4,0))
        else:
            self.project_scroll_left.pack_forget()
            self.project_scroll_right.pack_forget()
        if overflow and not self.project_scrollbar.winfo_manager():
            self.project_scrollbar.pack(fill='x')
        elif not overflow and self.project_scrollbar.winfo_manager():
            self.project_scrollbar.pack_forget()
        if not overflow:self.project_tabs_canvas.xview_moveto(0)

    def reveal_active_project(self):
        button=self.project_tab_buttons.get(self.project_active_id)
        if button is None:return
        canvas=self.project_tabs_canvas
        total=max(1,self.project_tabs.winfo_reqwidth())
        left,right=button.winfo_x(),button.winfo_x()+button.winfo_width()
        visible_left=canvas.canvasx(0)
        viewport=canvas.winfo_width()
        if left<visible_left:
            canvas.xview_moveto(max(0,left-6)/total)
        elif right>visible_left+viewport:
            canvas.xview_moveto(max(0,right-viewport+6)/total)

    def refresh_projects(self):
        if not hasattr(self,'service'):return
        entries=self.service.projects.listing(self.path)
        signature=tuple((item['id'],item['name'],item['active'],item['available']) for item in entries)
        if self.project_tabs_signature==signature:return
        self.project_tabs_signature=signature
        for child in self.project_tabs.winfo_children():child.destroy()
        self.project_tab_buttons={}
        self.project_active_id=next((e['id'] for e in entries if e['active']),None)
        self.project_all_button.config(text=f'全部项目 ({len(entries)})')
        self.project_menu.delete(0,'end')
        for title, callback in [("＋ 新项目", self.new_dialog), ("复制为新项目", self.fork_project_dialog),
                                ("版本记录", self.project_history_dialog), ("并排对照", self.compare_projects_dialog)]:
            self.project_menu.add_command(label=title, command=callback)
        self.project_menu.add_separator()
        self.project_menu.add_command(label='项目管理 · 添加 / 删除 / 恢复',command=self.manage_projects_dialog)
        self.project_menu.add_command(label='添加已有项目…',command=self.add_existing_projects)
        self.project_menu.add_command(label='已删除的项目',command=lambda:self.manage_projects_dialog(deleted=True))
        self.project_menu.add_command(label='已收起的标签页',command=lambda:self.manage_projects_dialog(closed=True))
        self.project_menu.add_separator()
        for entry in entries:
            title=f"{entry['number']} · {entry['name']}"
            self.project_menu.add_command(label=title,command=lambda key=entry['id']:self.project_action('switch',project_id=key),
                                          state='normal' if entry['available'] else 'disabled')
            tab=self.project_tab(entry,title)
            tab.pack(side='left',padx=(0,5))
            self.project_tab_buttons[entry['id']]=tab
        if entries:
            if not self.project_shelf.winfo_manager():
                self.project_shelf.pack(fill="x", after=self.workflow_bar)
        else:
            self.project_shelf.pack_forget()
        self.project_tabs.update_idletasks()
        self.layout_project_tabs()
        self.reveal_active_project()

    def manage_projects_dialog(self,deleted=False,closed=False):
        from .project_ui import ProjectManagerDialog
        scope='deleted' if deleted else 'closed' if closed else 'open'
        existing=getattr(self,'project_manager',None)
        if existing and existing.dialog.winfo_exists():
            existing.select_tab(scope)
            existing.refresh()
            existing.dialog.lift()
            return existing
        self.project_manager=ProjectManagerDialog(self,scope)
        return self.project_manager

    def add_existing_projects(self):
        manager=getattr(self,'project_manager',None)
        parent=manager.dialog if manager and manager.dialog.winfo_exists() else self.root
        paths=filedialog.askopenfilenames(parent=parent,
                    title='添加已有项目 · 可多选',filetypes=[('Pixel Loom 工程','*.pixloom')])
        added=0
        for path in paths:
            if self.project_action('register',path=path):added+=1
        manager=getattr(self,'project_manager',None)
        if manager and manager.dialog.winfo_exists():manager.refresh()
        if added:self.status_label.config(text=f'已添加 {added} 个工程 · 当前作品保持打开',fg=GREEN)
        return added

    def delete_projects(self,project_ids):
        try:
            entries=[self.service.projects.get(key) for key in project_ids]
        except ValueError as exc:
            messagebox.showerror('项目已变化',str(exc),parent=self.root)
            return None
        names='\n'.join(f"{entry['number']} · {entry['name']}" for entry in entries[:5])
        if len(entries)>5:names+=f'\n… 共 {len(entries)} 个项目'
        if not messagebox.askyesno('删除项目',f'删除所选项目？\n\n{names}\n\n将从项目栏移除，工程文件与历史版本保留，可在“已删除”中恢复。',parent=self.root):
            return None
        return self.project_action('remove',project_ids=project_ids)

    def project_tab(self, entry, title):
        """One browser-style tab: the title switches projects, the trailing × closes the tab."""
        active = bool(entry["active"])
        background = ACTIVE_BG if active else PANEL
        border_col = ACCENT if active else EDGE
        pointer = "hand2" if entry["available"] else "arrow"
        tab = tk.Frame(self.project_tabs, bg=background, cursor=pointer,
                       highlightthickness=1, highlightbackground=border_col)
        name = tk.Label(tab, text=title[:25], bg=background, fg=FG if active else MUTED,
                        font=("Microsoft YaHei UI", 9, "bold") if active else SMALL,
                        padx=8, pady=4, anchor="w", cursor=pointer)
        name.pack(side="left")
        close = tk.Label(tab, text="✕", bg=background, fg=MUTED, font=SMALL, padx=5, pady=4, cursor="hand2")
        close.pack(side="left")
        tab.entry, tab.name_label, tab.close_label = entry, name, close
        if entry["available"]:
            name.bind("<Button-1>", lambda event, key=entry["id"]: self.project_action("switch", project_id=key))
        close.bind("<Button-1>", lambda event, key=entry["id"]: self.close_project_tab(event, key))
        close.bind("<Enter>", lambda *_args: close.config(fg=FG) if close.winfo_exists() else None)
        close.bind("<Leave>", lambda *_args: close.config(fg=MUTED) if close.winfo_exists() else None)
        if not active and entry["available"]:
            tab.bind("<Enter>", lambda *_args: (tab.config(bg=FIELD), name.config(bg=FIELD, fg=FG), close.config(bg=FIELD)) if tab.winfo_exists() else None, add="+")
            tab.bind("<Leave>", lambda *_args: (tab.config(bg=PANEL), name.config(bg=PANEL, fg=MUTED), close.config(bg=PANEL)) if tab.winfo_exists() else None, add="+")
        for widget in (tab, name, close):
            self.bind_project_scroll(widget)
            widget.bind("<Button-3>", lambda event, key=entry["id"]: self.project_context_menu(event, key))
        Tooltip(name, title + "\n" + entry["path"] + "\n×或右键可关闭标签页；工程文件与历史版本不受影响。")
        return tab

    def close_project_tab(self,event,project_id):
        return self.close_projects([project_id])

    def close_projects(self,project_ids,keep_id=None):
        """Close shelf tabs only; files, versions and project ids are untouched."""
        project_ids=[key for key in dict.fromkeys(project_ids) if key]
        if not project_ids:return None
        return self.project_action('close',project_ids=project_ids,**({'keep_project_id':keep_id} if keep_id else {}))

    def project_context_menu(self,event,project_id):
        entries=self.service.projects.listing(self.path)
        order=[entry['id'] for entry in entries]
        if project_id not in order:return
        index=order.index(project_id)
        left,right=order[:index],order[index+1:]
        others=[key for key in order if key!=project_id]
        menu=tk.Menu(self.root,tearoff=False,bg=FIELD,fg=FG)
        menu.add_command(label='切换到此项目',command=lambda:self.project_action('switch',project_id=project_id))
        menu.add_separator()
        menu.add_command(label='关闭此标签页',command=lambda:self.close_projects([project_id]))
        menu.add_command(label=f'关闭左侧 {len(left)} 个标签页' if left else '关闭左侧标签页',
                         command=lambda:self.close_projects(left),state='normal' if left else 'disabled')
        menu.add_command(label=f'关闭右侧 {len(right)} 个标签页' if right else '关闭右侧标签页',
                         command=lambda:self.close_projects(right),state='normal' if right else 'disabled')
        menu.add_command(label=f'关闭其他 {len(others)} 个标签页' if others else '关闭其他标签页',
                         command=lambda:self.close_projects(others,keep_id=project_id),
                         state='normal' if others else 'disabled')
        menu.add_separator()
        menu.add_command(label='添加已有项目…',command=self.add_existing_projects)
        menu.add_command(label='项目管理…',command=lambda:self.manage_projects_dialog())
        menu.add_command(label='已收起的标签页…',command=lambda:self.manage_projects_dialog(closed=True))
        menu.add_separator()
        menu.add_command(label='删除此项目（可恢复）',command=lambda:self.delete_projects([project_id]))
        menu.tk_popup(event.x_root,event.y_root)

    def project_action(self,action,**fields):
        self.stop_play()
        self.sync_service()
        try:
            result=self.dispatch('POST','/projects',{},dict(action=action,expected_document_id=self.doc.id,
                                  expected_revision=self.doc.revision,source='手动',**fields))[0]
            messages={'remove':'项目已删除 · 文件和历史保留，可从“管理项目 → 已删除”恢复。',
                      'close':'标签页已收起 · 工程文件、编号和历史版本不变，可从“项目管理 → 已收起”重新打开。',
                      'reopen':'标签页已重新打开。',
                      'use_version':'已选用此版本 · 当前版与其他迭代保留在“版本记录”。',
                      'undelete':'项目已恢复 · 原编号、工程文件和历史版本保留。',
                      'register':'已有工程已加入项目栏。'}
            self.status_label.config(text=messages.get(action,'项目已保留 · 可从项目栏切换；新动作请复制为新项目。'),fg=GREEN)
            manager=getattr(self,'project_manager',None)
            if manager and manager.dialog.winfo_exists():manager.refresh()
            return result
        except (OSError,ValueError,KeyError) as exc:
            messagebox.showerror('项目操作未完成',user_error(exc),parent=self.root)
            return None

    def fork_project_dialog(self):
        from tkinter import simpledialog
        name=simpledialog.askstring('复制为新项目','新项目名称（例如：角色 · 向左行走）：',
                                   initialvalue=self.doc.name+' · 新动作',parent=self.root)
        if name and name.strip():return self.project_action('fork',name=name.strip())

    def project_history_dialog(self):
        from .project_ui import HistoryDialog
        self.sync_service()
        try:
            entry=self.service.checkpoint_current()
            if entry is None:
                messagebox.showinfo('历史版本','当前没有已保存项目。先新建、添加或保存一个工程。',parent=self.root)
                return None
        except (OSError,ValueError) as exc:
            messagebox.showerror('历史版本',str(exc),parent=self.root)
            return None
        self.path=self.service.path
        self.saved_fingerprint=self.service.saved_fingerprint
        self.dirty=self.service.dirty
        self.refresh()
        return HistoryDialog(self)

    def compare_projects_dialog(self,project_ids=None):
        from .project_ui import ComparisonDialog
        self.sync_service()
        return ComparisonDialog(self,project_ids)

    def reference_dialog(self):
        from .reference_ui import ReferenceDialog
        existing = getattr(self, "reference_window", None)
        if existing and existing.dialog.winfo_exists():
            existing.dialog.lift()
            return existing
        self.reference_window = ReferenceDialog(self)
        return self.reference_window

    def apply_duration(self):
        try:
            self.apply([{"op": "frame_set", "duration_ms": self.duration_var.get()}], "修改帧时长")
        except tk.TclError:
            self.status_label.config(text="帧时长请输入 16–60000 的整数", fg="#f19493")

    def apply_opacity(self):
        try:
            self.apply([{"op": "layer_set", "opacity": self.opacity_var.get()}], "修改图层不透明度")
        except tk.TclError:
            self.status_label.config(text="不透明度请输入 0–255 的整数", fg="#f19493")

    def new_dialog(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("新建像素工程")
        place_dialog(dialog, self.root, 660, 510)
        dialog.configure(bg=PANEL)
        dialog.transient(self.root)
        body = tk.Frame(dialog, bg=PANEL, padx=24, pady=20)
        body.pack(fill="both", expand=True)
        self.label(body, "从一张画布开始", font=("Microsoft YaHei UI", 17, "bold")).pack(anchor="w")
        self.label(body, "选择常用尺寸，或设置自己的整数像素画布。", MUTED, SMALL).pack(anchor="w", pady=(5, 18))
        name, width, height = tk.StringVar(value="未命名作品"), tk.IntVar(value=48), tk.IntVar(value=48)
        presets = tk.Frame(body, bg=PANEL)
        presets.pack(fill="x")
        for i, (title, w, h) in enumerate([("图标 / 16×16", 16, 16), ("角色 / 32×48", 32, 48), ("精灵 / 64×64", 64, 64),
                                           ("瓦片素材 / 32×32", 32, 32), ("场景 / 320×180", 320, 180), ("场景 / 480×270", 480, 270)]):
            self.button(presets, title, lambda x=w, y=h: (width.set(x), height.set(y)), font=SMALL,
                        width=19, pady=10).grid(row=i//3, column=i%3, padx=(0, 7), pady=4)
        row = tk.Frame(body, bg=PANEL)
        row.pack(fill="x", pady=16)
        for title, var, size in [("名称", name, 22), ("宽", width, 5), ("高", height, 5)]:
            self.label(row, title, MUTED, SMALL).pack(side="left", padx=(0, 5))
            self._entry(row, var, size).pack(side="left", padx=(0, 12), ipady=5)
        visual = tk.Canvas(body, bg=BG, height=120, highlightthickness=0)
        visual.pack(fill="x")
        hint = self.label(body, "", MUTED, SMALL)
        hint.pack(anchor="w", pady=8)
        def update(*_):
            visual.delete("all")
            try:
                w, h = width.get(), height.get()
                Document(w, h)
                ratio = min(440/w, 80/h)
                x, y = (590-w*ratio)/2, (120-h*ratio)/2
                visual.create_rectangle(x, y, x+w*ratio, y+h*ratio, fill=FIELD, outline=ACCENT)
                visual.create_text(295, 60, text=f"{w} × {h} px", fill=FG, font=FONT)
                hint.config(text="透明底色 · 初始 1 图层 / 1 帧 · 可由人和 AI 继续编辑", fg=MUTED)
            except (ValueError, tk.TclError):
                hint.config(text="宽高请输入 1–512 的整数", fg="#f19493")
        for variable in (width, height):
            variable.trace_add("write", update)
        def create():
            try:
                doc = Document(width.get(), height.get(), name.get().strip() or "未命名作品")
                if self.project_action('new',width=doc.width,height=doc.height,name=doc.name):
                    dialog.destroy()
            except (ValueError, tk.TclError) as exc:
                hint.config(text=str(exc), fg="#f19493")
        self.button(body, "创建工程", create, True).pack(side="right", pady=(5, 0))
        update()

    def resize_dialog(self):
        self.stop_play()
        dialog = tk.Toplevel(self.root)
        dialog.title("调整画布 · 预览")
        place_dialog(dialog, self.root, 720, 540)
        dialog.configure(bg=PANEL)
        dialog.transient(self.root)
        base_id, revision = self.doc.id, self.doc.revision
        source = Document.from_dict(self.doc.to_dict())
        width, height = tk.IntVar(value=source.width), tk.IntVar(value=source.height)
        mode, anchor = tk.StringVar(value="扩展 / 裁剪"), tk.StringVar(value="居中")
        frame = tk.Frame(dialog, bg=PANEL, padx=22, pady=18)
        frame.pack(fill="both", expand=True)
        self.label(frame, "调整画布", font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w")
        self.label(frame, "作用于全部图层和帧。应用前可检查裁切或最近邻缩放的结果。", MUTED, SMALL).pack(anchor="w", pady=8)
        row = tk.Frame(frame, bg=PANEL)
        row.pack(fill="x", pady=10)
        for text, var in [("宽", width), ("高", height)]:
            self.label(row, text, MUTED, SMALL).pack(side="left", padx=(0, 5))
            self._entry(row, var, 5).pack(side="left", padx=(0, 12), ipady=5)
        self._option(row, mode, ["扩展 / 裁剪", "最近邻缩放"]).pack(side="left", padx=4)
        self._option(row, anchor, ["左上角", "居中", "底部居中"]).pack(side="left", padx=4)
        preview = tk.Label(frame, bg=BG)
        preview.pack(fill="both", expand=True)
        hint = self.label(frame, "", MUTED, SMALL)
        hint.pack(anchor="w", pady=10)
        plan, photo, job = [None], [None], [None]
        def update():
            job[0] = None
            plan[0] = None
            try:
                op = {"op": "sprite_scale" if mode.get() == "最近邻缩放" else "canvas_resize", "width": width.get(), "height": height.get()}
                if op["op"] == "canvas_resize":
                    op["anchor"] = {"左上角": "top_left", "居中": "center", "底部居中": "bottom_center"}[anchor.get()]
                proposed = Document.from_dict(source.to_dict())
                proposed.apply([op])
                im = proposed.preview(scale=1)
                ratio = min(620/im.width, 270/im.height, 12)
                photo[0] = ImageTk.PhotoImage(im.resize((max(1, int(im.width*ratio)), max(1, int(im.height*ratio))), Image.Resampling.NEAREST))
                preview.config(image=photo[0], text="")
                hint.config(text=f"{source.width} × {source.height}  →  {proposed.width} × {proposed.height} px  ·  {len(source.layers)} 图层 / {len(source.durations)} 帧", fg=MUTED)
                plan[0] = [op]
            except (ValueError, tk.TclError) as exc:
                preview.config(image="", text=str(exc), fg="#f19493", wraplength=600)
                hint.config(text="请检查尺寸或工程总像素限制", fg="#f19493")
        def schedule(*_):
            plan[0] = None
            if job[0]:
                dialog.after_cancel(job[0])
            job[0] = dialog.after(220, update)
        def commit():
            if self.doc.id != base_id or self.doc.revision != revision:
                messagebox.showinfo("工程已发生变化", "请重新打开画布预览，以当前工程为基础调整。", parent=dialog)
                return
            if plan[0] and not self.gesture and not self.path_points and self.apply(plan[0], "调整画布"):
                dialog.destroy()
        self.button(frame, "应用调整", commit, True).pack(anchor="e")
        for variable in (width, height, mode, anchor):
            variable.trace_add("write", schedule)
        def cleanup(e):
            if e.widget == dialog and job[0]:
                dialog.after_cancel(job[0])
                job[0] = None
        dialog.bind("<Destroy>", cleanup, add="+")
        dialog.update_idletasks()
        update()

    def export_dialog(self):
        self.stop_play()
        dialog = tk.Toplevel(self.root)
        dialog.title("导出游戏素材")
        place_dialog(dialog, self.root, 790, 610)
        dialog.configure(bg=PANEL)
        dialog.transient(self.root)
        # Export the document shown when the window opened, even if AI edits later.
        source = Document.from_dict(self.doc.to_dict())
        source_key = (self.doc.id, self.doc.revision)
        body = tk.Frame(dialog, bg=PANEL, padx=22, pady=18)
        body.pack(fill="both", expand=True)
        self.label(body, "导出游戏素材", font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w")
        snapshot_row = tk.Frame(body, bg=PANEL)
        snapshot_row.pack(fill="x", pady=(5, 9))
        snapshot_label = self.label(snapshot_row, "", MUTED, SMALL)
        snapshot_label.pack(side="left")
        refresh_button = self.button(snapshot_row, "刷新为当前工程", lambda: refresh_snapshot(), font=SMALL, pady=3)
        refresh_button.pack(side="right")
        kind = tk.StringVar(value="精灵表 + JSON")
        scale = tk.IntVar(value=1)
        columns = tk.IntVar(value=min(8, len(source.durations)))
        initial_tag = self.tag_var.get() if self.tag_var.get() in source.tags else "全部帧"
        tag = tk.StringVar(value=initial_tag)
        row = tk.Frame(body, bg=PANEL)
        row.pack(fill="x", pady=8)
        self._option(row, kind, ["透明 PNG", "精灵表 + JSON", "动画 GIF", "透明动图 WebP", "透明动图 APNG"]).pack(side="left")
        tag_choice = self._option(row, tag, ["全部帧", *source.tags])
        tag_choice.pack(side="left", padx=8)
        for title, var in [("倍数", scale), ("每行列数", columns)]:
            self.label(row, title, MUTED, SMALL).pack(side="left", padx=(8, 4))
            self._entry(row, var, 4).pack(side="left", ipady=5)
        format_row=tk.Frame(body,bg=PANEL)
        format_row.pack(fill='x',pady=(0,6))
        self.label(format_row,'图集格式',MUTED,SMALL).pack(side='left',padx=(0,8))
        sheet_format=tk.StringVar(value='原生 JSON')
        self._option(format_row,sheet_format,list(FORMAT_LABELS)).pack(side='left')
        self.label(body, "PNG 导出当前帧；动画按所选动作导出。精灵表附带帧坐标、时长和动作标签。", MUTED, SMALL).pack(anchor="w", pady=7)
        preview = tk.Label(body, bg=BG)
        preview.pack(fill="both", expand=True)
        hint = self.label(body, "", MUTED, SMALL, justify="left")
        hint.pack(anchor="w", pady=12)
        job, poll_job, photo, valid = [None], [None], [None], [False]
        def update():
            job[0], valid[0] = None, False
            try:
                k = {"透明 PNG": "png", "精灵表 + JSON": "sheet", "动画 GIF": "gif",
                     "透明动图 WebP": "webp", "透明动图 APNG": "apng"}[kind.get()]
                if k=='sheet' and not format_row.winfo_manager():format_row.pack(fill='x',after=row,pady=(0,6))
                elif k!='sheet' and format_row.winfo_manager():format_row.pack_forget()
                s, c = scale.get(), columns.get()
                if not 1 <= s <= 16 or not 1 <= c <= 256:
                    raise PixelError("导出倍数 1–16，每行列数 1–256")
                indexes = source.frame_indices(tag.get() if tag.get() in source.tags else None, playback=k in ("gif", "webp", "apng"))
                if k == "png":
                    indexes = [source.active_frame]
                w = source.width*s*(c if k == "sheet" else 1)
                h = source.height*s*((len(indexes)+c-1)//c if k == "sheet" else 1)
                if source.width*source.height*len(indexes)*s*s > 16_777_216 or w*h > 16_777_216:
                    raise PixelError("输出超过 16M 像素；请降低倍数或缩小动作范围")
                if k == "sheet":
                    shown = indexes[:min(32, max(c, 1)*4)]
                    im = contact_preview(source, shown, columns=min(c, len(shown)))
                elif k == "png":
                    im = source.preview(source.active_frame, scale=1)
                else:
                    im = contact_preview(source, indexes[:12], columns=4)
                ratio = min(max(1, preview.winfo_width()-10)/im.width, max(1, preview.winfo_height()-10)/im.height, 8)
                photo[0] = ImageTk.PhotoImage(im.resize((max(1, int(im.width*ratio)), max(1, int(im.height*ratio))), Image.Resampling.NEAREST))
                preview.config(image=photo[0], text="")
                desc_line = (
                    "布局预览含帧号；实际 PNG 精灵表保留透明背景且不含帧号。" if k == "sheet" else
                    "GIF 预览前 12 帧，采用二值透明和 10ms 时长精度（透明光晕推荐 WebP/APNG）。" if k == "gif" else
                    "无损全 RGBA 透明动画（完整保留半透明光晕与边缘柔和阴影）。" if k in ("webp", "apng") else
                    "保留 RGBA 透明通道。"
                )
                hint.config(text=f"输出：{w} × {h} px  ·  {len(indexes)} 帧  ·  {s}× 最近邻\n" + desc_line, fg=MUTED)
                if k=='sheet':
                    description=('PNG + Aseprite JSON + SpriteFrames.tres；一起放入 Godot，纹理过滤选最近邻。'
                        if FORMAT_LABELS[sheet_format.get()]=='godot' else 'PNG + '+sheet_format.get()+'；保留完整画布、毫秒时长与动作标签。')
                    hint.config(text=hint.cget('text')+'\n'+description)
                valid[0] = True
            except (ValueError, tk.TclError) as exc:
                hint.config(text=user_error(exc), fg=DANGER)
                preview.config(image="", text="请调整导出参数", fg=MUTED)
            export_button.config(state="normal" if valid[0] else "disabled")
        def schedule(*_):
            valid[0] = False
            export_button.config(state="disabled")
            if job[0]:
                dialog.after_cancel(job[0])
            job[0] = dialog.after(180, update)
        def export():
            if not valid[0]:
                return
            k = {"透明 PNG": "png", "精灵表 + JSON": "sheet", "动画 GIF": "gif",
                 "透明动图 WebP": "webp", "透明动图 APNG": "apng"}[kind.get()]
            chosen_tag = tag.get() if tag.get() in source.tags else None
            fmt = FORMAT_LABELS[sheet_format.get()] if k == "sheet" else "native"
            extension = ".gif" if k == "gif" else ".webp" if k == "webp" else ".png"
            path = filedialog.asksaveasfilename(
                parent=dialog,
                initialdir=WORKSPACE / "exports",
                initialfile=source.name + ("-sheet" if k == "sheet" else "") + extension,
                defaultextension=extension,
                filetypes=[(k.upper(), "*" + extension)],
            )
            if not path:
                return
            if any(p.exists() for p in export_paths(path, k, fmt)[1:]):
                if not messagebox.askyesno("覆盖图集配套文件", "对应的 JSON 或 Godot 资源已存在，是否同时覆盖这次导出的配套文件？", parent=dialog):
                    return
            try:
                check_sidecars(path, k, fmt)
                source.export(
                    path,
                    k,
                    scale=scale.get(),
                    columns=columns.get(),
                    tag=chosen_tag,
                    loop=True,
                    sheet_format=fmt,
                )
                self.status_label.config(text="已导出 · " + path, fg=GREEN)
                dialog.destroy()
            except (OSError, ValueError) as exc:
                messagebox.showerror("导出失败", user_error(exc), parent=dialog)
        export_button = self.button(body, "选择位置并导出", export, True)
        export_button.pack(anchor="e")
        def snapshot_status():
            stale = (self.doc.id, self.doc.revision) != source_key
            snapshot_label.config(text=("工程已更新 · 当前仍导出旧快照" if stale else "当前工程快照") +
                                  f" · {source.name} · r{source.revision}", fg="#ffb887" if stale else MUTED)
            refresh_button.config(state="normal" if stale else "disabled")
        def refresh_snapshot():
            nonlocal source, source_key
            source = Document.from_dict(self.doc.to_dict())
            source_key = (self.doc.id, self.doc.revision)
            menu = tag_choice["menu"]
            menu.delete(0, "end")
            for name in ["全部帧", *source.tags]:
                menu.add_command(label=name, command=tk._setit(tag, name))
            if tag.get() not in source.tags:
                tag.set("全部帧")
            if job[0]:
                dialog.after_cancel(job[0])
                job[0] = None
            update()
            snapshot_status()
        def poll():
            poll_job[0] = None
            snapshot_status()
            poll_job[0] = dialog.after(600, poll)
        for var in (kind, tag, scale, columns, sheet_format):
            var.trace_add("write", schedule)
        preview.bind("<Configure>", lambda e: schedule())
        def cleanup(e):
            if e.widget == dialog:
                for pending in (job, poll_job):
                    if pending[0]:
                        dialog.after_cancel(pending[0])
                        pending[0] = None
        dialog.bind("<Destroy>", cleanup, add="+")
        dialog.update_idletasks()
        update()
        poll()
        return dialog

    def automation_dialog(self, kind="float"):
        self.stop_play()
        return AutomationDialog(self, kind)

    def overview_dialog(self):
        self.stop_play()
        source = Document.from_dict(self.doc.to_dict())
        dialog = tk.Toplevel(self.root)
        dialog.title("动画总览 · 单击任意帧跳转")
        place_dialog(dialog, self.root, 820, 610)
        dialog.configure(bg=PANEL)
        dialog.transient(self.root)
        selected = self.tag_var.get() if self.tag_var.get() in self.doc.tags else None
        indices = source.frame_indices(selected)
        self.label(dialog, f"{selected or '全部动画'}   ·   {len(indices)} 帧   ·   {sum(source.durations[i] for i in indices)/1000:.2f} 秒",
                   font=("Microsoft YaHei UI", 12, "bold"), padx=16, pady=14).pack(anchor="w")
        self.label(dialog, "每页最多 48 帧；点击缩略图返回编辑。", MUTED, SMALL, padx=16).pack(anchor="w")
        controls = tk.Frame(dialog, bg=PANEL, padx=16, pady=10)
        controls.pack(side="bottom", fill="x")
        content = tk.Frame(dialog, bg=PANEL)
        content.pack(fill="both", expand=True)
        body = self._scroll_panel(content)
        page = [0]
        def show(delta=0):
            page[0] = max(0, min((len(indices)-1)//48, page[0]+delta))
            for child in body.winfo_children():
                child.destroy()
            dialog.photos = []
            for n, frame in enumerate(indices[page[0]*48:(page[0]+1)*48]):
                im = source.preview(frame, scale=1)
                ratio = min(90/im.width, 70/im.height)
                photo = ImageTk.PhotoImage(im.resize((max(1, int(im.width*ratio)), max(1, int(im.height*ratio))), Image.Resampling.NEAREST))
                dialog.photos.append(photo)
                def choose(f=frame):
                    if self.doc.id == source.id and self.doc.revision == source.revision:
                        self.select_frame(f)
                    else:
                        messagebox.showinfo("工程已发生变化", "请重新打开总览，查看最新动画帧。", parent=dialog)
                    dialog.destroy()
                self.button(body, f"{frame+1:02d}   {source.durations[frame]}ms", choose, image=photo, compound="top",
                            width=108, height=96, font=("Segoe UI", 9)).grid(row=n//6, column=n%6, padx=4, pady=4)
            page_label.config(text=f"{page[0]+1} / {(len(indices)-1)//48+1}")
        self.button(controls, "上一页", lambda: show(-1)).pack(side="left")
        self.button(controls, "下一页", lambda: show(1)).pack(side="left", padx=6)
        page_label = self.label(controls, "", MUTED)
        page_label.pack(side="right")
        show()

    def command_palette(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("命令中心 · 搜索工具和操作")
        place_dialog(dialog, self.root, 560, 510)
        dialog.configure(bg=PANEL)
        dialog.transient(self.root)
        self.label(dialog, "想做什么？", font=("Microsoft YaHei UI", 14, "bold"), padx=18, pady=14).pack(anchor="w")
        query = tk.StringVar()
        entry = self._entry(dialog, query)
        entry.pack(fill="x", padx=18, ipady=7)
        list_frame, listing = scrollable_widget(dialog, tk.Listbox, bg=BG, fg=FG,
            selectbackground="#354b70", relief="flat", activestyle="none", font=FONT)
        list_frame.pack(fill="both", expand=True, padx=18, pady=12)
        commands = [(f"{name}   [{key}]", lambda t=tool: self.choose_tool(t)) for tool, (name, key, _) in TOOL_INFO.items()]
        commands += [("适应画布  [F]", self.fit), ("另存为  [Ctrl Shift S]", self.save_as), ("新建工程", self.new_dialog),
                     ("像素质量体检", self.audit_dialog), ("自动按明度拆层", self.split_layers_quick),
                     ("图片像素化 · 预览 / 可编辑底稿", self.reference_dialog),
                     ("导出素材", self.export_dialog), ("调整画布", self.resize_dialog), ("多帧总览", self.overview_dialog),
                     ("自动化 · 起伏循环", lambda: self.automation_dialog("float")),
                     ("自动化 · 往返位移", lambda: self.automation_dialog("travel")),
                     ("自动化 · 批量帧时长", lambda: self.automation_dialog("duration")),
                     ("自动化 · 复制帧范围", lambda: self.automation_dialog("duplicate")),
                     ("自动化 · 批量描边", lambda: self.automation_dialog("outline")),
                     ("连接 AI / MCP", self.connection_dialog), ("使用指南与恢复", self.help_dialog)]
        filtered = []
        def update(*_):
            filtered[:] = [(name, cb) for name, cb in commands if query.get().lower() in name.lower()]
            listing.delete(0, "end")
            for name, _ in filtered:
                listing.insert("end", name)
            if filtered:
                listing.selection_set(0)
        def run(event=None):
            chosen = listing.curselection()
            if chosen:
                callback = filtered[chosen[0]][1]
                dialog.destroy()
                callback()
        query.trace_add("write", update)
        listing.bind("<Double-Button-1>", run)
        dialog.bind("<Return>", run)
        dialog.bind("<Escape>", lambda e: dialog.destroy())
        def arrow(event):
            if filtered:
                index = listing.curselection()[0] if listing.curselection() else 0
                index = max(0, min(len(filtered)-1, index + (1 if event.keysym == "Down" else -1)))
                listing.selection_clear(0, "end")
                listing.selection_set(index)
                listing.see(index)
            return "break"
        entry.bind("<Down>", arrow)
        entry.bind("<Up>", arrow)
        update()
        entry.focus_set()

    def audit_dialog(self):
        self.stop_play()
        dialog = tk.Toplevel(self.root)
        dialog.title("像素质量体检 · Pixel Audit")
        place_dialog(dialog, self.root, 620, 480)
        dialog.configure(bg=PANEL)
        dialog.transient(self.root)
        body = tk.Frame(dialog, bg=PANEL, padx=22, pady=18)
        body.pack(fill="both", expand=True)

        head = tk.Frame(body, bg=PANEL)
        head.pack(fill="x", pady=(0, 12))
        self.label(head, "像素质量体检", FG, ("Microsoft YaHei UI", 15, "bold")).pack(side="left")
        score_badge = tk.Label(head, text="--", bg=FIELD, fg=GREEN, font=("Segoe UI", 14, "bold"),
                               padx=14, pady=4, highlightthickness=1, highlightbackground=EDGE)
        score_badge.pack(side="right")

        cards = tk.Frame(body, bg=PANEL)
        cards.pack(fill="x", pady=(0, 12))
        stat_vars = {}
        stat_defs = [
            ("size", "画布 / 帧数"), ("colors", "独特色数"), ("layers", "主体 / FX 层"),
            ("orphans", "孤立杂点"), ("jaggies", "锯齿角落"), ("semi", "主体半透"),
        ]
        for idx, (key, caption) in enumerate(stat_defs):
            cards.columnconfigure(idx % 3, weight=1)
            card = tk.Frame(cards, bg=FIELD, padx=10, pady=8, highlightthickness=1, highlightbackground=EDGE)
            card.grid(row=idx // 3, column=idx % 3, sticky="nsew", padx=(0 if idx % 3 == 0 else 4, 0), pady=4)
            self.label(card, caption, MUTED, ("Microsoft YaHei UI", 8)).pack(anchor="w")
            val = self.label(card, "-", FG, ("Consolas", 11, "bold"))
            val.pack(anchor="w", pady=(3, 0))
            stat_vars[key] = val

        self.label(body, "诊断详情与修复建议", FG, ("Microsoft YaHei UI", 9, "bold")).pack(anchor="w", pady=(4, 6))
        notes = tk.Text(body, bg="#0c111b", fg=FG, height=7, relief="flat", padx=12, pady=10,
                        highlightthickness=1, highlightbackground=EDGE, wrap="word", font=SMALL)
        notes.pack(fill="both", expand=True)

        actions = tk.Frame(body, bg=PANEL)
        actions.pack(fill="x", pady=(12, 0))

        def refresh_report():
            report = audit_pixel_art(self.doc)
            score = report["score"]
            col = GREEN if score >= 90 else AMBER if score >= 70 else DANGER
            score_badge.config(text=f"{score} 分", fg=col, highlightbackground=col)
            stat_vars["size"].config(text=f"{report['width']}×{report['height']} · {report['frame_count']}f")
            stat_vars["colors"].config(text=str(report["unique_colors"]))
            subj_n = max(0, report["layer_count"] - report.get("fx_layers", 0))
            stat_vars["layers"].config(text=f"{subj_n} / {report.get('fx_layers', 0)}")
            stat_vars["orphans"].config(text=str(report["orphan_pixels"]), fg=AMBER if report["orphan_pixels"] else GREEN)
            stat_vars["jaggies"].config(text=str(report["jaggy_corners"]))
            stat_vars["semi"].config(text=str(report["semi_transparent_non_glow"]))
            notes.config(state="normal")
            notes.delete("1.0", "end")
            if not report["warnings"]:
                notes.insert("end", "✓ 当前像素主体清晰干净：无孤立噪点，未见异常半透脏边，特效/阴影层已自动豁免。")
            else:
                for w_msg in report["warnings"]:
                    notes.insert("end", f"• {w_msg}\n")
                if report["suggestions"]:
                    notes.insert("end", "\n建议：\n")
                    for s_msg in report["suggestions"]:
                        notes.insert("end", f"  → {s_msg}\n")
            notes.config(state="disabled")
            if report["orphan_pixels"]:
                clean_btn.config(state="normal", bg=ACCENT, fg=ACCENT_FG, highlightbackground=ACCENT)
            else:
                clean_btn.config(state="disabled", bg=FIELD, fg=MUTED, highlightbackground=EDGE)

        def fix_orphans():
            if self.apply([{"op": "cleanup", "despeckle": True, "dejag": False}], "清理孤立噪点"):
                refresh_report()

        clean_btn = self.button(actions, "一键清理主体孤立噪点", fix_orphans, True)
        clean_btn.pack(side="left")
        self.button(actions, "重新体检", refresh_report).pack(side="left", padx=8)
        self.button(actions, "关闭", dialog.destroy).pack(side="right")
        refresh_report()
        return dialog

    def split_layers_quick(self):
        self.apply([{"op": "split_layers", "mode": "by_luminance", "max_layers": 4, "keep_source": False}], "按明度拆层")

    def load_palette_preset(self):
        name = self.preset_var.get()
        if not self.apply([{"op": "palette_preset", "name": name, "remap": False}], f"加载色板 · {name}"):
            self.apply([{"op": "palette_add", "colors": PALETTES[name]}], f"追加色板 · {name}")

    def apply_blend_mode(self):
        mode = self.blend_mode_var.get()
        if mode != self.doc.layer().blend_mode:
            self.apply([{"op": "layer_set", "blend_mode": mode}], f"混合模式 · {mode}")

    def check_updates_dialog(self):
        import threading
        import webbrowser

        dialog = tk.Toplevel(self.root)
        dialog.title("检查新版本 · Pixel Loom")
        place_dialog(dialog, self.root, 500, 320)
        dialog.configure(bg=PANEL)
        dialog.transient(self.root)
        body = tk.Frame(dialog, bg=PANEL, padx=20, pady=18)
        body.pack(fill="both", expand=True)
        self.label(body, f"当前版本：v{__version__}", FG, ("Microsoft YaHei UI", 12, "bold")).pack(anchor="w")
        status_lbl = self.label(body, "正在检查 GitHub Releases 最新版本…", MUTED, SMALL)
        status_lbl.pack(anchor="w", pady=(8, 10))
        notes = tk.Text(body, bg="#0c111b", fg=FG, height=8, relief="flat", padx=10, pady=8,
                        highlightthickness=1, highlightbackground=EDGE, wrap="word", font=SMALL)
        notes.pack(fill="both", expand=True)
        actions = tk.Frame(body, bg=PANEL)
        actions.pack(fill="x", pady=(12, 0))
        open_btn = self.button(actions, "前往发布页", lambda: webbrowser.open("https://github.com/yangsir2077/pixel-loom/releases"), True)
        open_btn.pack(side="left")
        self.button(actions, "关闭", dialog.destroy).pack(side="right")

        def worker():
            res = check_update_status(RUNTIME, force=True)
            def apply_ui():
                if not dialog.winfo_exists():
                    return
                if res.get("error"):
                    status_lbl.config(text=res["error"], fg=AMBER)
                elif res.get("is_newer") and res.get("latest"):
                    lat = res["latest"]
                    status_lbl.config(text=f"发现新版本：v{lat['number']}（{lat['name']}）", fg=GREEN)
                    notes.config(state="normal")
                    notes.delete("1.0", "end")
                    notes.insert("end", lat.get("notes") or "")
                    notes.config(state="disabled")
                    target_url = lat.get("download_url") or lat.get("page_url") or res["releases_url"]
                    open_btn.config(command=lambda u=target_url: webbrowser.open(u))
                elif res.get("latest"):
                    status_lbl.config(text=f"当前已是最新版本（线上最新：v{res['latest']['number']}）", fg=GREEN)
                else:
                    status_lbl.config(text="暂未获取到发布版本记录", fg=MUTED)
            try:
                dialog.after(0, apply_ui)
            except tk.TclError:
                pass

        threading.Thread(target=worker, daemon=True).start()
        return dialog


class AutomationDialog:
    """A planned edit is bound to the exact document/revision shown in its preview."""
    LABELS = {"float": "起伏循环", "travel": "往返位移", "duration": "批量帧时长",
              "duplicate": "复制帧范围", "outline": "批量像素描边"}

    def __init__(self, editor, kind):
        self.editor, self.kind = editor, kind
        self.dialog = d = tk.Toplevel(editor.root)
        d.title("自动化工作台 · " + self.LABELS[kind])
        place_dialog(d, editor.root, 880, 660)
        d.minsize(780, 560)
        d.configure(bg=BG)
        d.transient(editor.root)
        self.job, self.ops, self.proposed = None, None, None
        self.animation_job, self.animation_index = None, 0
        self.base_id, self.base_revision = editor.doc.id, editor.doc.revision
        self.color = editor.color_index
        # Stable snapshot: another AI edit invalidates Apply instead of silently changing the plan.
        self.base = Document.from_dict(editor.doc.to_dict())
        head = tk.Frame(d, bg=PANEL, padx=20, pady=14)
        head.pack(fill="x")
        editor.label(head, self.LABELS[kind], font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w")
        editor.label(head, "调整参数实时预览，应用后作为一次编辑记录。", MUTED, SMALL).pack(anchor="w", pady=(5, 0))
        footer = tk.Frame(d, bg=PANEL, padx=18, pady=12)
        footer.pack(side="bottom", fill="x")
        self.apply_button = editor.button(footer, "应用到工程", self.commit, True)
        self.apply_button.pack(side="right")
        editor.button(footer, "取消", d.destroy).pack(side="right", padx=8)
        self.summary = editor.label(footer, "", MUTED, SMALL, justify="left")
        self.summary.pack(side="left")
        body = tk.Frame(d, bg=BG, padx=18, pady=16)
        body.pack(fill="both", expand=True)
        controls_outer = tk.Frame(body, bg=PANEL, width=235)
        controls_outer.pack(side="left", fill="y", padx=(0, 14))
        controls_outer.pack_propagate(False)
        controls = editor._scroll_panel(controls_outer)
        self.variables = {
            "first": tk.IntVar(value=editor.doc.active_frame+1), "last": tk.IntVar(value=editor.doc.active_frame+1),
            "count": tk.IntVar(value=8), "dx": tk.IntVar(value=0), "dy": tk.IntVar(value=2 if kind == "float" else 8),
            "duration": tk.IntVar(value=editor.doc.durations[editor.doc.active_frame]), "name": tk.StringVar(value=self.unique_tag("float" if kind == "float" else "travel"))}
        editor.label(controls, "参数", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w", pady=(0, 8))
        fields = [("新增帧数", "count"), ("X 偏移 / px", "dx"), ("Y 偏移 / px", "dy"), ("每帧 / ms", "duration"), ("动作名称", "name")] if kind in ("float", "travel") else [("起始帧", "first"), ("结束帧", "last")]
        if kind == "duration":
            fields.append(("每帧 / ms", "duration"))
        for label, key in fields:
            editor.label(controls, label, MUTED, SMALL).pack(anchor="w", pady=(5, 3))
            editor._entry(controls, self.variables[key]).pack(fill="x", ipady=4)
        target = f"当前图层：{editor.doc.layer().name}\n" if kind in ("float", "travel", "outline") else "全部图层\n"
        target += "只修改选区内像素" if editor.doc.selection and kind in ("float", "travel", "outline") else ""
        if kind in ("float", "travel"):
            target += "\n追加新帧；原始帧保留。\n超出画布的像素会被裁切。"
        if kind == "outline":
            target += "\n描边颜色：" + editor.doc.palette[editor.color_index]
        editor.label(controls, target, MUTED, ("Microsoft YaHei UI", 8), justify="left", wraplength=195).pack(anchor="w", pady=16)
        visual = tk.Frame(body, bg=BG)
        visual.pack(fill="both", expand=True)
        toolbar = tk.Frame(visual, bg=BG)
        toolbar.pack(fill="x", pady=(0, 10))
        self.preview_mode = tk.StringVar(value="帧总览")
        editor._option(toolbar, self.preview_mode, ["帧总览", "动画预览"], lambda _: self.switch_preview()).pack(side="left")
        self.play_label = editor.label(toolbar, "", MUTED, SMALL)
        self.play_label.pack(side="right")
        self.preview = tk.Label(visual, bg=BG, anchor="center")
        self.preview.pack(fill="both", expand=True)
        self.preview.bind("<Configure>", lambda e: self.draw_preview())
        for variable in self.variables.values():
            variable.trace_add("write", self.schedule)
        d.bind("<Escape>", lambda e: d.destroy())
        d.bind("<Destroy>", self.cleanup, add="+")
        d.update_idletasks()
        self.rebuild()

    def unique_tag(self, prefix):
        value, index = prefix, 2
        while value in self.editor.doc.tags:
            value, index = f"{prefix}-{index}", index+1
        return value

    def cleanup(self, event):
        if event.widget == self.dialog:
            for job in (self.job, self.animation_job):
                if job:
                    self.dialog.after_cancel(job)
            self.job = self.animation_job = None

    def schedule(self, *_):
        self.ops = None
        self.apply_button.config(state="disabled")
        if self.job:
            self.dialog.after_cancel(self.job)
        self.job = self.dialog.after(220, self.rebuild)

    def rebuild(self):
        self.job = None
        if self.animation_job:
            self.dialog.after_cancel(self.animation_job)
            self.animation_job = None
        try:
            values = {key: variable.get() for key, variable in self.variables.items()}
            values["first"] -= 1
            values["last"] -= 1
            self.ops = animation_plan(self.base, self.kind, color=self.color, **values)
            self.proposed = Document.from_dict(self.base.to_dict())
            self.proposed.apply(self.ops, label=self.LABELS[self.kind], source="手动")
            if self.kind in ("float", "travel"):
                self.preview_frames = list(range(len(self.base.durations), len(self.proposed.durations)))
            elif self.kind == "duplicate":
                self.preview_frames = list(range(values["last"]+1, values["last"]+2+values["last"]-values["first"]))
            else:
                self.preview_frames = list(range(values["first"], values["last"]+1))
            self.animation_index = 0
            total = sum(self.proposed.durations[i] for i in self.preview_frames)/1000
            self.summary.config(text=f"{len(self.preview_frames)} 帧 · {total:.2f} 秒 · 应用后可一次撤销\n总览前 16 帧；动画预览按真实时长播放。", fg=MUTED)
            self.apply_button.config(state="normal")
            self.switch_preview()
        except (PixelError, ValueError, tk.TclError) as exc:
            self.ops = None
            self.proposed = None
            self.preview.config(image="", text=str(exc), fg="#f19493", wraplength=440, font=FONT)
            self.summary.config(text="参数无效，请调整后查看预览。", fg="#f19493")
            self.apply_button.config(state="disabled")

    def draw_preview(self):
        if self.proposed is None:
            return
        if self.preview_mode.get() == "动画预览":
            frame = self.play_indices[self.animation_index % len(self.play_indices)]
            im = self.proposed.preview(frame, scale=1)
            self.play_label.config(text=f"第 {frame+1} 帧 · {self.proposed.durations[frame]}ms")
        else:
            im = contact_preview(self.proposed, self.preview_frames[:16])
            self.play_label.config(text="只读预览")
        width, height = max(1, self.preview.winfo_width()-8), max(1, self.preview.winfo_height()-8)
        ratio = min(width/im.width, height/im.height, 6)
        im = im.resize((max(1, int(im.width*ratio)), max(1, int(im.height*ratio))), Image.Resampling.NEAREST)
        self.photo = ImageTk.PhotoImage(im)
        self.preview.config(image=self.photo, text="")

    def switch_preview(self):
        if self.animation_job:
            self.dialog.after_cancel(self.animation_job)
            self.animation_job = None
        if not self.proposed:
            return
        self.play_indices = list(self.preview_frames)
        if self.kind == "travel" and len(self.play_indices) > 2:
            self.play_indices += self.play_indices[-2:0:-1]
        self.animation_index = 0
        self.draw_preview()
        if self.preview_mode.get() == "动画预览":
            self.animation_job = self.dialog.after(self.proposed.durations[self.play_indices[0]], self.tick)

    def tick(self):
        self.animation_job = None
        if not self.proposed or self.preview_mode.get() != "动画预览":
            return
        self.animation_index = (self.animation_index+1) % len(self.play_indices)
        self.draw_preview()
        self.animation_job = self.dialog.after(self.proposed.durations[self.play_indices[self.animation_index]], self.tick)

    def commit(self):
        if not self.ops:
            return False
        editor = self.editor
        if editor.doc.id != self.base_id or editor.doc.revision != self.base_revision:
            messagebox.showinfo("工程已发生变化", "你或 AI 已修改工程。请关闭此预览，重新打开自动化流程。", parent=self.dialog)
            return False
        if editor.gesture or editor.path_points:
            messagebox.showinfo("请先完成绘画", "完成当前笔画或路径后再应用。", parent=self.dialog)
            return False
        if editor.apply(self.ops, self.LABELS[self.kind]):
            if self.kind in ("float", "travel") and self.variables["name"].get().strip():
                editor.choose_tag(self.variables["name"].get().strip())
            self.dialog.destroy()
            return True
        return False
