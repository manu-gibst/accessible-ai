"""Serve the XIAO camera/button diagnostic locally over its USB cable.

Install pyserial, flash firmware/camera_usb_web, then run this script. Nothing is
written to disk or sent to the Accessible AI app.
"""

from __future__ import annotations

import argparse
from contextlib import suppress
import json
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import serial


PAGE = b"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>XIAO USB Camera Test</title>
<style>
body{font:16px system-ui,sans-serif;max-width:850px;margin:24px auto;padding:0 16px;background:#10151f;color:#edf3ff}
h1{font-size:1.5rem}.box{background:#1c2635;border:1px solid #36465b;border-radius:12px;padding:16px;margin:12px 0}
img{display:block;width:100%;aspect-ratio:4/3;object-fit:contain;background:#080b10;border-radius:8px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.down{color:#72efa9}.dim{color:#a9b9d0}
#aiAnswer{white-space:pre-wrap}
@media(max-width:540px){.grid{grid-template-columns:1fr}}
</style>
<h1>XIAO USB Camera Test</h1><p class="dim" id="connection">Connecting...</p>
<div class="box"><img id="preview" alt="Live camera preview"><p class="dim" id="frames">Waiting for camera...</p></div>
<div class="grid"><div class="box">External button (D1)<h2 id="external">Waiting...</h2><span id="externalCount"></span></div>
<div class="box">Onboard B button<h2 id="boot">Waiting...</h2><span id="bootCount"></span></div></div>
<div class="box"><strong>Events</strong><ol id="events"></ol></div>
<div class="box"><button id="motorTest" type="button">Test vibrator (0.75 seconds)</button> <span class="dim" id="motorStatus">D0 is off until this button is clicked.</span></div>
<div class="box"><label><input type="checkbox" id="sendEnabled"> Send D1 button photos to Accessible AI on this PC</label>
<p class="dim" id="aiStatus">Off. Start the Accessible AI demo on port 8765, then check the box.</p>
<p id="aiAnswer"></p></div>
<p class="dim">Images stay in memory on this PC unless you enable sending above.</p>
<script>
let previous=null, shownFrame=-1, sending=false;
document.getElementById('motorTest').onclick=async()=>{
  const button=document.getElementById('motorTest'),status=document.getElementById('motorStatus');
  button.disabled=true;status.textContent='Sending test pulse...';
  try{const response=await fetch('/vibrate',{method:'POST'});
    if(!response.ok)throw Error('Board did not accept the pulse');
    status.textContent='D0 pulse sent. Did the motor buzz?';event('VIBRATOR TEST SENT (D0)')}
  catch(error){status.textContent=error.message}finally{button.disabled=false}
};
function event(message){const li=document.createElement('li');li.textContent=new Date().toLocaleTimeString()+' - '+message;
  const list=document.getElementById('events');list.prepend(li);while(list.children.length>30)list.lastElementChild.remove()}
function button(id,count,down,presses){const el=document.getElementById(id);el.textContent=down?'PRESSED':'Released';
  el.className=down?'down':'';document.getElementById(count).textContent=presses+' presses'}
async function submitPhoto(){
  if(sending)return;
  sending=true;
  const status=document.getElementById('aiStatus');
  const answer=document.getElementById('aiAnswer');
  answer.textContent='';status.textContent='Capturing a fresh frame...';
  try{
    await new Promise(resolve=>setTimeout(resolve,900));
    const photo=await fetch('/frame.jpg?send='+Date.now(),{cache:'no-store'});
    if(!photo.ok)throw Error('Camera frame unavailable');
    const blob=await photo.blob();
    const encoded=await new Promise((resolve,reject)=>{const reader=new FileReader();
      reader.onload=()=>resolve(String(reader.result).split(',')[1]);
      reader.onerror=()=>reject(Error('Could not read camera frame'));
      reader.readAsDataURL(blob)});
    status.textContent='Connecting to Accessible AI...';
    const socket=new WebSocket('ws://127.0.0.1:8765/ws');
    let baseline=null, submitted=false;
    socket.onmessage=(event)=>{const message=JSON.parse(event.data);
      if(!submitted&&message.type==='status'){
        baseline=message.request_id;
        socket.send(JSON.stringify({type:'image',data:encoded,prompt:''}));
        submitted=true;
        status.textContent='Photo sent; waiting for Accessible AI...';
        return;
      }
      if(message.type==='error'){status.textContent=message.message;sending=false;socket.close();return}
      if(message.type!=='status'||message.request_id<=baseline)return;
      if(message.phase==='generating')status.textContent='Photo accepted; generating...';
      else if(message.phase==='ready'){status.textContent='Answer ready';answer.textContent=message.response;sending=false;socket.close()}
      else if(message.phase==='error'){status.textContent=message.message;sending=false;socket.close()}};
    socket.onerror=()=>{status.textContent='Accessible AI is not running on port 8765';sending=false};
    socket.onclose=()=>{if(sending){status.textContent='Accessible AI connection closed';sending=false}};
  }catch(error){status.textContent=error.message;sending=false}
}
async function poll(){try{const response=await fetch('/status',{cache:'no-store'});if(!response.ok)throw Error(response.status);
  const current=await response.json();document.getElementById('connection').textContent=current.connected?'USB board connected':'Waiting for USB board...';
  button('external','externalCount',current.external_down,current.external_presses);
  button('boot','bootCount',current.boot_down,current.boot_presses);
  document.getElementById('frames').textContent=current.camera_ready?current.frames+' frames received':'Camera unavailable';
  if(current.frames!==shownFrame&&current.frames>0){shownFrame=current.frames;document.getElementById('preview').src='/frame.jpg?seq='+shownFrame}
  if(previous){if(current.external_presses>previous.external_presses){event('BUTTON PRESSED (D1)');
      if(document.getElementById('sendEnabled').checked)submitPhoto()}
    if(previous.external_down&&!current.external_down)event('BUTTON RELEASED (D1)');
    if(current.boot_presses>previous.boot_presses)event('BUTTON PRESSED (onboard B)');
    if(previous.boot_down&&!current.boot_down)event('BUTTON RELEASED (onboard B)')}
  previous=current;
}catch(e){document.getElementById('connection').textContent='Dashboard connection lost';previous=null}}
poll();setInterval(poll,250);
</script></html>"""


class Bridge:
    def __init__(self, port: str):
        self.port = port
        self.serial = None
        self.io_lock = threading.Lock()
        self.lock = threading.Lock()
        self.state = {"connected": False, "camera_ready": False,
                      "external_down": False, "external_presses": 0,
                      "boot_down": False, "boot_presses": 0, "frames": 0}
        self.frame = b""
        self.stop = threading.Event()

    def _exact(self, length: int, deadline: float) -> bytes:
        result = bytearray()
        while len(result) < length and time.monotonic() < deadline:
            result.extend(self.serial.read(length - len(result)))
        if len(result) != length:
            raise TimeoutError("USB reply timed out")
        return bytes(result)

    def _request(self, command: bytes) -> bytes:
        with self.io_lock:
            if self.serial is None:
                raise serial.SerialException("XIAO is disconnected")
            self.serial.write(command)
            deadline = time.monotonic() + 8
            marker = bytearray()
            while time.monotonic() < deadline:
                marker.extend(self.serial.read(1))
                if marker.endswith(b"XAIF"):
                    break
                if len(marker) > 4:
                    del marker[:-4]
            else:
                raise TimeoutError("XIAO did not reply")
            kind, length = struct.unpack("<cI", self._exact(5, deadline))
            if kind != command or length > 1_000_000:
                raise ValueError("Invalid XIAO packet")
            return self._exact(length, deadline)

    def run(self):
        last_frame = 0.0
        while not self.stop.is_set():
            try:
                if self.serial is None:
                    with self.io_lock:
                        self.serial = serial.Serial(self.port, 115200, timeout=0.2, write_timeout=2)
                    # Opening USB serial can reset the board; give its camera time to start.
                    self.stop.wait(2)
                    last_frame = 0.0
                status = json.loads(self._request(b"S"))
                with self.lock:
                    self.state.update(status)
                    self.state["connected"] = True
                if status["camera_ready"] and time.monotonic() - last_frame >= 0.7:
                    frame = self._request(b"F")
                    if frame.startswith(b"\xff\xd8") and frame.endswith(b"\xff\xd9"):
                        with self.lock:
                            self.frame = frame
                            self.state["frames"] += 1
                    last_frame = time.monotonic()
            except (TimeoutError, ValueError, serial.SerialException):
                with self.lock:
                    self.state["connected"] = False
                    self.state["camera_ready"] = False
                    self.state["external_down"] = False
                    self.state["boot_down"] = False
                    self.state["external_presses"] = 0
                    self.state["boot_presses"] = 0
                    self.state["frames"] = 0
                    self.frame = b""
                if self.serial is not None:
                    with self.io_lock:
                        with suppress(OSError, serial.SerialException):
                            self.serial.close()
                        self.serial = None
                self.stop.wait(0.5)
            self.stop.wait(0.1)


class Handler(BaseHTTPRequestHandler):
    bridge: Bridge

    def log_message(self, format, *args):
        pass  # Keep browser polling and camera URLs out of terminal logs.

    def do_POST(self):
        if self.path != "/vibrate":
            self.send_error(404)
            return
        try:
            self.bridge._request(b"V")
        except (TimeoutError, ValueError, serial.SerialException):
            self.send_error(503, "XIAO did not accept motor test")
            return
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if self.path == "/":
            content_type, body = "text/html; charset=utf-8", PAGE
        elif self.path == "/status":
            with self.bridge.lock:
                body = json.dumps(self.bridge.state).encode()
            content_type = "application/json"
        elif self.path.startswith("/frame.jpg"):
            with self.bridge.lock:
                body = self.bridge.frame
            if not body:
                self.send_error(503, "Waiting for camera")
                return
            content_type = "image/jpeg"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default="COM3", help="XIAO USB serial port")
    parser.add_argument("--http-port", type=int, default=8766)
    args = parser.parse_args()
    bridge = Bridge(args.port)
    Handler.bridge = bridge
    worker = threading.Thread(target=bridge.run, daemon=True)
    worker.start()
    address = f"http://127.0.0.1:{args.http_port}/"
    print(f"XIAO USB dashboard: {address}", flush=True)
    try:
        ThreadingHTTPServer(("127.0.0.1", args.http_port), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        bridge.stop.set()
        if bridge.serial is not None:
            with bridge.io_lock:
                bridge.serial.close()


if __name__ == "__main__":
    main()
