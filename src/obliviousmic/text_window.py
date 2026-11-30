"""Private GUI child for text endpoints. All Tk calls stay on its main thread."""

import ctypes
import json
import queue
import sys
from ctypes import wintypes
from threading import Thread

from .text_hotkey import KeyboardHook
from .text_overlay import caption_text, endpoint_settings

LABELS = {
    "zh-CN": ("输入文本，回车发送", "已发送", "发送失败，请重试", "等待文本", "发送", "正在发送…"),
    "en": (
        "Type text, Enter to send",
        "Sent",
        "Send failed; try again",
        "Waiting for text",
        "Send",
        "Sending…",
    ),
    "ja": (
        "入力して Enter で送信",
        "送信済み",
        "送信できません。再試行してください",
        "テキスト待機中",
        "送信",
        "送信中…",
    ),
}


class NativeWindow:
    def __init__(self, root):
        self.root = root
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        for name, args, restype in (
            ("GetAncestor", [wintypes.HWND, wintypes.UINT], wintypes.HWND),
            ("GetForegroundWindow", [], wintypes.HWND),
            ("SetForegroundWindow", [wintypes.HWND], wintypes.BOOL),
            ("IsWindow", [wintypes.HWND], wintypes.BOOL),
            (
                "GetWindowThreadProcessId",
                [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)],
                wintypes.DWORD,
            ),
            ("AttachThreadInput", [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL], wintypes.BOOL),
            ("SetFocus", [wintypes.HWND], wintypes.HWND),
            (
                "SetWindowPos",
                [
                    wintypes.HWND,
                    wintypes.HWND,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                    wintypes.UINT,
                ],
                wintypes.BOOL,
            ),
        ):
            fn = getattr(self.user, name)
            fn.argtypes, fn.restype = args, restype
        self.kernel.GetCurrentThreadId.restype = wintypes.DWORD
        self.handle = self.user.GetAncestor(root.winfo_id(), 2)
        self.previous = None
        self.rounded_size = None

    def round_corners(self, width, height, radius):
        size = (width, height, radius)
        if size == self.rounded_size:
            return
        gdi = ctypes.WinDLL("gdi32", use_last_error=True)
        gdi.CreateRoundRectRgn.argtypes = [ctypes.c_int] * 6
        gdi.CreateRoundRectRgn.restype = wintypes.HANDLE
        gdi.DeleteObject.argtypes, gdi.DeleteObject.restype = [wintypes.HANDLE], wintypes.BOOL
        self.user.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HANDLE, wintypes.BOOL]
        self.user.SetWindowRgn.restype = ctypes.c_int
        region = gdi.CreateRoundRectRgn(0, 0, width + 1, height + 1, radius * 2, radius * 2)
        if region:
            if self.user.SetWindowRgn(self.handle, region, True):
                self.rounded_size = size  # Windows now owns the region.
            else:
                gdi.DeleteObject(region)

    def place(self, x, y, width, height):
        self.user.SetWindowPos(self.handle, None, x, y, width, height, 0x14)

    def style(self, no_activate, click_through):
        get = (
            self.user.GetWindowLongPtrW
            if ctypes.sizeof(ctypes.c_void_p) == 8
            else self.user.GetWindowLongW
        )
        set = (
            self.user.SetWindowLongPtrW
            if ctypes.sizeof(ctypes.c_void_p) == 8
            else self.user.SetWindowLongW
        )
        get.argtypes, get.restype = [wintypes.HWND, ctypes.c_int], ctypes.c_ssize_t
        set.argtypes, set.restype = (
            [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t],
            ctypes.c_ssize_t,
        )
        value = get(self.handle, -20)
        value = value | 0x08000000 if no_activate else value & ~0x08000000
        value = value | 0x20 if click_through else value & ~0x20
        ctypes.set_last_error(0)
        old = set(self.handle, -20, value)
        if not old and ctypes.get_last_error():
            raise ctypes.WinError(ctypes.get_last_error())
        applied = get(self.handle, -20)
        return {"no_activate": bool(applied & 0x08000000), "click_through": bool(applied & 0x20)}

    def activate(self, entry):
        foreground = self.user.GetForegroundWindow()
        if foreground != self.handle:
            self.previous = foreground
        self.root.deiconify()
        self.root.lift()
        self.root.update_idletasks()
        current = self.kernel.GetCurrentThreadId()
        target = self.user.GetWindowThreadProcessId(foreground, None) if foreground else current
        attached = bool(target != current and self.user.AttachThreadInput(current, target, True))
        try:
            self.user.SetForegroundWindow(self.handle)
            entry.focus_force()
            self.user.SetFocus(entry.winfo_id())
        finally:
            if attached:
                self.user.AttachThreadInput(current, target, False)

    def hide(self):
        restore = self.user.GetForegroundWindow() == self.handle
        self.root.withdraw()
        if restore and self.previous and self.user.IsWindow(self.previous):
            self.user.SetForegroundWindow(self.previous)

    def composing(self, entry):
        api = ctypes.WinDLL("imm32", use_last_error=True)
        api.ImmGetContext.argtypes, api.ImmGetContext.restype = [wintypes.HWND], wintypes.HANDLE
        api.ImmGetCompositionStringW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        api.ImmGetCompositionStringW.restype = wintypes.LONG
        api.ImmReleaseContext.argtypes = [wintypes.HWND, wintypes.HANDLE]
        handle = api.ImmGetContext(entry.winfo_id())
        if not handle:
            return False
        try:
            return api.ImmGetCompositionStringW(handle, 8, None, 0) > 0
        finally:
            api.ImmReleaseContext(entry.winfo_id(), handle)


