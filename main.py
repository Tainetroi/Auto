"""
AutoGUI Wizard — main.py (Bản cập nhật kéo thả thay đổi thứ tự các bước)
"""

import customtkinter as ctk
from tkinter import messagebox, simpledialog
from PIL import Image, ImageGrab
import mss
import time
import os
import threading
import queue

from automation import AutomationEngine, AutomationStep

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# ─── Crop overlay ─────────────────────────────────────────────────────────────

class CropWindow(ctk.CTkToplevel):
    def __init__(self, screenshot: Image.Image, callback):
        super().__init__()
        self.screenshot = screenshot
        self.callback = callback
        self.attributes("-fullscreen", True)
        self.attributes("-alpha", 0.5)
        self.configure(fg_color="black")

        self.canvas = ctk.CTkCanvas(self, cursor="crosshair", bg="black", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)

        from PIL import ImageTk
        self._tk_img = ImageTk.PhotoImage(screenshot)
        self.canvas.create_image(0, 0, anchor="nw", image=self._tk_img)

        self.start = None
        self.rect_id = None
        self.canvas.bind("<ButtonPress-1>",   self._press)
        self.canvas.bind("<B1-Motion>",        self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.bind("<Escape>", lambda e: self.destroy())

        ctk.CTkLabel(self, text="Kéo để chọn vùng template — ESC hủy",
                     fg_color="gray20", text_color="white").place(relx=0.5, rely=0.02, anchor="n")

    def _press(self, e):
        self.start = (e.x, e.y)
        if self.rect_id:
            self.canvas.delete(self.rect_id)

    def _drag(self, e):
        if not self.start: return
        if self.rect_id: self.canvas.delete(self.rect_id)
        self.rect_id = self.canvas.create_rectangle(*self.start, e.x, e.y,
                                                     outline="#00d4ff", width=2, dash=(4,2))

    def _get_target_idx(self, y):
        # Ước tính vị trí dòng dựa trên tọa độ Y của chuột trong ScrollableFrame
        # Mỗi hàng frame cao khoảng 34px (30px button + 4px padding)
        idx = y // 34
        if idx < 0: return 0
        if idx >= len(self.steps_data): return len(self.steps_data) - 1
        return idx

    def _release(self, e):
        if not self.start: return
        x1, y1 = self.start
        x2, y2 = e.x, e.y
        self.destroy()
        if abs(x2-x1) > 10 and abs(y2-y1) > 10:
            self.callback(self.screenshot.crop((min(x1,x2), min(y1,y2), max(x1,x2), max(y1,y2))))


# ─── Floating pause dialog ────────────────────────────────────────────────────

class PauseDialog(ctk.CTkToplevel):
    def __init__(
        self,
        parent,
        step_name: str,
        wait_seconds: float,
        resume_event: threading.Event,
        stop_event: threading.Event,
    ):
        super().__init__(parent)
        self.step_name    = step_name
        self.wait_seconds = int(wait_seconds)
        self.resume_event = resume_event
        self.stop_event   = stop_event
        self._remaining   = self.wait_seconds
        self._timer_id    = None
        self._confirmed   = False   

        self.title("⏸  Bước thủ công — chờ xác nhận")
        self.geometry("420x320")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.lift()
        self.focus_force()
        self.protocol("WM_DELETE_WINDOW", lambda: None)   

        ctk.CTkLabel(self, text="⏸  Bước thủ công", font=ctk.CTkFont(size=16, weight="bold")).pack(pady=(20, 4))
        ctk.CTkLabel(self, text=step_name, text_color="#4fc3f7", font=ctk.CTkFont(size=13)).pack(pady=(0, 12))

        self.status_label = ctk.CTkLabel(self, text="👆  Hãy thực hiện thao tác thủ công,\nrồi bấm Xác nhận khi sẵn sàng.", justify="center", text_color="gray80")
        self.status_label.pack(pady=(0, 8))

        self.progress = ctk.CTkProgressBar(self, width=340, height=14, corner_radius=7)
        self.progress.set(1.0)
        self.progress.pack(pady=(0, 4))
        self.progress.pack_forget()   

        self.countdown_label = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=22, weight="bold"), text_color="#ffb300")
        self.countdown_label.pack(pady=(0, 12))

        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.pack(pady=(0, 16))

        self.confirm_btn = ctk.CTkButton(
            btn_frame,
            text="✅  Xác nhận & Bắt đầu đếm" if self.wait_seconds > 0 else "✅  Xác nhận & Tiếp tục",
            height=42, width=200, fg_color="#2e7d32", hover_color="#1b5e20", font=ctk.CTkFont(size=14),
            command=self._on_confirm,
        )
        self.confirm_btn.pack(side="left", padx=(0, 8))

        self.stop_btn = ctk.CTkButton(
            btn_frame, text="⏹  Dừng hẳn", height=42, width=110, fg_color="#7b1313", hover_color="#5c0f0f", font=ctk.CTkFont(size=13),
            command=self._on_stop,
        )
        self.stop_btn.pack(side="left")
        
        self.grab_set()

    def _on_confirm(self):
        if self._confirmed: return
        self._confirmed = True
        self.confirm_btn.configure(state="disabled")

        if self.wait_seconds <= 0:
            self._resume()
            return

        self.status_label.configure(text="⏳  Đang đếm ngược, automation sẽ tiếp tục sau...")
        self.progress.pack(pady=(0, 4))
        self._tick()

    def _tick(self):
        if self._remaining > 0:
            frac = self._remaining / self.wait_seconds
            self.progress.set(frac)
            self.countdown_label.configure(text=f"{self._remaining}s")
            self._remaining -= 1
            self._timer_id = self.after(1000, self._tick)
        else:
            self.progress.set(0.0)
            self.countdown_label.configure(text="0s")
            self.after(300, self._resume)

    def _resume(self):
        if self._timer_id: self.after_cancel(self._timer_id)
        self.resume_event.set()
        self.grab_release()
        self.destroy()

    def _on_stop(self):
        if self._timer_id: self.after_cancel(self._timer_id)
        self.stop_event.set()
        self.grab_release()
        self.destroy()


