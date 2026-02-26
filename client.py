import socket
import struct
import time
import cv2
import numpy as np
import threading
import json
import platform
import os
import subprocess
import sys
import ctypes

# --- Instalação Automática de Dependências ---
def install_dependencies():
    dependencies = ['mss', 'opencv-python', 'numpy', 'pyautogui', 'psutil']
    for dep in dependencies:
        module_name = dep.split('-')[0]
        try:
            __import__(module_name)
        except ImportError:
            print(f"[*] Instalando dependência ausente: {dep}...")
            subprocess.check_call([sys.executable, "-m", "pip", "install", dep])

install_dependencies()

from mss import mss
import pyautogui

# Desativa o fail-safe do pyautogui
pyautogui.FAILSAFE = False

# Configurações
PORTA_UDP = 5001
THRESHOLD_MUDANCA = 0.01 
RECEIVED_DIR = "received_files"
FORCE_REFRESH = False

if not os.path.exists(RECEIVED_DIR):
    os.makedirs(RECEIVED_DIR)

def hide_console():
    if platform.system() == "Windows":
        try:
            window = ctypes.windll.kernel32.GetConsoleWindow()
            if window != 0:
                ctypes.windll.user32.ShowWindow(window, 0)
        except: pass

def get_system_info():
    info = {
        "hostname": socket.gethostname(),
        "os": platform.system(),
        "os_release": platform.release(),
        "screen_size": list(pyautogui.size()),
    }
    try:
        import psutil
        info["cpu_count"] = psutil.cpu_count()
        info["ram_total"] = f"{round(psutil.virtual_memory().total / (1024**3), 2)} GB"
    except: pass
    return info

def find_server():
    print("[*] Procurando servidor na rede...")
    udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp_sock.bind(('', PORTA_UDP))
    udp_sock.settimeout(10)
    try:
        data, addr = udp_sock.recvfrom(1024)
        msg = json.loads(data.decode())
        if msg.get("type") == "SERVER_DISCOVERY":
            print(f"[+] Servidor encontrado em: {addr[0]}")
            return addr[0], msg["port"]
    except: pass
    finally: udp_sock.close()
    return None, None

def capture_screen(sct):
    monitor = sct.monitors[1]
    screenshot = sct.grab(monitor)
    img = np.array(screenshot)
    img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    return img

def screen_has_changed(prev_img, curr_img):
    global FORCE_REFRESH
    if FORCE_REFRESH:
        FORCE_REFRESH = False
        return True
    if prev_img is None: return True
    prev_gray = cv2.cvtColor(cv2.resize(prev_img, (100, 100)), cv2.COLOR_BGR2GRAY)
    curr_gray = cv2.cvtColor(cv2.resize(curr_img, (100, 100)), cv2.COLOR_BGR2GRAY)
    diff = cv2.absdiff(prev_gray, curr_gray)
    return (np.count_nonzero(diff) / 10000.0) > THRESHOLD_MUDANCA

def control_listener(sock):
    while True:
        try:
            data_tamanho = sock.recv(8)
            if not data_tamanho: break
            tamanho = struct.unpack('Q', data_tamanho)[0]
            
            dados = b""
            while len(dados) < tamanho:
                packet = sock.recv(tamanho - len(dados))
                if not packet: break
                dados += packet
            
            msg = json.loads(dados.decode())
            action = msg.get("action")

            if action == "file_transfer":
                file_name = msg["name"]
                file_size = msg["size"]
                file_path = os.path.join(RECEIVED_DIR, file_name)
                content = b""
                while len(content) < file_size:
                    packet = sock.recv(min(file_size - len(content), 65536))
                    if not packet: break
                    content += packet
                with open(file_path, "wb") as f: f.write(content)
                print(f"[+] Arquivo recebido do servidor: {file_name}")
                
            elif action == "request_file":
                handle_file_request(sock, msg["path"])
                
            elif action == "smart_pull":
                detect_and_send_files(sock)
                
            elif action == "force_refresh":
                global FORCE_REFRESH
                FORCE_REFRESH = True
                
            else:
                execute_command(msg)
                
        except Exception as e:
            print(f"[ERRO LISTENER] {e}")
            break

def detect_and_send_files(sock):
    """Detecta arquivos no Ctrl+C ou Selecionados no Explorer e envia."""
    ps_script = """
    $paths = @()
    # 1. Tenta Clipboard (FileDropList)
    $clip = Get-Clipboard -Format FileDropList
    if ($clip) { $paths += $clip.FullName }
    
    # 2. Tenta Seleção no Explorer se nada no Clipboard
    if ($paths.Count -eq 0) {
        try {
            $shell = New-Object -ComObject Shell.Application
            $window = $shell.Windows() | Where-Object { $_.ReadyState -eq 4 -and $_.Visible -and $_.Name -eq "File Explorer" -and $_.Document -ne $null } | Select-Object -First 1
            if ($window) {
                $selection = $window.Document.SelectedItems()
                if ($selection.Count -gt 0) {
                    $selection | ForEach-Object { $paths += $_.Path }
                }
            }
        } catch {}
    }
    $paths | Out-String
    """
    try:
        proc = subprocess.Popen(["powershell", "-Command", ps_script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        stdout, _ = proc.communicate()
        paths = stdout.strip().split("\n")
        
        for p in paths:
            p = p.strip()
            if p and os.path.exists(p) and os.path.isfile(p):
                handle_file_request(sock, p)
    except Exception as e:
        print(f"[ERRO SMART PULL] {e}")

def handle_file_request(sock, file_path):
    try:
        if os.path.exists(file_path) and os.path.isfile(file_path):
            name = os.path.basename(file_path)
            size = os.path.getsize(file_path)
            with open(file_path, "rb") as f:
                content = f.read()
            
            header = {"action": "file_transfer", "name": name, "size": size}
            msg_h = json.dumps(header).encode()
            sock.sendall(struct.pack('Q', len(msg_h)) + msg_h)
            sock.sendall(content)
            print(f"[+] Enviado arquivo: {name}")
    except Exception as e:
        print(f"[ERRO UPLOAD] {e}")

def execute_command(cmd):
    action = cmd.get("action")
    try:
        if action == "mouse_click":
            pyautogui.click(cmd["x"], cmd["y"], button=cmd["button"])
        elif action == "mouse_move":
            pyautogui.moveTo(cmd["x"], cmd["y"])
        elif action == "key_press":
            pyautogui.press(cmd["key"])
    except: pass

def main():
    if "--silent" in sys.argv:
        hide_console()

    with mss() as sct:
        while True:
            ip, porta = find_server()
            if not ip:
                time.sleep(5); continue
            try:
                cliente = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                cliente.connect((ip, porta))
                print(f"[+] Conectado ao servidor {ip}")
                
                info = get_system_info()
                msg_info = json.dumps(info).encode()
                cliente.sendall(struct.pack('Q', len(msg_info)) + msg_info)
                
                threading.Thread(target=control_listener, args=(cliente,), daemon=True).start()
                
                prev_frame = None
                while True:
                    frame = capture_screen(sct)
                    if screen_has_changed(prev_frame, frame):
                        _, encimg = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
                        dados = encimg.tobytes()
                        cliente.sendall(struct.pack('Q', len(dados)) + dados)
                        prev_frame = frame
                    time.sleep(0.1)
            except:
                time.sleep(3)
            except KeyboardInterrupt: break

if __name__ == "__main__":
    main()
