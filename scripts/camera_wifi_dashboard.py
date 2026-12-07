"""Local USB signal and camera preview dashboard for the wireless XIAO."""

from __future__ import annotations

import argparse
import base64
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
import time
from urllib.parse import quote

import serial
from websockets.sync.client import connect


def saved_access_token():
    token = os.environ.get("ACCESSIBLE_AI_TOKEN", "")
    if not token and os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                token = winreg.QueryValueEx(key, "ACCESSIBLE_AI_TOKEN")[0]
        except OSError:
            pass
    return token


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>XIAO camera and signal monitor</title>
<style>
:root{color-scheme:dark;font-family:system-ui,sans-serif;background:#0c1320;color:#eaf2ff}
*{box-sizing:border-box}body{max-width:1050px;margin:0 auto;padding:24px 18px 60px}
h1{font-size:clamp(1.7rem,4vw,2.5rem);margin:.1em 0}.sub{color:#aebdd2;line-height:1.5}
.top{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}
.badge{padding:8px 13px;border:1px solid #455771;border-radius:99px;font-weight:700;background:#253348}
.badge.ok{background:#123d34;color:#a5f7c8;border-color:#338e6e}.badge.bad{background:#4d202a;color:#ffbbc0;border-color:#a35761}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:22px 0}
.card,.panel{background:#172337;border:1px solid #344660;border-radius:16px;padding:18px;min-width:0}
.card small,.label{color:#aebdd2}.value{font-size:1.35rem;font-weight:750;margin:9px 0 4px;overflow-wrap:anywhere}
.active{color:#8ff0bb}.inactive{color:#b8c6d9}.warn{color:#ffd58c}
.signals{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:12px 0 22px}
.signals .card{border-top-width:5px}.button{border-top-color:#47bfff}.led{border-top-color:#ffc35c}.motor{border-top-color:#b28cff}
.count{font-variant-numeric:tabular-nums;color:#d5e1f2}.controls{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}
.camera-panel{margin:12px 0 22px}.camera-preview{position:relative;min-height:260px;background:#05090d;border-radius:12px;display:grid;place-items:center;overflow:hidden}
.camera-preview img{display:block;width:100%;max-height:70vh;object-fit:contain}.camera-preview:fullscreen{border-radius:0;background:#000}
.camera-preview:fullscreen img{max-height:100vh;height:100%;width:100%}.camera-preview:fullscreen .preview-message{position:absolute;bottom:16px;left:16px;right:16px;text-align:center}
.preview-message{padding:24px;color:#aebdd2;text-align:center}.camera-controls{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:12px 0}
[hidden]{display:none!important}
button{font:inherit;font-weight:700;color:#101725;background:#9fe5ff;border:0;border-radius:10px;padding:11px 15px;cursor:pointer}
button:hover{background:#c3f0ff}button:disabled{opacity:.5;cursor:wait}.motor-btn{background:#d6b9ff}
ol{max-height:340px;overflow:auto;padding-left:24px;margin:12px 0 0}li{padding:5px 0;border-bottom:1px solid #293950;font-variant-numeric:tabular-nums}
.note{border-left:4px solid #ffc35c;padding-left:13px;color:#e4d2a7;line-height:1.5}
@media(max-width:760px){.grid{grid-template-columns:repeat(2,1fr)}.signals{grid-template-columns:1fr}}
</style></head><body>
<div class="top"><div><h1>XIAO camera and signal monitor</h1><div class="sub">Wireless camera firmware · USB diagnostics · this PC only</div></div><span id="usb" class="badge bad">Connecting to COM3…</span></div>
<p class="sub">Press the physical button to watch the signal path. While preview is active, a button press saves a high-resolution photo to the running app's gallery. Output test buttons do not take a photo.</p>
<div class="grid">
<section class="card"><small>Camera</small><div id="camera" class="value inactive">Waiting</div></section>
<section class="card"><small>Phone hotspot</small><div id="wifi" class="value inactive">Waiting</div></section>
<section class="card"><small>Server WebSocket</small><div id="ws" class="value inactive">Waiting</div></section>
<section class="card"><small>Request</small><div id="pending" class="value inactive">Waiting</div></section>
</div>
<section class="panel camera-panel"><strong>Live camera preview</strong><div class="camera-controls"><button id="fullScreen">Full screen</button><span id="streamState" class="sub">Connecting to local app…</span></div><div id="cameraPreview" class="camera-preview"><img id="cameraFrame" alt="Live XIAO camera preview" hidden><div id="previewMessage" class="preview-message">Waiting for a camera frame.</div></div><p class="sub">Low-resolution preview only. The dashboard keeps no image files.</p></section>
<div class="signals">
<section class="card button"><small>D1 · physical button input</small><div id="button" class="value inactive">Waiting</div><div id="presses" class="count">0 presses</div></section>
<section class="card led"><small>D3 · LED pin command</small><div id="led" class="value inactive">Waiting</div><div id="ledCount" class="count">0 on commands</div></section>
<section class="card motor"><small>D0 · motor pin command</small><div id="motor" class="value inactive">Waiting</div><div id="motorCount" class="count">0 on pulses</div></section>
</div>
<section class="panel"><strong>Test outputs without sending a photo</strong><div class="controls"><button id="testLed">Turn LED on for 3 seconds</button><button id="testMotor" class="motor-btn">Buzz motor twice</button><button id="retryCamera">Retry camera probe</button></div><div id="commandResult" class="sub">Ready.</div></section>
<section class="panel" style="margin-top:12px"><strong>Event log</strong><div class="sub">Newest first. No image or answer text is saved.</div><ol id="events"></ol></section>
<p class="note"><strong>What this proves:</strong> HIGH means the XIAO commanded that pin on. It does not prove electricity reached the external LED or motor. If D3 shows HIGH while the LED stays dark, check the D3 → resistor → LED → GND contacts. A quick camera flash can be missed; use the three-second LED test above.</p>
<div id="host" class="sub"></div>
<script>
let lastSequence=-1,lastFrameSequence=-1;
const set=(id,text,on)=>{const el=document.getElementById(id);el.textContent=text;el.className='value '+(on?'active':'inactive')};
async function poll(){
 try{
  const response=await fetch('/status',{cache:'no-store'});if(!response.ok)throw Error('Dashboard unavailable');
  const data=await response.json(),b=data.board,s=data.signals,stream=data.camera_stream;
  const usb=document.getElementById('usb');usb.textContent=data.connected?'USB connected':'Waiting for USB board';usb.className='badge '+(data.connected?'ok':'bad');
  set('camera',b.camera==='ready'?'Ready':b.camera||'Waiting',b.camera==='ready');
  set('wifi',b.wifi==='connected'?'Connected':b.wifi||'Waiting',b.wifi==='connected');
  set('ws',b.ws==='connected'?'Connected':b.ws||'Waiting',b.ws==='connected');
  set('pending',b.pending==='yes'?'Awaiting result':b.pending==='no'?'Idle':'Waiting',b.pending==='yes');
  set('button',s.button?'PRESSED':'Released',s.button);set('led',s.led?'HIGH · commanded ON':'LOW · commanded OFF',s.led);
  set('motor',s.motor?'HIGH · commanded ON':'LOW · commanded OFF',s.motor);
  document.getElementById('presses').textContent=s.presses+' presses';
  document.getElementById('ledCount').textContent=s.led_on+' on commands';
  document.getElementById('motorCount').textContent=s.motor_on+' on pulses';
  document.getElementById('host').textContent=b.host?'Stored server: '+b.host+':'+b.port+' · TLS '+b.tls+' · token stored: '+b.auth:'';
  const frame=document.getElementById('cameraFrame'),message=document.getElementById('previewMessage');
  document.getElementById('streamState').textContent=stream.connected?'Local app connected':stream.problem?'Local app connection: '+stream.problem:'Waiting for local app on port 8765';
  if(stream.frame_fresh){
   if(stream.frame_sequence!==lastFrameSequence){lastFrameSequence=stream.frame_sequence;frame.src='/camera.jpg?sequence='+lastFrameSequence}
   frame.hidden=false;message.hidden=true;
  }else{frame.hidden=true;message.hidden=false;message.textContent=b.camera==='error'?'Camera probe failed on the XIAO. Retry the probe or check the camera connection.':stream.connected?'Waiting for a camera frame…':'Start the Accessible AI server on port 8765.'}
  if(data.sequence!==lastSequence){lastSequence=data.sequence;const list=document.getElementById('events');list.replaceChildren();
   for(const item of [...data.events].reverse()){const li=document.createElement('li');li.textContent=item.time+' · '+item.message;list.append(li)}}
 }catch(error){const usb=document.getElementById('usb');usb.textContent='Dashboard disconnected';usb.className='badge bad'}
}
async function command(name){const result=document.getElementById('commandResult');result.textContent='Sending '+name+' test…';
 try{const response=await fetch('/command',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({command:name})});
  if(!response.ok)throw Error('XIAO did not accept the command');result.textContent=name==='camera retry'?'Camera probe requested; watch Camera and Event log.':name+' command sent; watch the pin state and physical part.'}
 catch(error){result.textContent=error.message}}
document.getElementById('testLed').onclick=()=>command('led');
document.getElementById('testMotor').onclick=()=>command('buzz');
document.getElementById('retryCamera').onclick=()=>command('camera retry');
document.getElementById('fullScreen').onclick=()=>document.getElementById('cameraPreview').requestFullscreen();
poll();setInterval(poll,200);
</script></body></html>""".encode("utf-8")


class CameraStream:
    """Keep only the newest low-resolution JPEG from the local app."""

    def __init__(self, app_port: int, token: str):
        self.url = f"ws://127.0.0.1:{app_port}/ws?preview=1"
        if token:
            self.url += "&token=" + quote(token, safe="")
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.connected = False
        self.frame = None
        self.frame_at = 0.0
        self.frame_sequence = 0
        self.problem = ""

    def snapshot(self):
        with self.lock:
            return {"connected": self.connected, "problem": self.problem,
                    "frame_sequence": self.frame_sequence,
                    "frame_fresh": self.frame is not None and
                    time.monotonic() - self.frame_at < 3}

    def current_frame(self):
        with self.lock:
            if self.frame is None or time.monotonic() - self.frame_at >= 3:
                return None
            return self.frame

    def run(self):
        while not self.stop.is_set():
            try:
                with connect(self.url, open_timeout=5, close_timeout=2,
                             max_size=2 * 1024 * 1024) as socket:
                    socket.send(json.dumps({"type": "stream_subscribe", "enabled": True}))
                    with self.lock:
                        self.connected = True
                        self.problem = ""
                    while not self.stop.is_set():
                        try:
                            raw = socket.recv(timeout=2)
                        except TimeoutError:
                            continue
                        message = json.loads(raw)
                        if message.get("type") != "stream_frame":
                            continue
                        frame = base64.b64decode(message["data"], validate=True)
                        if len(frame) > 100_000 or not frame.startswith(b"\xff\xd8"):
                            continue
                        with self.lock:
                            self.frame = frame
                            self.frame_at = time.monotonic()
                            self.frame_sequence += 1
            except Exception as error:
                with self.lock:
                    self.problem = type(error).__name__
            finally:
                with self.lock:
                    self.connected = False
            self.stop.wait(2)


class Bridge:
    def __init__(self, port: str):
        self.port = port
        self.serial = None
        self.lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.stop = threading.Event()
        self.events = deque(maxlen=40)
        self.sequence = 0
        self.connected = False
        self.board = {}
        self.signals = {"button": 0, "presses": 0, "led": 0, "led_on": 0,
                        "motor": 0, "motor_on": 0}

    def event(self, message: str):
        with self.lock:
            self.sequence += 1
            self.events.append({"time": time.strftime("%H:%M:%S"), "message": message})

    def send(self, command: str):
        with self.write_lock:
            if self.serial is None:
                raise serial.SerialException("XIAO USB port is unavailable")
            self.serial.write((command + "\n").encode("ascii"))

    def snapshot(self):
        with self.lock:
            return {"connected": self.connected, "board": dict(self.board),
                    "signals": dict(self.signals), "events": list(self.events),
                    "sequence": self.sequence}

    @staticmethod
    def fields(line: str):
        return dict(item.split("=", 1) for item in line.split()[1:] if "=" in item)

    def consume(self, line: str):
        if line.startswith("camera="):
            with self.lock:
                self.board = self.fields("status " + line)
        elif line.startswith("signals "):
            values = self.fields(line)
            try:
                current = {name: int(values[name]) for name in self.signals}
            except (ValueError, KeyError):
                return
            with self.lock:
                old = dict(self.signals)
                self.signals = current
            for key, label in (("presses", "D1 button pressed"),
                               ("led_on", "D3 LED commanded ON"),
                               ("motor_on", "D0 motor commanded ON")):
                if current[key] > old[key]:
                    self.event(f"{label} (count {current[key]})")
        elif line in {"WS connected", "WS disconnected", "WS error",
                      "Photo send failed", "Capture failed: no image buffer",
                      "Capture unavailable: camera, Wi-Fi, server, or prior request",
                      "Request rejected by server", "OK led", "OK buzz"}:
            self.event(line)
        elif line.startswith("Request ") and line.rsplit(" ", 1)[-1] in {"accepted", "ready", "failed"}:
            self.event(line)
        elif line.startswith("Photo sent (") and line.endswith(" bytes JPEG)"):
            self.event(line)
        elif line.startswith(("Camera init result:", "Camera still unavailable",
                              "Camera ready", "Camera stream ", "Capture failed:")):
            self.event(line)

    def run(self):
        while not self.stop.is_set():
            try:
                self.serial = serial.Serial(self.port, 115200, timeout=0.08, write_timeout=1)
                with self.lock:
                    self.connected = True
                self.event("USB serial connected")
                next_signals = next_status = 0.0
                while not self.stop.is_set():
                    now = time.monotonic()
                    if now >= next_signals:
                        self.send("signals")
                        next_signals = now + 0.18
                    if now >= next_status:
                        self.send("status")
                        next_status = now + 2
                    line = self.serial.readline().decode("utf-8", errors="replace").strip()
                    if line:
                        self.consume(line)
            except (OSError, serial.SerialException):
                with self.lock:
                    self.connected = False
                    self.board = {}
                if self.serial is not None:
                    try:
                        self.serial.close()
                    except OSError:
                        pass
                    self.serial = None
                self.stop.wait(0.5)


class Handler(BaseHTTPRequestHandler):
    bridge: Bridge
    camera_stream: CameraStream

    def log_message(self, _format, *_args):
        pass

    def respond(self, code: int, body: bytes = b"", content_type: str = "text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self'; connect-src 'self'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            self.respond(200, PAGE, "text/html; charset=utf-8")
        elif path == "/status":
            status = self.bridge.snapshot()
            status["camera_stream"] = self.camera_stream.snapshot()
            self.respond(200, json.dumps(status).encode(), "application/json")
        elif path == "/camera.jpg":
            frame = self.camera_stream.current_frame()
            if frame is None:
                self.respond(503)
            else:
                self.respond(200, frame, "image/jpeg")
        else:
            self.respond(404)

    def do_POST(self):
        if self.path != "/command" or self.headers.get("Content-Type") != "application/json":
            return self.respond(404)
        origin = self.headers.get("Origin")
        if origin and origin != f"http://127.0.0.1:{self.server.server_port}":
            return self.respond(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 100:
                return self.respond(400)
            command = json.loads(self.rfile.read(length))["command"]
            if command not in {"led", "buzz", "camera retry"}:
                return self.respond(400)
            self.bridge.send(command)
        except (ValueError, KeyError, json.JSONDecodeError):
            return self.respond(400)
        except (OSError, serial.SerialException):
            return self.respond(503)
        self.respond(204)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default="COM3", help="XIAO serial port")
    parser.add_argument("--http-port", type=int, default=8766)
    parser.add_argument("--app-port", type=int, default=8765,
                        help="Local Accessible AI server port for camera frames")
    args = parser.parse_args()
    bridge = Bridge(args.port)
    camera_stream = CameraStream(args.app_port, saved_access_token())
    Handler.bridge = bridge
    Handler.camera_stream = camera_stream
    worker = threading.Thread(target=bridge.run, daemon=True)
    worker.start()
    stream_worker = threading.Thread(target=camera_stream.run, daemon=True)
    stream_worker.start()
    print(f"XIAO camera and signal monitor: http://127.0.0.1:{args.http_port}/", flush=True)
    try:
        ThreadingHTTPServer(("127.0.0.1", args.http_port), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        bridge.stop.set()
        camera_stream.stop.set()
        if bridge.serial is not None:
            bridge.serial.close()


if __name__ == "__main__":
    main()