# ─── Project manager dialog ───────────────────────────────────────────────────

class ProjectManagerDialog(ctk.CTkToplevel):
    def __init__(self, parent, projects: list[str], on_open, on_delete):
        super().__init__(parent)
        self.title("Quản lý Project")
        self.geometry("400x480")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.on_open   = on_open
        self.on_delete = on_delete
        self.projects  = list(projects)

        ctk.CTkLabel(self, text="📂  Danh sách Project", font=ctk.CTkFont(size=16, weight="bold")).pack(pady=(16,8))
        self.scroll = ctk.CTkScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True, padx=16, pady=4)
        self._render_list()
        ctk.CTkButton(self, text="Đóng", command=self.destroy, fg_color="transparent", border_width=1).pack(pady=12)

    def _render_list(self):
        for w in self.scroll.winfo_children(): w.destroy()
        if not self.projects:
            ctk.CTkLabel(self.scroll, text="Chưa có project nào.", text_color="gray").pack(pady=20)
            return
        for name in self.projects:
            row = ctk.CTkFrame(self.scroll, fg_color=("gray17","gray17"), corner_radius=8)
            row.pack(fill="x", pady=4, padx=2)
            ctk.CTkLabel(row, text=f"📄  {name}", anchor="w").pack(side="left", padx=12, pady=8, fill="x", expand=True)
            ctk.CTkButton(row, text="Mở", width=60, height=30, command=lambda n=name: self._open(n)).pack(side="left", padx=4)
            ctk.CTkButton(row, text="Xóa", width=60, height=30, fg_color="#7b1313", hover_color="#5c0f0f", command=lambda n=name: self._delete(n)).pack(side="left", padx=(0,8))

    def _open(self, name):
        self.destroy()
        self.on_open(name)

    def _delete(self, name):
        if messagebox.askyesno("Xác nhận xóa", f"Xóa project '{name}'?", parent=self):
            self.on_delete(name)
            self.projects.remove(name)
            self._render_list()


# ─── Main App ─────────────────────────────────────────────────────────────────

