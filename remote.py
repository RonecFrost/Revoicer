"""Opt-in private LAN controller. No microphone/audio endpoints."""
import ipaddress
import json
import queue
import secrets
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from concurrent.futures import Future, TimeoutError

class Remote:
    def __init__(self, ip, port=8765):
        addr=ipaddress.IPv4Address(ip)
        if not any(addr in ipaddress.IPv4Network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")):
            raise ValueError("Enter a private LAN IPv4 address (not 0.0.0.0).")
        self.token=secrets.token_urlsafe(24)
        self.inbox=queue.Queue(maxsize=32)
        remote=self
        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup()
                self.connection.settimeout(4)
            def log_message(self,*args): pass
            def reply(self,code,obj):
                data=json.dumps(obj,ensure_ascii=True).encode()
                self.send_response(code);self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store")
                self.end_headers();self.wfile.write(data)
            def handle_request(self,method):
                if not secrets.compare_digest(self.headers.get("Authorization","").encode(),("Bearer "+remote.token).encode()):
                    self.reply(401,{"message":"Incorrect token"});return
                if (method,self.path) not in {("GET","/presets"),("POST","/activate"),("POST","/apply"),("POST","/upload"),("POST","/bypass")}:
                    self.reply(404,{"message":"Unknown endpoint"});return
                try:
                    payload={}
                    if method=="POST":
                        size=int(self.headers.get("Content-Length","0"))
                        if not 0<size<=16384: raise ValueError("Invalid body size")
                        payload=json.loads(self.rfile.read(size))
                        if not isinstance(payload,dict): raise ValueError("Expected object")
                    f=Future();remote.inbox.put_nowait((self.path,payload,f))
                    self.reply(200,f.result(timeout=3))
                except TimeoutError:
                    f.cancel();self.reply(503,{"message":"PC busy"})
                except queue.Full: self.reply(503,{"message":"PC busy"})
                except Exception as e:
                    self.reply(400,{"message":str(e)})
            def do_GET(self):self.handle_request("GET")
            def do_POST(self):self.handle_request("POST")
        self.server=HTTPServer((ip,port),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
    def stop(self):
        self.server.shutdown()
        self.server.server_close()
