#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ZAKI Motion - local AI video generator server.
Stdlib only: serves the UI, talks to ComfyUI on 127.0.0.1:8188,
tracks progress over a websocket, detects the GPU/RAM.
Run with any Python 3.8+ (ComfyUI's embedded python works).
"""

import base64
import ctypes
import http.client
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

COMFY_HOST = "127.0.0.1"
COMFY_PORT = 8188
PORT = 7860
CLIENT_ID = "zaki-motion-" + uuid.uuid4().hex[:8]
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# node ids inside the generated workflow
STAGE_LABELS = {
    "10": "تجهيز المشهد",
    "14": "تجهيز المقطع الثاني",
    "11": "توليد المقطع الأول (1 من 2)",
    "15": "توليد المقطع الثاني (2 من 2)",
    "12": "معالجة إطارات المقطع الأول",
    "16": "معالجة إطارات المقطع الثاني",
    "13": "التقاط آخر إطار",
    "17": "دمج الإطارات",
    "18": "دمج الإطارات",
    "19": "تجميع الفيديو",
    "21": "حفظ الفيديو",
}
# relative weight of each node toward 100%
NODE_WEIGHTS = {
    "10": 1, "11": 44, "12": 4, "13": 0.5, "14": 1, "15": 44,
    "16": 4, "17": 0.5, "18": 0.5, "19": 0.25, "21": 0.25,
}

_jobs = {}
_jobs_lock = threading.Lock()


def set_job(prompt_id, **kw):
    with _jobs_lock:
        job = _jobs.setdefault(prompt_id, {"node_pct": {}, "started": time.time()})
        job.update(kw)


def get_job(prompt_id):
    with _jobs_lock:
        job = _jobs.get(prompt_id)
        return dict(job) if job else None


def overall_percent(job):
    pct = 0.0
    node_pct = job.get("node_pct", {})
    for node, w in NODE_WEIGHTS.items():
        pct += w * min(1.0, node_pct.get(node, 0.0))
    return round(min(99.0, pct), 1)


# ---------------- ComfyUI HTTP helpers ----------------

def comfy_get(path, timeout=6):
    with urllib.request.urlopen("http://%s:%d%s" % (COMFY_HOST, COMFY_PORT, path), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def comfy_post(path, payload, timeout=30):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        "http://%s:%d%s" % (COMFY_HOST, COMFY_PORT, path),
        data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def comfy_alive():
    try:
        comfy_get("/system_stats", timeout=3)
        return True
    except Exception:
        return False


# ---------------- hardware detection ----------------

def total_ram_gb():
    try:
        if sys.platform.startswith("win"):
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(stat)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
            return round(stat.ullTotalPhys / (1024 ** 3), 1)
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal"):
                    return round(int(line.split()[1]) / (1024 ** 2), 1)
    except Exception:
        return None
    return None


def gpu_info():
    """Prefer ComfyUI's own stats; fall back to nvidia-smi."""
    try:
        stats = comfy_get("/system_stats", timeout=3)
        for dev in stats.get("devices", []):
            if dev.get("type") == "cuda":
                return {
                    "name": dev.get("name", "").replace("cuda:0 ", "").strip(),
                    "vram_total_gb": round(dev.get("vram_total", 0) / (1024 ** 3), 1),
                    "source": "comfyui",
                }
    except Exception:
        pass
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5)
        line = out.stdout.strip().splitlines()[0]
        name, mib = line.rsplit(",", 1)
        return {"name": name.strip(), "vram_total_gb": round(float(mib.strip()) / 1024, 1),
                "source": "nvidia-smi"}
    except Exception:
        return None


