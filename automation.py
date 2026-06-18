import cv2
import numpy as np
import pyautogui
import mss
import time
import json
import os
import threading
import re  
from dataclasses import dataclass, asdict, field
from typing import Optional, Tuple, Callable


@dataclass
class AutomationStep:
    name: str
    template_path: str           # "" nếu action = manual_pause
    action: str = "click"        # click | double_click | right_click | type | hotkey | scroll | manual_pause | wait_only
    text: str = ""               # dùng cho action=type hoặc hotkey
    offset_x: int = 0
    offset_y: int = 0
    confidence: float = 0.8
    timeout: float = 10.0        # giây chờ tối đa để tìm template
    scroll_amount: int = 3       # số click scroll (dương = xuống, âm = lên)
    wait_seconds: float = 0.0    # chờ thêm N giây SAU khi thực hiện xong bước


class AutomationEngine:
    def __init__(self, log_callback=None, pause_callback=None):
        self.steps: list[AutomationStep] = []
        self.log_callback   = log_callback   or (lambda *a: None)
        self.pause_callback = pause_callback or (lambda *a: None)
        self._stop_event    = threading.Event()   
        os.makedirs("templates", exist_ok=True)
        os.makedirs("projects",  exist_ok=True)

        pyautogui.FAILSAFE = True

    def request_stop(self):
        self._stop_event.set()

    def _should_stop(self) -> bool:
        return self._stop_event.is_set()

    # ─── Template matching ────────────────────────────────────────────────────

    def _grab_screen(self) -> np.ndarray:
        with mss.mss() as sct:
            raw = sct.grab(sct.monitors[1])
            return cv2.cvtColor(np.array(raw), cv2.COLOR_BGRA2BGR)

    def find_template(self, template_path: str, confidence: float = 0.8, screen: Optional[np.ndarray] = None) -> Optional[Tuple[int, int]]:
        template = cv2.imread(template_path)
        if template is None: return None
        if screen is None: screen = self._grab_screen()

        for scale in [1.0, 0.9, 1.1, 0.8, 1.2]:
            if scale != 1.0:
                h, w = template.shape[:2]
                tmpl = cv2.resize(template, (int(w * scale), int(h * scale)))
            else:
                tmpl = template

            result = cv2.matchTemplate(screen, tmpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(result)
            if max_val >= confidence:
                th, tw = tmpl.shape[:2]
                return (max_loc[0] + tw // 2, max_loc[1] + th // 2)
        return None

    def wait_for_template(self, template_path: str, confidence: float = 0.8, timeout: float = 10.0, poll: float = 0.5) -> Optional[Tuple[int, int]]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._should_stop(): return None
            pos = self.find_template(template_path, confidence)
            if pos: return pos
            time.sleep(poll)
        return None

    # ─── Hàm xử lý biến đổi chuỗi Counter ─────────────────────────────────────
    
    def _parse_counter_text(self, text: str, current_loop: int) -> str:
        match = re.search(r"\{counter:(\d+):(\d+)\}", text)
        if match:
            start_val_str = match.group(1) 
            step_val = int(match.group(2))  
            start_val = int(start_val_str)  
            width = len(start_val_str)      

            calculated_value = start_val + (current_loop - 1) * step_val
            formatted_counter = f"{calculated_value:0{width}d}"
            return re.sub(r"\{counter:\d+:\d+\}", formatted_counter, text)
        return text

    # ─── Execute (Hàm thực thi chính) ─────────────────────────────────────────

    def execute_step(self, step: AutomationStep, current_loop: int = 1) -> bool:
        if self._should_stop(): return False

        # ── Chế độ 1: Bước chỉ chờ ──────────────────────────────────────────
        if step.action == "wait_only":
            wait = step.wait_seconds if step.wait_seconds > 0 else 1.2
            self.log_callback(step.name, None, f"Đang chờ {wait}s...")
            time.sleep(wait)
            self.log_callback(step.name, True, "OK")
            return True

        # ── Chế độ 2: Bước chờ can thiệp thủ công ───────────────────────────
        if step.action == "manual_pause":
            self.log_callback(step.name, None, "Yêu cầu can thiệp thủ công...")
            resume_event = threading.Event()
            stop_event   = threading.Event()
            self.pause_callback(step.name, step.wait_seconds, resume_event, stop_event)

            while not resume_event.is_set() and not stop_event.is_set():
                if self._should_stop(): break
                time.sleep(0.2)

            if stop_event.is_set() or self._should_stop():
                self._stop_event.set()
                return False
            self.log_callback(step.name, True, "OK")
            return True

        # ── Chế độ 3: Các bước cần tương tác (Click / Type / Hotkey / Scroll) ──
        
        # KIỂM TRA ĐIỀU KIỆN ẢNH:
        # Nếu bước đó CÓ cấu hình ảnh template -> Tiến hành tìm tọa độ ảnh trên màn hình
        has_image = step.template_path and os.path.exists(step.template_path)
        
        if has_image:
            self.log_callback(step.name, None, "Đang tìm vị trí ảnh...")
            pos = self.wait_for_template(step.template_path, step.confidence, step.timeout)
            if self._should_stop(): return False
            if not pos:
                self.log_callback(step.name, False, f"Không thấy template trong {step.timeout}s")
                return False
            x = pos[0] + step.offset_x
            y = pos[1] + step.offset_y
        else:
            # Nếu KHÔNG CÓ ảnh và hành động là chuột -> Báo lỗi kịch bản
            if step.action in ("click", "double_click", "right_click", "scroll"):
                self.log_callback(step.name, False, f"Lỗi: Hành động chuột '{step.action}' bắt buộc phải có ảnh!")
                return False

        # Thiết lập tốc độ phản hồi phím siêu tốc
        pyautogui.PAUSE = 0.01

        # ─── BẮT ĐẦU PHÂN TÁCH HÀNH ĐỘNG CHUỘT VÀ BÀN PHÍM TRIỆT ĐỂ ───

        if step.action == "click":
            pyautogui.moveTo(x, y, duration=0)
            pyautogui.click()
            
        elif step.action == "double_click":
            pyautogui.moveTo(x, y, duration=0)
            pyautogui.click(clicks=2, interval=0.05)
            
        elif step.action == "right_click":
            pyautogui.moveTo(x, y, duration=0)
            pyautogui.rightClick()
            
        elif step.action == "scroll":
            pyautogui.moveTo(x, y, duration=0)
            pyautogui.scroll(step.scroll_amount)

        elif step.action == "hotkey":
            if step.template_path and os.path.exists(step.template_path):
                pyautogui.moveTo(x, y, duration=0)
            
            # Nếu là lệnh alt+f ở Bước 9, nhấn nhẹ Escape để xóa focus kẹt
            if "alt" in step.text.lower() and "f" in step.text.lower():
                pyautogui.press("escape")
                time.sleep(0.15)
            
            # Tách các phím ra thành mảng
            keys = [k.strip() for k in step.text.split("+")]
            
            # Thực hiện bấm tổ hợp phím
            pyautogui.hotkey(*keys)
            
            # SỬA LỖI CRASH: Chỉ ép nhả phím nếu đó là các phím giữ hệ thống (Modifier Keys)
            # Tránh tuyệt đối việc gọi keyUp cho các phím thường như 'enter', 'f', 'a' gây chết luồng ngầm
            modifier_keys = ("ctrl", "alt", "shift", "win")
            for k in keys:
                if k.lower() in modifier_keys:
                    try:
                        pyautogui.keyUp(k)
                    except:
                        pass
            
        elif step.action == "type":
            if step.template_path and os.path.exists(step.template_path):
                pyautogui.moveTo(x, y, duration=0)
                pyautogui.click()
                time.sleep(0.1)
            
            raw_text = step.text
            processed_text = self._parse_counter_text(raw_text, current_loop)
            
            import pyperclip
            pyperclip.copy(processed_text)
            
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.1) 
            
            # Ép nhả phím ctrl một cách an toàn
            try:
                pyautogui.keyUp("ctrl")
            except:
                pass
            time.sleep(0.05)
            
            if "\n" not in processed_text:
                pyautogui.press("enter")

        # Khoảng thời gian nghỉ sau bước
        extra = step.wait_seconds
        time.sleep(extra if extra > 0 else 0.5)

        self.log_callback(step.name, True, "OK")
        return True

    def run_automation(self, current_loop: int = 1) -> bool:
        self._stop_event.clear()          
        for step in self.steps:
            if not self.execute_step(step, current_loop): return False
        return True

    # ─── Project I/O ──────────────────────────────────────────────────────────

    def save_project(self, name: str) -> str:
        data = {"steps": [asdict(s) for s in self.steps]}
        path = f"projects/{name}.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return path

    def load_project(self, name: str):
        path = f"projects/{name}.json"
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.steps = [AutomationStep(**s) for s in data["steps"]]

    def delete_project(self, name: str) -> bool:
        path = f"projects/{name}.json"
        if os.path.exists(path):
            os.remove(path)
            return True
        return False

    def list_projects(self) -> list[str]:
        return [f[:-5] for f in sorted(os.listdir("projects")) if f.endswith(".json")]