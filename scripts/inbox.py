"""Optional one-session loopback inbox for rendered, public WCL tables only."""
import argparse,json,secrets,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,HTTPServer
from urllib.parse import parse_qs

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)
    def log_message(self,*args): pass
    def allowed(self):
        return self.headers.get("Host")==host and self.path==path
    def do_GET(self):
        if not self.allowed(): return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type","text/html; charset=utf-8")
        self.send_header("Content-Security-Policy","default-src 'none'; form-action 'self'; frame-ancestors 'none'")
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(f"""<!doctype html><title>Local WCL import</title><p>Saved {len(saved)} batches locally</p><form method=post><label>Observed JSON<textarea name=data></textarea></label><button>Save locally</button><button name=stop value=yes>Finish</button></form>""".encode())
    def do_POST(self):
        if not self.allowed() or self.headers.get("Origin")!="http://"+host: return self.send_error(403)
        size=int(self.headers.get("Content-Length",0))
        if not 0<size<=16000000:return self.send_error(413)
        try:
            form=parse_qs(self.rfile.read(size).decode(),max_num_fields=3)
            if form.get("stop")==["yes"]: self.server.finished=True
            else:
                data=json.loads(form["data"][0])
                if not isinstance(data,dict) or not {"url","pages"}<=data.keys():raise ValueError()
                file=folder/f"batch-{len(saved):03}.json"
                with file.open("x",encoding="utf-8") as f:json.dump(data,f,ensure_ascii=False)
                saved.append(file)
        except (ValueError,KeyError,RecursionError):return self.send_error(400)
        if self.server.finished:
            self.send_response(200)
            self.send_header("Content-Type","text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(f"Finished. Saved {len(saved)} batches locally.".encode())
            return
        self.send_response(303)
        self.send_header("Location",path)
        self.end_headers()

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    folder=p.parse_args().folder
    folder.mkdir(parents=True,exist_ok=False)
    saved=[]
    path="/"+secrets.token_urlsafe(24)
    with HTTPServer(("127.0.0.1",0),Handler) as server:
        server.timeout=2
        server.finished=False
        host=f"127.0.0.1:{server.server_port}"
        (folder/"inbox.url").write_text("http://"+host+path,encoding="utf-8")
        print("http://"+host+path,flush=True)
        deadline=time.monotonic()+2400
        while not server.finished and time.monotonic()<deadline:server.handle_request()
        (folder/"inbox.url").unlink(missing_ok=True)

