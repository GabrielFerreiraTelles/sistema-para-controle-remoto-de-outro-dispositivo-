import socket
import struct
import cv2
import numpy as np
import threading
import json
import time
import os
import subprocess
import sys
import queue
import customtkinter as ctk
from PIL import Image, ImageTk
from tkinter import filedialog, messagebox

# --- Instalação Automática de Dependências ---
def install_dependencies():
    dependencies = ['opencv-python', 'numpy', 'customtkinter', 'Pillow']
    for dep in dependencies:
        module_check = dep.split('-')[0] if dep != 'Pillow' else 'PIL'
        try:
            __import__(module_check)
        except ImportError:
            print(f"[*] Instalando dependência ausente: {dep}...")
            subprocess.check_call([sys.executable, "-m", "pip", "install", dep])

install_dependencies()

# Configurações
PORTA_TCP = 5000
PORTA_UDP = 5001
LOG_FILE = "connection_log.txt"
SCREENSHOT_DIR = "screenshots"
RECEIVED_DIR = "received_files"

for folder in [SCREENSHOT_DIR, RECEIVED_DIR]:
    if not os.path.exists(folder):
        os.makedirs(folder)

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

class ModernServerApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("DevSwap - Stream & Control Dashboard")
        self.geometry("1100x750")

        self.client_connected = False
        self.client_info = {}
        self.frame_queue = queue.Queue(maxsize=2)
        self.control_queue = queue.Queue()
        self.fps = 0
        self.frame_count = 0
        self.last_fps_time = time.time()
        self.current_img_cv = None
        self.last_img_size = (1, 1) 
        self.display_pos = (0, 0, 1, 1)

        self.setup_ui()
        
        threading.Thread(target=self.udp_broadcast, daemon=True).start()
        threading.Thread(target=self.tcp_server_loop, daemon=True).start()
        self.update_ui_loop()

    def setup_ui(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.sidebar = ctk.CTkFrame(self, width=250, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_rowconfigure(15, weight=1)

        self.logo_label = ctk.CTkLabel(self.sidebar, text="DevSwap", font=ctk.CTkFont(size=24, weight="bold"))
        self.logo_label.grid(row=0, column=0, padx=20, pady=(20, 10))

        self.status_label = ctk.CTkLabel(self.sidebar, text="● Aguardando...", text_color="orange")
        self.status_label.grid(row=1, column=0, padx=20, pady=5)

        self.info_frame = ctk.CTkFrame(self.sidebar, corner_radius=10)
        self.info_frame.grid(row=2, column=0, padx=10, pady=20, sticky="ew")
        self.hostname_val = ctk.CTkLabel(self.info_frame, text="Hostname: -", font=ctk.CTkFont(size=12))
        self.hostname_val.grid(row=0, column=0, padx=10, pady=5, sticky="w")
        self.os_val = ctk.CTkLabel(self.info_frame, text="S.O.: -", font=ctk.CTkFont(size=12))
        self.os_val.grid(row=1, column=0, padx=10, pady=5, sticky="w")
        self.ram_val = ctk.CTkLabel(self.info_frame, text="RAM: -", font=ctk.CTkFont(size=12))
        self.ram_val.grid(row=2, column=0, padx=10, pady=5, sticky="w")

        self.fps_label = ctk.CTkLabel(self.sidebar, text="FPS: 0", font=ctk.CTkFont(size=14, weight="bold"))
        self.fps_label.grid(row=3, column=0, padx=20, pady=5)

        # Botões de Ação
        self.file_btn = ctk.CTkButton(self.sidebar, text="Enviar Arquivo", command=self.select_and_send_file)
        self.file_btn.grid(row=4, column=0, padx=20, pady=10)
        
        self.smart_pull_btn = ctk.CTkButton(self.sidebar, text="⚡ Smart Pull", command=self.smart_pull_request, fg_color="#27ae60", hover_color="#2ecc71")
        self.smart_pull_btn.grid(row=5, column=0, padx=20, pady=10)

        self.req_file_btn = ctk.CTkButton(self.sidebar, text="Puxar (Manual)", command=self.request_client_file, fg_color="transparent", border_width=1)
        self.req_file_btn.grid(row=6, column=0, padx=20, pady=10)

        self.screenshot_btn = ctk.CTkButton(self.sidebar, text="📸 Screenshot", command=self.take_screenshot, fg_color="#2c3e50")
        self.screenshot_btn.grid(row=7, column=0, padx=20, pady=10)

        self.refresh_btn = ctk.CTkButton(self.sidebar, text="🔄 Refresh", command=self.force_refresh, fg_color="transparent", border_width=1)
        self.refresh_btn.grid(row=8, column=0, padx=20, pady=10)

        self.main_frame = ctk.CTkFrame(self, corner_radius=15, fg_color="black")
        self.main_frame.grid(row=0, column=1, padx=20, pady=20, sticky="nsew")
        self.main_frame.grid_columnconfigure(0, weight=1)
        self.main_frame.grid_rowconfigure(0, weight=1)

        self.canvas = ctk.CTkCanvas(self.main_frame, bg="black", highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        
        self.canvas.bind("<Button-1>", lambda e: self.send_mouse_event("left", e))
        self.canvas.bind("<Button-3>", lambda e: self.send_mouse_event("right", e))
        self.canvas.bind("<B1-Motion>", lambda e: self.send_mouse_event("move", e))
        self.bind("<Key>", self.send_key_event)

    def udp_broadcast(self):
        udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        msg = json.dumps({"type": "SERVER_DISCOVERY", "port": PORTA_TCP}).encode()
        while True:
            try:
                udp_sock.sendto(msg, ('<broadcast>', PORTA_UDP))
                time.sleep(2)
            except: break

    def tcp_server_loop(self):
        servidor = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        servidor.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        servidor.bind(('0.0.0.0', PORTA_TCP))
        servidor.listen(5)
        
        while True:
            conn, addr = servidor.accept()
            self.client_connected = True
            self.after(0, lambda: self.status_label.configure(text="● Conectado", text_color="green"))
            threading.Thread(target=self.sender_thread, args=(conn,), daemon=True).start()
            try:
                info_bin = self.receive_data(conn)
                if info_bin:
                    info = json.loads(info_bin.decode())
                    self.after(0, lambda: self.update_client_display(info))
                    self.log_to_file(addr, info)
                while self.client_connected:
                    raw = self.receive_data(conn)
                    if raw is None: break
                    try:
                        data_json = json.loads(raw.decode())
                        if data_json.get("action") == "file_transfer":
                            self.handle_incoming_file(conn, data_json)
                    except:
                        if self.frame_queue.full():
                            try: self.frame_queue.get_nowait()
                            except: pass
                        self.frame_queue.put(raw)
            except: break
            finally:
                self.client_connected = False
                self.after(0, self.reset_client_display)
                conn.close()

    def handle_incoming_file(self, conn, header):
        name = header["name"]
        size = header["size"]
        path = os.path.join(RECEIVED_DIR, name)
        content = b""
        while len(content) < size:
            pk = conn.recv(min(size - len(content), 65536))
            if not pk: break
            content += pk
        with open(path, "wb") as f: f.write(content)
        self.after(0, lambda: messagebox.showinfo("Sucesso", f"Arquivo '{name}' recebido do cliente!"))

    def receive_data(self, conn):
        try:
            sz_data = b""
            while len(sz_data) < 8:
                pk = conn.recv(8 - len(sz_data))
                if not pk: return None
                sz_data += pk
            sz = struct.unpack('Q', sz_data)[0]
            data = b""
            while len(data) < sz:
                pk = conn.recv(min(sz - len(data), 65536))
                if not pk: return None
                data += pk
            return data
        except: return None

    def sender_thread(self, conn):
        while self.client_connected:
            try:
                item = self.control_queue.get()
                if item is None: break
                if item["type"] == "cmd":
                    msg = json.dumps(item["data"]).encode()
                    conn.sendall(struct.pack('Q', len(msg)) + msg)
                elif item["type"] == "file":
                    header = {"action": "file_transfer", "name": item["name"], "size": item["size"]}
                    msg_h = json.dumps(header).encode()
                    conn.sendall(struct.pack('Q', len(msg_h)) + msg_h)
                    conn.sendall(item["content"])
            except: break

    def update_ui_loop(self):
        if not self.frame_queue.empty():
            frame_raw = self.frame_queue.get()
            nparr = np.frombuffer(frame_raw, np.uint8)
            img_cv = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
            if img_cv is not None:
                self.current_img_cv = img_cv
                h, w = img_cv.shape[:2]
                self.last_img_size = (w, h)
                img_rgb = cv2.cvtColor(img_cv, cv2.COLOR_BGR2RGB)
                img_pil = Image.fromarray(img_rgb)
                cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
                if cw > 50 and ch > 50:
                    ratio = min(cw/w, ch/h)
                    nw, nh = int(w * ratio), int(h * ratio)
                    img_pil = img_pil.resize((nw, nh), Image.Resampling.LANCZOS)
                    self.display_pos = ((cw-nw)//2, (ch-nh)//2, nw, nh)
                    img_tk = ImageTk.PhotoImage(image=img_pil)
                    self.canvas.delete("all")
                    self.canvas.create_image(cw//2, ch//2, image=img_tk, anchor="center")
                    self.canvas.image = img_tk
                self.frame_count += 1
                now = time.time()
                if now - self.last_fps_time >= 1.0:
                    self.fps = self.frame_count
                    self.fps_label.configure(text=f"FPS: {self.fps}")
                    self.frame_count = 0
                    self.last_fps_time = now
        self.after(10, self.update_ui_loop)

    def update_client_display(self, info):
        self.hostname_val.configure(text=f"Hostname: {info.get('hostname', '-')}")
        self.os_val.configure(text=f"S.O.: {info.get('os', '-')}")
        self.ram_val.configure(text=f"RAM: {info.get('ram_total', '-')}")

    def reset_client_display(self):
        self.status_label.configure(text="● Aguardando...", text_color="orange")
        self.hostname_val.configure(text="Hostname: -")
        self.os_val.configure(text="S.O.: -")
        self.ram_val.configure(text="RAM: -")
        self.fps_label.configure(text="FPS: 0")
        self.canvas.delete("all")

    def smart_pull_request(self):
        if self.client_connected:
            self.control_queue.put({"type": "cmd", "data": {"action": "smart_pull"}})

    def take_screenshot(self):
        if self.current_img_cv is not None:
            ts = time.strftime("%Y%m%d_%H%M%S")
            fname = f"shot_{ts}.jpg"
            path = os.path.join(SCREENSHOT_DIR, fname)
            cv2.imwrite(path, self.current_img_cv)
            messagebox.showinfo("📸 Screenshot", f"Salvo em: {path}")

    def force_refresh(self):
        if self.client_connected:
            self.control_queue.put({"type": "cmd", "data": {"action": "force_refresh"}})

    def request_client_file(self):
        if not self.client_connected: return
        dialog = ctk.CTkInputDialog(text="Caminho do arquivo no Cliente (ex: C:\\temp\\data.txt):", title="Puxar Arquivo")
        target_path = dialog.get_input()
        if target_path:
            self.control_queue.put({"type": "cmd", "data": {"action": "request_file", "path": target_path}})

    def select_and_send_file(self):
        if not self.client_connected: return
        fpath = filedialog.askopenfilename()
        if fpath:
            fname = os.path.basename(fpath)
            fsz = os.path.getsize(fpath)
            with open(fpath, "rb") as f: content = f.read()
            self.control_queue.put({"type": "file", "name": fname, "size": fsz, "content": content})

    def send_mouse_event(self, m_type, event):
        if not self.client_connected: return
        ox, oy, dw, dh = self.display_pos
        iw, ih = self.last_img_size
        rel_x = (event.x - ox) / dw
        rel_y = (event.y - oy) / dh
        if 0 <= rel_x <= 1 and 0 <= rel_y <= 1:
            real_x = int(rel_x * iw)
            real_y = int(rel_y * ih)
            action = "mouse_click" if m_type != "move" else "mouse_move"
            self.control_queue.put({"type": "cmd", "data": {"action": action, "button": m_type, "x": real_x, "y": real_y}})

    def send_key_event(self, event):
        if not self.client_connected: return
        key = event.keysym.lower()
        special_map = {"return": "enter", "space": "space", "backspace": "backspace", "escape": "esc", "tab": "tab"}
        payload = special_map.get(key, event.char if len(key) == 1 else None)
        if payload:
            self.control_queue.put({"type": "cmd", "data": {"action": "key_press", "key": payload}})

    def log_to_file(self, addr, info):
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        entry = f"[{ts}] {addr} - {info.get('hostname')}\n{json.dumps(info)}\n{'='*30}\n"
        with open(LOG_FILE, "a") as f: f.write(entry)

if __name__ == "__main__":
    app = ModernServerApp()
    app.mainloop()