def model_status():
    """Which required files does ComfyUI actually see?"""
    try:
        info = comfy_get("/object_info", timeout=10)
    except Exception:
        return {"reachable": False}
    out = {"reachable": True, "gguf_node": "UnetLoaderGGUF" in info}

    def file_list(node, field):
        try:
            return info[node]["input"]["required"][field][0]
        except Exception:
            return []

    unets = file_list("UnetLoaderGGUF", "unet_name")
    clips = file_list("CLIPLoader", "clip_name")
    vaes = file_list("VAELoader", "vae_name")

    def has(lst, needle):
        return any(needle.lower() in f.lower() for f in lst)

    out["unet_files"] = [f for f in unets if "ti2v" in f.lower() or "wan2.2" in f.lower()]
    out["has_q4"] = has(unets, "q4_k_m")
    out["has_q3"] = has(unets, "q3_k_m")
    out["has_q5"] = has(unets, "q5_k_m")
    out["has_umt5"] = has(clips, "umt5_xxl")
    out["has_vae"] = has(vaes, "wan2.2_vae")
    return out


# ---------------- workflow builder ----------------

def build_workflow(prompt, negative, width, height, seed, unet_name, start_image=None):
    wf = {
        "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": unet_name}},
        "2": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "wan2.2_vae.safetensors"}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": negative}},
        "6": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["1", 0], "shift": 8.0}},
        "10": {"class_type": "Wan22ImageToVideoLatent", "inputs": {
            "vae": ["3", 0], "width": width, "height": height, "length": 121, "batch_size": 1}},
        "11": {"class_type": "KSampler", "inputs": {
            "model": ["6", 0], "positive": ["4", 0], "negative": ["5", 0],
            "latent_image": ["10", 0], "seed": seed, "steps": 20, "cfg": 5.0,
            "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1.0}},
        "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["3", 0]}},
        "13": {"class_type": "ImageFromBatch", "inputs": {
            "image": ["12", 0], "batch_index": 120, "length": 1}},
        "14": {"class_type": "Wan22ImageToVideoLatent", "inputs": {
            "vae": ["3", 0], "width": width, "height": height, "length": 121,
            "batch_size": 1, "start_image": ["13", 0]}},
        "15": {"class_type": "KSampler", "inputs": {
            "model": ["6", 0], "positive": ["4", 0], "negative": ["5", 0],
            "latent_image": ["14", 0], "seed": seed + 1, "steps": 20, "cfg": 5.0,
            "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1.0}},
        "16": {"class_type": "VAEDecode", "inputs": {"samples": ["15", 0], "vae": ["3", 0]}},
        "17": {"class_type": "ImageFromBatch", "inputs": {
            "image": ["16", 0], "batch_index": 1, "length": 120}},
        "18": {"class_type": "ImageBatch", "inputs": {"image1": ["12", 0], "image2": ["17", 0]}},
        "19": {"class_type": "CreateVideo", "inputs": {"images": ["18", 0], "fps": 24}},
        "21": {"class_type": "SaveVideo", "inputs": {
            "video": ["19", 0], "filename_prefix": "zaki-motion/ZakiMotion",
            "format": "auto", "codec": "auto"}},
    }
    if start_image:
        wf["20"] = {"class_type": "LoadImage", "inputs": {"image": start_image}}
        wf["10"]["inputs"]["start_image"] = ["20", 0]
    return wf


# ---------------- websocket progress listener ----------------

def ws_recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("closed")
        buf += chunk
    return buf


def ws_send_pong(sock, payload):
    mask = os.urandom(4)
    header = struct.pack("!BB", 0x8A, 0x80 | len(payload))
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    sock.sendall(header + mask + masked)


def ws_read_message(sock):
    """Return one complete text message or None on close."""
    chunks = []
    while True:
        b1, b2 = struct.unpack("!BB", ws_recv_exact(sock, 2))
        fin = b1 & 0x80
        opcode = b1 & 0x0F
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", ws_recv_exact(sock, 2))[0]
        elif length == 127:
            length = struct.unpack("!Q", ws_recv_exact(sock, 8))[0]
        payload = ws_recv_exact(sock, length) if length else b""
        if opcode == 0x8:
            return None
        if opcode == 0x9:
            ws_send_pong(sock, payload)
            continue
        if opcode in (0x1, 0x2, 0x0):
            chunks.append(payload)
            if fin:
                return b"".join(chunks)


def handle_ws_event(msg):
    mtype = msg.get("type")
    data = msg.get("data", {})
    pid = data.get("prompt_id")
    if mtype == "progress" and pid:
        node = str(data.get("node", ""))
        value, vmax = data.get("value", 0), max(1, data.get("max", 1))
        with _jobs_lock:
            job = _jobs.setdefault(pid, {"node_pct": {}, "started": time.time()})
            job["node_pct"][node] = value / vmax
            job["state"] = "running"
            job["stage"] = STAGE_LABELS.get(node, job.get("stage", ""))
            if value >= vmax:
                job["node_pct"][node] = 1.0
    elif mtype == "executing" and pid:
        node = data.get("node")
        if node is not None:
            with _jobs_lock:
                job = _jobs.setdefault(pid, {"node_pct": {}, "started": time.time()})
                job["state"] = "running"
                job["stage"] = STAGE_LABELS.get(str(node), "")
                job.setdefault("node_pct", {}).setdefault(str(node), 0.0)
    elif mtype == "execution_error" and pid:
        set_job(pid, state="error",
                error="%s: %s" % (data.get("exception_type", "خطأ"),
                                  data.get("exception_message", "")))
    elif mtype == "execution_interrupted" and pid:
        set_job(pid, state="error", error="أُوقف التوليد")
    elif mtype == "execution_success" and pid:
        set_job(pid, state="finishing")


def ws_listener():
    while True:
        try:
            sock = socket.create_connection((COMFY_HOST, COMFY_PORT), timeout=10)
            key = base64.b64encode(os.urandom(16)).decode()
            handshake = (
                "GET /ws?clientId=%s HTTP/1.1\r\nHost: %s:%d\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
                % (CLIENT_ID, COMFY_HOST, COMFY_PORT, key))
            sock.sendall(handshake.encode())
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = sock.recv(1024)
                if not chunk:
                    raise ConnectionError("handshake failed")
                buf += chunk
            while True:
                raw = ws_read_message(sock)
                if raw is None:
                    break
                try:
                    handle_ws_event(json.loads(raw.decode("utf-8")))
                except Exception:
                    continue
        except Exception:
            pass
        time.sleep(3)


# ---------------- job finalization ----------------

def finalize_job(prompt_id):
    """After success: pull the video file info from history."""
    try:
        hist = comfy_get("/history/%s" % prompt_id, timeout=10)
        outputs = hist.get(prompt_id, {}).get("outputs", {})
        for node_out in outputs.values():
            for key in ("videos", "gifs", "images"):
                for item in node_out.get(key, []) or []:
                    params = urllib.parse.urlencode({
                        "filename": item.get("filename", ""),
                        "subfolder": item.get("subfolder", ""),
                        "type": item.get("type", "output"),
                    })
                    set_job(prompt_id, state="done", video_url="/api/video?" + params,
                            finished=time.time())
                    return
        set_job(prompt_id, state="error", error="انتهى التوليد بس ما لقيت ملف الفيديو")
    except Exception as e:
        set_job(prompt_id, state="error", error="تعذر قراءة النتيجة: %s" % e)


# ---------------- HTTP handler ----------------

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(length) if length else b""

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if path == "/api/status":
                alive = comfy_alive()
                self._json({
                    "comfy": alive,
                    "gpu": gpu_info(),
                    "ram_total_gb": total_ram_gb(),
                    "models": model_status() if alive else {"reachable": False},
                })
            elif path == "/api/progress":
                pid = qs.get("prompt_id", [""])[0]
                job = get_job(pid)
                if not job:
                    self._json({"state": "unknown"})
                elif job.get("state") == "finishing":
                    finalize_job(pid)
                    self._json(self._public_job(get_job(pid)))
                else:
                    self._json(self._public_job(job))
            elif path == "/api/video":
                query = urllib.parse.urlencode({
                    "filename": qs.get("filename", [""])[0],
                    "subfolder": qs.get("subfolder", [""])[0],
                    "type": qs.get("type", ["output"])[0],
                })
                self._proxy_raw("/view?" + query)
            elif path == "/api/interrupt":
                try:
                    comfy_post("/interrupt", {})
                    self._json({"ok": True})
                except Exception as e:
                    self._json({"ok": False, "error": str(e)}, 502)
            elif path == "/" or path == "/index.html":
                self._serve_file("index.html", "text/html; charset=utf-8")
            elif path == "/الدليل" or path == "/guide":
                self._serve_file("README.md", "text/plain; charset=utf-8")
            else:
                self._json({"error": "not found"}, 404)
        except BrokenPipeError:
            pass
        except Exception as e:
            self._json({"error": str(e)}, 500)

    def _public_job(self, job):
        if not job:
            return {"state": "unknown"}
        out = {"state": job.get("state", "queued"),
               "stage": job.get("stage", ""),
               "percent": overall_percent(job),
               "elapsed": round(time.time() - job.get("started", time.time()))}
        if job.get("state") == "done":
            out["percent"] = 100
            out["video_url"] = job.get("video_url")
        if job.get("error"):
            out["error"] = job.get("error")
        return out

    def _proxy_raw(self, comfy_path):
        conn = http.client.HTTPConnection(COMFY_HOST, COMFY_PORT, timeout=300)
        conn.request("GET", comfy_path)
        resp = conn.getresponse()
        data = resp.read()
        self.send_response(resp.status)
        ctype = resp.getheader("Content-Type") or "application/octet-stream"
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        try:
            if parsed.path == "/api/upload":
                filename = self.headers.get("X-Filename", "start.png")
                filename = os.path.basename(filename)
                data = self._read_body()
                if not data:
                    self._json({"error": "empty upload"}, 400)
                    return
                boundary = "----zakimotion" + uuid.uuid4().hex
                body = (
                    ("--%s\r\nContent-Disposition: form-data; name=\"image\"; "
                     "filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n"
                     % (boundary, filename)).encode()
                    + data + ("\r\n--%s--\r\n" % boundary).encode())
                req = urllib.request.Request(
                    "http://%s:%d/upload/image" % (COMFY_HOST, COMFY_PORT),
                    data=body,
                    headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary},
                    method="POST")
                with urllib.request.urlopen(req, timeout=60) as r:
                    result = json.loads(r.read().decode())
                self._json({"name": result.get("name", filename)})
            elif parsed.path == "/api/generate":
                payload = json.loads(self._read_body().decode("utf-8"))
                prompt = (payload.get("prompt") or "").strip()
                if not prompt:
                    self._json({"error": "اكتب وصف الفيديو أولاً"}, 400)
                    return
                negative = payload.get("negative") or ""
                width = int(payload.get("width", 832))
                height = int(payload.get("height", 480))
                seed = int(payload.get("seed", uuid.uuid4().int % (2 ** 63)))
                unet = payload.get("unet", "Wan2.2-TI2V-5B-Q4_K_M.gguf")
                start_image = payload.get("start_image")
                wf = build_workflow(prompt, negative, width, height, seed, unet, start_image)
                resp = comfy_post("/prompt", {"prompt": wf, "client_id": CLIENT_ID})
                pid = resp["prompt_id"]
                set_job(pid, state="queued", stage="في الطابور", node_pct={},
                        started=time.time())
                self._json({"prompt_id": pid, "seed": seed})
            else:
                self._json({"error": "not found"}, 404)
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:600]
            self._json({"error": "ComfyUI رفض الطلب: %s" % detail}, 502)
        except BrokenPipeError:
            pass
        except Exception as e:
            self._json({"error": str(e)}, 500)

    def _serve_file(self, name, ctype):
        full = os.path.join(BASE_DIR, name)
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    threading.Thread(target=ws_listener, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = "http://127.0.0.1:%d" % PORT
    print("ZAKI Motion يشتغل على %s" % url)
    print("ComfyUI: %s" % ("متصل" if comfy_alive() else "غير متصل بعد - شغّله أولاً"))
    threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