class AutoGUIApp:
    def __init__(self):
        self.root = ctk.CTk()
        self.root.title("AutoGUI Wizard")
        import os, sys
        icon_path = os.path.join(getattr(sys, '_MEIPASS', os.path.dirname(__file__)), 'icon.ico')
        if os.path.exists(icon_path):
            self.root.iconbitmap(icon_path)
        self.root.geometry("1120x800")
        self.root.minsize(900, 650)

        self.gui_queue = queue.Queue()

        self.engine = AutomationEngine(
            log_callback=self._on_step_log,
            pause_callback=self._on_pause,
        )
        self.steps_data: list[dict] = []
        self.current_step: int = 0
        self.current_template_img: Image.Image | None = None
        self._editing_idx: int | None = None
        self._step_log: list[tuple] = []
        
        self.loop_count_var = None      
        self.loop_entry = None          
        
        # Biến phục vụ tính năng kéo thả vị trí bước
        self._drag_start_idx = None
        self._drag_ghost_label = None

        self._build_ui()
        self._check_gui_queue()

    def _build_ui(self):
        hdr = ctk.CTkFrame(self.root, fg_color="transparent")
        hdr.pack(fill="x", padx=30, pady=(20,0))
        ctk.CTkLabel(hdr, text="AutoGUI Wizard", font=ctk.CTkFont(size=26, weight="bold")).pack(side="left")
        
        proj_f = ctk.CTkFrame(hdr, fg_color="transparent")
        proj_f.pack(side="right")
        ctk.CTkButton(proj_f, text="💾 Lưu", width=90, command=self._save_project).pack(side="left", padx=4)
        ctk.CTkButton(proj_f, text="📂 Projects", width=110, command=self._open_project_manager).pack(side="left", padx=4)
        
        self.main_frame = ctk.CTkFrame(self.root)
        self.main_frame.pack(fill="both", expand=True, padx=30, pady=15)
        self._render_home()

    def _clear_main(self):
        for w in self.main_frame.winfo_children(): w.destroy()

    def _render_home(self):
        self._clear_main()
        self.current_step = 0
        ctk.CTkLabel(self.main_frame, text="Chào mừng đến AutoGUI Wizard!", font=ctk.CTkFont(size=22)).pack(pady=(60,8))
        ctk.CTkLabel(self.main_frame, text="Tạo chuỗi thao tác tự động bằng cách chụp/chọn ảnh từng bước.", text_color="gray").pack(pady=(0,40))
        ctk.CTkButton(self.main_frame, text="🚀 Bắt Đầu Quy Trình Mới", height=56, font=ctk.CTkFont(size=18), command=self._new_workflow).pack(pady=10)
        
        projects = self.engine.list_projects()
        if projects:
            ctk.CTkLabel(self.main_frame, text="Hoặc mở project đã lưu:", text_color="gray").pack(pady=(30,6))
            for p in projects[-5:]:
                ctk.CTkButton(self.main_frame, text=f"📄 {p}", fg_color="transparent", border_width=1, height=38, command=lambda n=p: self._load_named_project(n)).pack(pady=3)

    def _render_step_editor(self):
        self._clear_main()
        outer = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        outer.pack(fill="both", expand=True)

        left = ctk.CTkFrame(outer, width=230)
        left.pack(side="left", fill="y", padx=(0,16))
        left.pack_propagate(False)
        ctk.CTkLabel(left, text="📋 Các bước (Kéo giữ để xếp lại)", font=ctk.CTkFont(size=13, weight="bold"), text_color="gray").pack(pady=10)
        
        self.steps_scroll = ctk.CTkScrollableFrame(left, fg_color="transparent")
        self.steps_scroll.pack(fill="both", expand=True)
        self._refresh_step_list()
        ctk.CTkButton(left, text="+ Thêm bước mới", height=36, fg_color="transparent", border_width=1, command=self._add_new_step).pack(side="bottom", fill="x", padx=8, pady=8)

        right = ctk.CTkScrollableFrame(outer, fg_color="transparent")
        right.pack(side="right", fill="both", expand=True)

        title_text = f"Đang sửa bước {self._editing_idx + 1}" if self._editing_idx is not None else f"Bước {self.current_step}"
        ctk.CTkLabel(right, text=title_text, font=ctk.CTkFont(size=19, weight="bold"), text_color="#4fc3f7" if self._editing_idx is not None else "white").pack(anchor="w", pady=(0,12))

        self.capture_section = ctk.CTkFrame(right, fg_color="transparent")
        self.capture_section.pack(fill="x", pady=(0,4))
        self.preview_label = ctk.CTkLabel(self.capture_section, text="Chưa có ảnh — nhấn Chụp hoặc Dán", width=600, height=220, fg_color=("gray90","gray20"), corner_radius=8)
        self.preview_label.pack(pady=(0,8))

        row1 = ctk.CTkFrame(right, fg_color="transparent")
        row1.pack(fill="x", pady=4)
        ctk.CTkLabel(row1, text="Tên bước:", width=110, anchor="e").pack(side="left")
        self.name_entry = ctk.CTkEntry(row1, placeholder_text="vd: click_dang_nhap")
        self.name_entry.pack(side="left", fill="x", expand=True, padx=(8,0))

        row2 = ctk.CTkFrame(right, fg_color="transparent")
        row2.pack(fill="x", pady=4)
        ctk.CTkLabel(row2, text="Hành động:", width=110, anchor="e").pack(side="left")
        self.action_var = ctk.StringVar(value="click")
        for a in ["click","double_click","right_click","type","hotkey","scroll","manual_pause","wait_only"]:
            ctk.CTkRadioButton(row2, text=a, variable=self.action_var, value=a, command=self._on_action_change).pack(side="left", padx=6)

        self.extra_frame = ctk.CTkFrame(right, fg_color="transparent")
        ctk.CTkLabel(self.extra_frame, text="Nội dung:", width=110, anchor="e").pack(side="left")
        self.text_entry = ctk.CTkEntry(self.extra_frame, placeholder_text='type → văn bản | hotkey → "ctrl+c"')
        self.text_entry.pack(side="left", fill="x", expand=True, padx=(8,0))

        self.scroll_frame = ctk.CTkFrame(right, fg_color="transparent")
        ctk.CTkLabel(self.scroll_frame, text="Cuộn (lần):", width=110, anchor="e").pack(side="left")
        self.scroll_var = ctk.StringVar(value="3")
        ctk.CTkEntry(self.scroll_frame, textvariable=self.scroll_var, width=60).pack(side="left", padx=(8,0))
        ctk.CTkLabel(self.scroll_frame, text="(âm = lên)", text_color="gray").pack(side="left", padx=4)

        self.pause_frame = ctk.CTkFrame(right, fg_color="transparent")
        ctk.CTkLabel(self.pause_frame, text="Đếm ngược (s):", width=130, anchor="e").pack(side="left")
        self.pause_var = ctk.StringVar(value="0")
        ctk.CTkEntry(self.pause_frame, textvariable=self.pause_var, width=70).pack(side="left", padx=(8,0))
        ctk.CTkLabel(self.pause_frame, text="0 = chờ đến khi bấm Tiếp tục | >0 = hiện thanh đếm ngược", text_color="gray").pack(side="left", padx=8)

        row3 = ctk.CTkFrame(right, fg_color="transparent")
        row3.pack(fill="x", pady=4)
        ctk.CTkLabel(row3, text="Confidence:", width=110, anchor="e").pack(side="left")
        self.conf_var = ctk.StringVar(value="0.8")
        ctk.CTkEntry(row3, textvariable=self.conf_var, width=70).pack(side="left", padx=(8,16))
        ctk.CTkLabel(row3, text="Timeout (s):", anchor="e").pack(side="left")
        self.timeout_var = ctk.StringVar(value="10")
        ctk.CTkEntry(row3, textvariable=self.timeout_var, width=70).pack(side="left", padx=(8,0))

        row4 = ctk.CTkFrame(right, fg_color="transparent")
        row4.pack(fill="x", pady=4)
        ctk.CTkLabel(row4, text="Chờ sau bước (s):", width=130, anchor="e").pack(side="left")
        self.wait_var = ctk.StringVar(value="0")
        ctk.CTkEntry(row4, textvariable=self.wait_var, width=70).pack(side="left", padx=(8,0))
        ctk.CTkLabel(row4, text="0 = mặc định 1.2s", text_color="gray").pack(side="left", padx=8)

        loop_frame = ctk.CTkFrame(right, fg_color="transparent")
        loop_frame.pack(fill="x", pady=12)
        ctk.CTkLabel(loop_frame, text="🔄 Số lần lặp:", width=110, anchor="e").pack(side="left")
        self.loop_count_var = ctk.StringVar(value="1")
        self.loop_entry = ctk.CTkEntry(loop_frame, textvariable=self.loop_count_var, width=80)
        self.loop_entry.pack(side="left", padx=8)
        ctk.CTkLabel(loop_frame, text="(Chỉ áp dụng khi bấm nút Chạy Thường)", text_color="gray").pack(side="left", padx=4)

        self._on_action_change()

        btn_row = ctk.CTkFrame(self.capture_section, fg_color="transparent")
        btn_row.pack(fill="x", pady=(4,0))
        ctk.CTkButton(btn_row, text="📸 Chụp & Chọn Vùng", fg_color="#2e7d32", hover_color="#1b5e20", command=self._capture_and_crop).pack(side="left", padx=(0,8))
        ctk.CTkButton(btn_row, text="📋 Dán Ảnh Clipboard", command=self._paste_image).pack(side="left")

        nav_row = ctk.CTkFrame(right, fg_color="transparent")
        nav_row.pack(fill="x", pady=20)
        ctk.CTkButton(nav_row, text="← Quay Lại", width=100, command=self._go_back).pack(side="left", padx=(0,8))
        
        btn_save_text = "💾 Cập Nhật Bước" if self._editing_idx is not None else "✅  Lưu Bước Này & Tiếp"
        ctk.CTkButton(nav_row, text=btn_save_text, fg_color="#e65100", hover_color="#bf360c", height=46, command=self._save_current_step).pack(side="left", padx=(0,8))
        
        ctk.CTkButton(nav_row, text="▶ Chạy Thường", fg_color="#1565c0", hover_color="#0d47a1", height=46, command=lambda: self._start_execution(infinite=False)).pack(side="left", padx=(0,8))
        ctk.CTkButton(nav_row, text="♾️ Chạy Vô Hạn", fg_color="#6a1b9a", hover_color="#4a148c", height=46, command=lambda: self._start_execution(infinite=True)).pack(side="left")

    # ─── Xử lý Sự kiện Kéo Thả (Drag and Drop) danh sách bước ───

    def _refresh_step_list(self):
        for w in self.steps_scroll.winfo_children(): w.destroy()
        n = len(self.steps_data)
        for i, step in enumerate(self.steps_data):
            is_editing = (self._editing_idx is not None and i == self._editing_idx)
            is_pause = step.get("action") == "manual_pause"
            is_wait = step.get("action") == "wait_only"
            color = "#4fc3f7" if is_editing else "white"

            row = ctk.CTkFrame(self.steps_scroll, fg_color=("#1e3a4a" if is_editing else "transparent"), corner_radius=6)
            row.pack(fill="x", padx=4, pady=2)

            icon = "⏸ " if is_pause else ("⏱ " if is_wait else "")

            # ↑↓ di chuyển vị trí
            up_btn = ctk.CTkButton(row, text="▲", width=22, height=22, fg_color="transparent",
                                    hover_color=("gray25","gray25"), font=ctk.CTkFont(size=10),
                                    state="normal" if i > 0 else "disabled",
                                    command=lambda idx=i: self._move_step(idx, -1))
            up_btn.pack(side="left", padx=(2,0))

            down_btn = ctk.CTkButton(row, text="▼", width=22, height=22, fg_color="transparent",
                                      hover_color=("gray25","gray25"), font=ctk.CTkFont(size=10),
                                      state="normal" if i < n-1 else "disabled",
                                      command=lambda idx=i: self._move_step(idx, 1))
            down_btn.pack(side="left", padx=(0,2))

            btn = ctk.CTkButton(row, text=f"{icon}{i+1}. {step['name'][:17]}", text_color=color, anchor="w",
                                 fg_color="transparent", hover_color=("gray25","gray25"), height=30,
                                 command=lambda idx=i: self._load_step_for_edit(idx))
            btn.pack(side="left", fill="x", expand=True)

            ctk.CTkButton(row, text="✕", width=24, height=24, fg_color="transparent", hover_color="darkred",
                           command=lambda idx=i: self._delete_step(idx)).pack(side="right", padx=2)
    def _move_step(self, idx: int, direction: int):
        target = idx + direction
        if target < 0 or target >= len(self.steps_data):
            return
        self.steps_data[idx], self.steps_data[target] = self.steps_data[target], self.steps_data[idx]
        self.engine.steps[idx], self.engine.steps[target] = self.engine.steps[target], self.engine.steps[idx]

        if self._editing_idx == idx:
            self._editing_idx = target
        elif self._editing_idx == target:
            self._editing_idx = idx

        self._refresh_step_list()
    def _drag_start(self, event, idx):
        """Bắt đầu nhấn giữ chuột vào một bước"""
        self._drag_start_idx = idx
        step_name = self.steps_data[idx]["name"]
        
        # Tạo một nhãn ảo (ghost) chạy theo chuột để người dùng thấy họ đang kéo cái gì
        if self._drag_ghost_label: self._drag_ghost_label.destroy()
        self._drag_ghost_label = ctk.CTkLabel(self.root, text=f"🚚 Di chuyển: {step_name}", fg_color="#e65100", text_color="white", corner_radius=4, padx=8, pady=4)
        
    def _drag_motion(self, event):
        """Đang giữ chuột và di chuyển qua lại"""
        if self._drag_ghost_label:
            # Cập nhật vị trí nhãn ảo theo tọa độ chuột trên toàn màn hình App
            x = self.root.winfo_pointerx() - self.root.winfo_rootx() + 15
            y = self.root.winfo_pointery() - self.root.winfo_rooty() + 15
            self._drag_ghost_label.place(x=x, y=y)

    def _drag_release(self, event):
        """Thả chuột ra để chèn vào vị trí mới"""
        if self._drag_ghost_label:
            self._drag_ghost_label.destroy()
            self._drag_ghost_label = None

        if self._drag_start_idx is None: return

        # Xác định tọa độ Y chuột tương đối trong vùng ScrollableFrame chứa list bước
        scroll_y = self.root.winfo_pointery() - self.steps_scroll.winfo_rooty()
        target_idx = self._get_target_idx(scroll_y)

        # Nếu vị trí thả khác vị trí ban đầu, thực hiện tráo đổi phần tử
        if target_idx != self._drag_start_idx:
            # Tráo mảng giao diện UI
            item = self.steps_data.pop(self._drag_start_idx)
            self.steps_data.insert(target_idx, item)
            
            # Tráo mảng trong Kịch bản Engine chạy ngầm
            engine_item = self.engine.steps.pop(self._drag_start_idx)
            self.engine.steps.insert(target_idx, engine_item)
            
            # Reset index chỉnh sửa nếu có để tránh lệch dữ liệu form
            self._editing_idx = None
            self.current_step = len(self.steps_data) + 1
            
            # Vẽ lại danh sách thứ tự mới
            self._refresh_step_list()
            self._render_step_editor()
            
        self._drag_start_idx = None

    def _get_target_idx(self, y):
        # Ước tính vị trí dòng dựa trên tọa độ Y của chuột trong ScrollableFrame
        # Mỗi hàng frame cao khoảng 34px (30px button + 4px padding)
        idx = y // 34
        if idx < 0: return 0
        if idx >= len(self.steps_data): return len(self.steps_data) - 1
        return idx

    # ─── Các hàm điều khiển Action khác ──────────────────────────────────────

    def _on_action_change(self):
        action = self.action_var.get()
        
        # 1. Ẩn tất cả các khung bổ trợ trước để reset giao diện
        self.extra_frame.pack_forget()
        self.scroll_frame.pack_forget()
        self.pause_frame.pack_forget()
        self.capture_section.pack_forget() # Mặc định ẩn luôn khung chụp ảnh

        # 2. Xử lý logic ẩn/hiện dựa theo từng Hành động cụ thể
        if action in ("click", "double_click", "right_click"):
            # Các lệnh click chuột: Chỉ hiện khung chụp ảnh
            self.capture_section.pack(fill="x", pady=(0, 4))
            
        elif action in ("type", "hotkey"):
            # Lệnh nhập liệu/phím tắt: ẨN khung ảnh, HIỆN khung nhập nội dung chữ
            self.extra_frame.pack(fill="x", pady=4)
            
        elif action == "scroll":
            # Lệnh cuộn chuột: HIỆN khung ảnh và HIỆN khung nhập số lần cuộn
            self.capture_section.pack(fill="x", pady=(0, 4))
            self.scroll_frame.pack(fill="x", pady=4)
            
        elif action == "manual_pause":
            # Lệnh dừng thủ công: ẨN khung ảnh, HIỆN khung đếm ngược
            self.pause_frame.pack(fill="x", pady=4)
            
        elif action == "wait_only":
            # Lệnh chỉ chờ: ẨN tất cả (không cần làm gì thêm vì đã ẩn hết ở bước 1)
            pass

    def _capture_and_crop(self):
        self.root.iconify()
        self.root.after(800, self._do_capture)

    def _do_capture(self):
        with mss.mss() as sct:
            raw = sct.grab(sct.monitors[1])
            full = Image.frombytes("RGB", raw.size, raw.rgb)
        self.root.deiconify()
        CropWindow(full, callback=self._on_crop_done)

    def _on_crop_done(self, cropped: Image.Image):
        self.current_template_img = cropped
        self._show_preview(cropped)

    def _paste_image(self):
        img = ImageGrab.grabclipboard()
        if isinstance(img, Image.Image):
            self.current_template_img = img
            self._show_preview(img)
        else: messagebox.showwarning("Không có ảnh", "Clipboard không chứa ảnh.")

    def _show_preview(self, img: Image.Image):
        disp = img.copy()
        disp.thumbnail((600, 220))
        ctk_img = ctk.CTkImage(light_image=disp, size=disp.size)
        self.preview_label.configure(image=ctk_img, text="")
        self.preview_label.image = ctk_img

    def _new_workflow(self):
        self.steps_data.clear()
        self.engine.steps.clear()
        self._editing_idx = None
        self.current_step = 1
        self.current_template_img = None
        self._render_step_editor()

    def _add_new_step(self):
        self._editing_idx = None
        self.current_step = len(self.steps_data) + 1
        self.current_template_img = None
        self._render_step_editor()

    def _save_current_step(self):
        name   = self.name_entry.get().strip()
        action = self.action_var.get()

        if not name:
            messagebox.showwarning("Thiếu tên", "Vui lòng đặt tên cho bước.")
            return

        # ÉP BUỘC CHẶN ẢNH: Nếu hành động là type hoặc hotkey, ta mặc định người dùng muốn ẩn khung ảnh và chạy phím thuần túy
        # Do đó, không cần bắt buộc có ảnh nữa
        if action not in ("manual_pause", "wait_only", "type", "hotkey") and not self.current_template_img:
            if self._editing_idx is None:
                messagebox.showwarning("Thiếu ảnh", "Vui lòng chụp hoặc dán ảnh template.")
                return

        try:
            conf    = float(self.conf_var.get())
            timeout = float(self.timeout_var.get())
            wait    = float(self.wait_var.get())
            pause_s = float(self.pause_var.get()) if action == "manual_pause" else 0.0
            scroll_amt = int(self.scroll_var.get()) if action == "scroll" else 3
        except ValueError:
            messagebox.showwarning("Giá trị sai", "Các ô nhập liệu số không đúng định dạng.")
            return

        # SỬA TRIỆT ĐỂ: Nếu hành động thuộc nhóm phím thuần, xóa sạch đường dẫn ảnh (path = "")
        # Kể cả trong bộ nhớ cache UI có ảnh cũ cũng bỏ qua để chặn đứng việc di chuột ngầm
        if action in ("manual_pause", "wait_only", "type", "hotkey"):
            path = ""
        else:
            if self._editing_idx is not None and not self.current_template_img:
                path = self.steps_data[self._editing_idx].get("template_path", "")
            else:
                path = f"templates/{name}_{int(time.time())}.png"
                self.current_template_img.save(path)

        step_dict = {
            "name":          name,
            "template_path": path, # Gửi path trống sang automation.py
            "action":        action,
            "text":          self.text_entry.get().strip() if action in ("type","hotkey") else "",
            "offset_x":      0,
            "offset_y":      0,
            "confidence":    conf,
            "timeout":       timeout,
            "scroll_amount": scroll_amt,
            "wait_seconds":  pause_s if action == "manual_pause" else wait,
        }

        if self._editing_idx is not None:
            self.steps_data[self._editing_idx]   = step_dict
            self.engine.steps[self._editing_idx] = AutomationStep(**step_dict)
            self._editing_idx = None
        else:
            self.steps_data.append(step_dict)
            self.engine.steps.append(AutomationStep(**step_dict))

        self.current_step = len(self.steps_data) + 1
        self.current_template_img = None
        self._render_step_editor()

    def _load_step_for_edit(self, idx: int):
        self._editing_idx = idx
        self.current_step = idx + 1
        step = self.steps_data[idx]
        self._render_step_editor()
        
        self.name_entry.insert(0, step["name"])
        self.action_var.set(step["action"])
        self._on_action_change()
        if step.get("text"): self.text_entry.insert(0, step["text"])
        self.conf_var.set(str(step.get("confidence", 0.8)))
        self.timeout_var.set(str(step.get("timeout", 10)))
        self.scroll_var.set(str(step.get("scroll_amount", 3)))
        
        if step["action"] == "manual_pause":
            self.pause_var.set(str(step.get("wait_seconds", 0)))
            self.wait_var.set("0")
        else: self.wait_var.set(str(step.get("wait_seconds", 0)))
            
        if step.get("template_path") and os.path.exists(step["template_path"]):
            try:
                img = Image.open(step["template_path"])
                self.current_template_img = img
                self._show_preview(img)
            except Exception: pass

    def _delete_step(self, idx: int):
        if messagebox.askyesno("Xác nhận", f"Xóa bước {idx+1}: {self.steps_data[idx]['name']}?"):
            self.steps_data.pop(idx)
            self.engine.steps.pop(idx)
            self._editing_idx = None
            self._refresh_step_list()

    def _go_back(self):
        if self.current_step <= 1: self._render_home()
        else:
            self.current_step -= 1
            self._editing_idx = None
            self._render_step_editor()

    def _start_execution(self, infinite: bool):
        if not self.engine.steps:
            messagebox.showwarning("Chưa có bước", "Thêm ít nhất 1 bước trước khi chạy.")
            return
        try:
            loop_count = int(self.loop_count_var.get()) if self.loop_count_var else 1
        except ValueError:
            loop_count = 1

        confirm_msg = f"Chạy {len(self.engine.steps)} bước tự động?\nChế độ lặp: VÔ HẠN ♾️" if infinite else f"Chạy {len(self.engine.steps)} bước tự động?\nChế độ lặp: {loop_count} lần"
        if not messagebox.askyesno("Xác nhận chạy", confirm_msg + "\nỨng dụng sẽ chạy trực tiếp trên màn hình."):
            return

        self._step_log.clear()
        
        # ─── SỬA TẠI ĐÂY: VÔ HIỆU HÓA LỆNH THU NHỎ CỬA SỔ ───
        # self.root.iconify()  <--- XÓA HOẶC THÊM DẤU # VÀO ĐẦU DÒNG NÀY
        
        time.sleep(1.2) # Giữ nguyên khoảng chờ để bạn kịp click chuột sang cửa sổ Word

        def worker():
            if infinite:
                i = 1
                while True:
                    self._on_step_log(f"Lần {i}", None, f"--- Bắt đầu lần {i} (Vô hạn) ---")
                    ok = self.engine.run_automation(current_loop=i)
                    if not ok or self.engine._should_stop(): break
                    i += 1
                    time.sleep(1)
            else:
                for i in range(1, loop_count + 1):
                    self._on_step_log(f"Lần {i}", None, f"--- Bắt đầu lần {i} ---")
                    ok = self.engine.run_automation(current_loop=i)
                    if not ok or self.engine._should_stop(): break
                    if i < loop_count:
                        time.sleep(1)
            
            if not self.engine._should_stop():
                self.root.after(0, self._on_run_done, True)

        threading.Thread(target=worker, daemon=True).start()

    def _on_run_done(self, success: bool):
        self.root.deiconify()
        if success: messagebox.showinfo("Hoàn thành ✅", "Tất cả các bước đã chạy thành công!")
        else:
            failed = next((n for n, ok, _ in self._step_log if ok is False), "?")
            messagebox.showerror("Thất bại ❌", f"Dừng tại bước: {failed}")

    def _on_step_log(self, name: str, ok, msg: str):
        self._step_log.append((name, ok, msg))

    def _on_pause(self, step_name: str, wait_seconds: float, resume_event: threading.Event, stop_event: threading.Event):
        self.gui_queue.put((step_name, wait_seconds, resume_event, stop_event))

    def _check_gui_queue(self):
        try:
            while True:
                step_name, wait_seconds, resume_event, stop_event = self.gui_queue.get_nowait()
                self.root.deiconify()
                self.root.update_idletasks()
                
                dialog = PauseDialog(self.root, step_name, wait_seconds, resume_event, stop_event)
                dialog.focus_force()
                self.root.update()
                
                self.gui_queue.task_done()
        except queue.Empty: pass
        self.root.after(100, self._check_gui_queue)

    def _save_project(self):
        if not self.steps_data:
            messagebox.showwarning("Chưa có bước", "Thêm ít nhất 1 bước trước khi lưu.")
            return
        name = simpledialog.askstring("Lưu project", "Tên project:")
        if name:
            path = self.engine.save_project(name.strip())
            messagebox.showinfo("Đã lưu", f"Project lưu tại: {path}")

    def _open_project_manager(self):
        ProjectManagerDialog(self.root, self.engine.list_projects(), on_open=self._load_named_project, on_delete=self._delete_project)

    def _delete_project(self, name: str): self.engine.delete_project(name)

    def _load_named_project(self, name: str):
        try:
            self.engine.load_project(name)
            from dataclasses import asdict
            self.steps_data = [asdict(s) for s in self.engine.steps]
            self._editing_idx = None
            self.current_step = len(self.steps_data) + 1
            self._render_step_editor()
        except FileNotFoundError: messagebox.showerror("Không tìm thấy", f"Project '{name}' không tồn tại.")

    def run(self): self.root.mainloop()


if __name__ == "__main__":
    app = AutoGUIApp()
    app.run()