def main():
    import tkinter as tk

    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    first = sys.stdin.readline(1048577)
    if not first or len(first) > 1048576:
        return
    init = json.loads(first)
    kind, endpoint = init["kind"], init["endpoint"]
    config = endpoint_settings(kind, init["config"])
    is_input = kind == "core.text_source"
    labels = LABELS[config["overlay_language"]]
    root = tk.Tk()
    root.withdraw()
    root.title("ObliviousMic · " + ("Input" if is_input else "Captions") + " · " + endpoint)
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-alpha", config["overlay_opacity"])
    background, foreground, muted = "#292929", "#f2f2f2", "#929292"
    root.configure(bg=background)
    root.minsize(200, 50)
    surface = tk.Canvas(root, bg=background, highlightthickness=0, borderwidth=0)
    surface.pack(fill="both", expand=True)
    drag_handle = tk.Frame(surface, name="drag_handle", bg="#202020", cursor="fleur")
    drag_handle.place(x=1, y=1, relwidth=1, width=-2, height=16)
    body = tk.Frame(surface, bg=background)
    body.place(x=18, y=19, relwidth=1, width=-36, relheight=1, height=-23)
    inbox = queue.Queue(maxsize=64)
    state = {"pending": None, "next_id": 0, "sent": 0, "entries": [], "hidden": False, "text": None}
    hook = None
    native = None

    def send_status(status, **extra):
        print(
            json.dumps(
                {
                    "state": status,
                    "visible": bool(root.winfo_ismapped()),
                    "x": root.winfo_x(),
                    "y": root.winfo_y(),
                    "width": root.winfo_width(),
                    "height": root.winfo_height(),
                    "opacity": config["overlay_opacity"],
                    "sent": state["sent"],
                    **extra,
                }
            ),
            flush=True,
        )

    def hide():
        state["hidden"] = True
        native.hide()
        send_status("hidden")

    close = tk.Canvas(
        surface, width=16, height=16, bg="#202020", highlightthickness=0, cursor="hand2"
    )
    close.place(relx=1, x=-12, y=1, anchor="ne")
    close.create_line(5, 5, 11, 11, fill=muted, width=1.5, tags="icon")
    close.create_line(11, 5, 5, 11, fill=muted, width=1.5, tags="icon")
    close.bind("<Enter>", lambda _e: close.itemconfigure("icon", fill=foreground))
    close.bind("<Leave>", lambda _e: close.itemconfigure("icon", fill=muted))
    close.bind("<ButtonRelease-1>", lambda _e: hide())
    font = ("Microsoft YaHei UI", config["overlay_font_size"])
    if is_input:
        row = tk.Frame(body, bg=background)
        row.pack(fill="both", expand=True)
        send_button = tk.Canvas(
            row, width=36, height=36, bg=background, highlightthickness=0, cursor="hand2"
        )
        send_button.pack(side="right", padx=(14, 0))

        def update_send_button(hover=False):
            available = bool(input_text.get().strip()) and state["pending"] is None
            send_button.delete("all")
            send_button.create_oval(
                1,
                1,
                35,
                35,
                fill=("#ffffff" if hover else "#ededed") if available else "#3b3b3b",
                outline="",
            )
            ink = "#242424" if available else "#797979"
            if state["pending"] is not None:
                for x in (12, 18, 24):
                    send_button.create_oval(x - 1, 17, x + 1, 19, fill=ink, outline="")
            else:
                send_button.create_line(18, 26, 18, 11, fill=ink, width=2)
                send_button.create_line(12, 17, 18, 11, 24, 17, fill=ink, width=2)

        input_text = tk.StringVar(root)
        field = tk.Entry(
            row,
            textvariable=input_text,
            font=font,
            bg=background,
            readonlybackground=background,
            fg=foreground,
            insertbackground=foreground,
            selectbackground="#505050",
            selectforeground=foreground,
            highlightthickness=0,
            borderwidth=0,
            relief="flat",
        )
        field.pack(side="left", fill="both", expand=True)
        placeholder = tk.Label(
            field,
            text=labels[0],
            font=("Microsoft YaHei UI", min(config["overlay_font_size"], 12)),
            bg=background,
            fg=muted,
            takefocus=0,
        )

        def update_placeholder(*_args):
            if input_text.get():
                placeholder.place_forget()
            else:
                placeholder.place(x=4, rely=0.5, anchor="w")
            update_send_button()

        input_text.trace_add("write", update_placeholder)
        update_placeholder()
        placeholder.bind("<Button-1>", lambda _e: field.focus_set())
        hint = tk.Label(
            body,
            text=labels[2],
            font=("Segoe UI", 9),
            bg=background,
            fg="#e9aaa5",
            takefocus=0,
        )

        def show_error():
            hint.pack(fill="x", pady=(4, 0))
            fit_input_height()

        def fit_input_height():
            # A single-line entry must not stretch into a large empty panel.
            root.update_idletasks()
            content = max(field.winfo_reqheight(), send_button.winfo_reqheight())
            if hint.winfo_manager():
                content += hint.winfo_reqheight() + 4
            height = max(50, min(config["overlay_height"], content + 23))
            root.geometry(f"{root.winfo_width()}x{height}")

        def submit(_event=None):
            if native.composing(field):
                return None  # Enter confirms an IME candidate before it sends a sentence.
            text = field.get().strip()
            if state["pending"] is None and text:
                if len(text) > 16384:
                    show_error()
                    return "break"
                state["next_id"] += 1
                state["pending"] = state["next_id"]
                field.configure(state="readonly")
                hint.pack_forget()
                fit_input_height()
                update_send_button()
                print(
                    json.dumps(
                        {"action": "submit", "request_id": state["pending"], "text": text},
                        ensure_ascii=True,
                    ),
                    flush=True,
                )
            return "break"

        send_button.bind("<Enter>", lambda _e: update_send_button(True))
        send_button.bind("<Leave>", lambda _e: update_send_button())
        send_button.bind("<ButtonRelease-1>", submit)
        field.bind("<Return>", submit)
        field.bind("<KP_Enter>", submit)
        field.bind("<Escape>", lambda _e: hide() or "break")
    else:
        field = tk.Text(
            body,
            font=font,
            bg=background,
            fg=foreground,
            wrap="word",
            borderwidth=0,
            highlightthickness=0,
            takefocus=0,
            spacing1=0,
            spacing3=4,
            padx=0,
            pady=0,
        )
        field.pack(fill="both", expand=True)
        field.configure(state="disabled")
        state["caption_height_limit"] = config["overlay_height"]

        def fit_caption_height():
            root.update_idletasks()
            lines = field.count("1.0", "end", "displaylines")
            line_count = max(1, lines[0] if lines else 1) if state["text"] else 0
            line_height = int(root.tk.call("font", "metrics", font, "-linespace")) + 4
            height = max(50, min(state["caption_height_limit"], line_count * line_height + 23))
            if height != root.winfo_height():
                root.geometry(f"{root.winfo_width()}x{height}")

        grip = tk.Label(
            surface,
            text="⋰",
            font=("Segoe UI", 10),
            bg=background,
            fg="#737373",
            cursor="size_nw_se",
            takefocus=0,
        )
        grip.place(relx=1, rely=1, x=-6, y=-1, anchor="se")
        sizing = {}
        grip.bind(
            "<Button-1>",
            lambda e: sizing.update(
                x=e.x_root, y=e.y_root, w=root.winfo_width(), h=root.winfo_height()
            ),
        )

        def resize_caption(event):
            state["caption_height_limit"] = max(50, sizing["h"] + event.y_root - sizing["y"])
            root.geometry(
                f"{max(200, sizing['w'] + event.x_root - sizing['x'])}"
                f"x{state['caption_height_limit']}"
            )
            root.after_idle(fit_caption_height)

        grip.bind("<B1-Motion>", resize_caption)
    drag = {}
    for widget in (surface, drag_handle):
        widget.bind(
            "<Button-1>",
            lambda e: drag.update(x=e.x_root - root.winfo_x(), y=e.y_root - root.winfo_y()),
        )
        widget.bind(
            "<B1-Motion>",
            lambda e: native.place(
                e.x_root - drag["x"], e.y_root - drag["y"], root.winfo_width(), root.winfo_height()
            ),
        )
    root.protocol("WM_DELETE_WINDOW", hide)
    screen_width, screen_height = root.winfo_screenwidth(), root.winfo_screenheight()
    width, height = (
        min(config["overlay_width"], screen_width),
        min(config["overlay_height"], screen_height),
    )
    if is_input:
        height = max(50, min(height, max(field.winfo_reqheight(), 36) + 23))
    x = (screen_width - width) // 2 if config["overlay_x"] == -1 else config["overlay_x"]
    y = screen_height - height - 70 if config["overlay_y"] == -1 else config["overlay_y"]
    root.geometry(f"{width}x{height}{x:+d}{y:+d}")
    root.update_idletasks()
    native = NativeWindow(root)
    native.user.GetSystemMetrics.argtypes = [ctypes.c_int]
    native.user.GetSystemMetrics.restype = ctypes.c_int
    left, top, virtual_width, virtual_height = (
        native.user.GetSystemMetrics(i) for i in (76, 77, 78, 79)
    )
    x = max(left, min(x, left + virtual_width - width))
    y = max(top, min(y, top + virtual_height - height))
    native.place(x, y, width, height)
    styles = native.style(not is_input, not is_input and config["overlay_click_through"])

    def draw_surface(_event=None):
        width, height = root.winfo_width(), root.winfo_height()
        radius = min(20, height // 3)
        body.place_configure(
            y=19,
            width=-36,
            height=-23,
        )
        surface.delete("border")
        surface.create_polygon(
            radius,
            1,
            width - radius,
            1,
            width - 1,
            1,
            width - 1,
            radius,
            width - 1,
            height - radius,
            width - 1,
            height - 1,
            width - radius,
            height - 1,
            radius,
            height - 1,
            1,
            height - 1,
            1,
            height - radius,
            1,
            radius,
            1,
            1,
            smooth=True,
            splinesteps=24,
            fill=background,
            outline="#484848",
            tags="border",
        )
        surface.tag_lower("border")
        native.round_corners(width, height, radius)
        if not is_input and state.get("caption_layout_width") != width:
            state["caption_layout_width"] = width
            root.after_idle(fit_caption_height)

    root.bind("<Configure>", lambda e: draw_surface() if e.widget is root else None)
    draw_surface()

    def put(value):
        try:
            inbox.put_nowait(value)
        except queue.Full:
            # Only complete caption snapshots may be coalesced.
            if value.get("action") == "captions":
                try:
                    inbox.get_nowait()
                except queue.Empty:
                    pass
                inbox.put_nowait(value)

    def show():
        state["hidden"] = False
        if is_input:
            native.activate(field)
        else:
            root.deiconify()
            native.style(True, config["overlay_click_through"])
        send_status("visible", **styles)

    def toggle():
        hide() if root.winfo_ismapped() else show()

    def reader():
        try:
            while line := sys.stdin.readline(1048577):
                if len(line) > 1048576:
                    break
                value = json.loads(line)
                if isinstance(value, dict):
                    put(value)
        except (ValueError, OSError):
            pass
        finally:
            # Ensure EOF wins over any full queue of obsolete display updates.
            while True:
                try:
                    inbox.get_nowait()
                except queue.Empty:
                    break
            put({"action": "shutdown"})

    def tick():
        while True:
            try:
                value = inbox.get_nowait()
            except queue.Empty:
                break
            action = value.get("action")
            if action == "shutdown":
                root.destroy()
                return
            if action == "toggle":
                toggle()
            elif action == "show":
                show()
            elif action == "hide":
                hide()
            elif action == "captions" and not is_input:
                state["entries"] = value["entries"]
            elif action == "ack" and value.get("request_id") == state["pending"]:
                field.configure(state="normal")
                state["pending"] = None
                update_send_button()
                if value.get("accepted"):
                    field.delete(0, "end")
                    state["sent"] += 1
                    hint.pack_forget()
                    fit_input_height()
                    if config["overlay_hide_after_send"]:
                        hide()
                    else:
                        send_status("visible")
                else:
                    show_error()
        if not is_input:
            text = caption_text(
                state["entries"], config["overlay_max_sentences"], config["overlay_display_seconds"]
            )
            if text != state["text"]:
                state["text"] = text
                field.configure(state="normal")
                field.delete("1.0", "end")
                field.insert("1.0", text)
                field.see("end")
                field.configure(state="disabled")
                fit_caption_height()
                send_status("displayed", retained_sentences=len(text.splitlines()), **styles)
        root.after(20, tick)

    try:
        hook = KeyboardHook(config["overlay_hotkey"], lambda: put({"action": "toggle"}))
        send_status("ready", hook_registered=bool(hook and hook.handle), **styles)
        Thread(target=reader, name="obmic-text-window-input", daemon=True).start()
        if not is_input or not config["overlay_start_hidden"]:
            show()
        root.after(20, tick)
        root.mainloop()
    except Exception as error:
        print(
            json.dumps(
                {"state": "error", "error": getattr(error, "code", "text_overlay_unavailable")}
            ),
            flush=True,
        )
    finally:
        if hook:
            hook.close()
