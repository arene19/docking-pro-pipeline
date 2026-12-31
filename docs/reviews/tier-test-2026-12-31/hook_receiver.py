import http.server, json, time
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); body = self.rfile.read(n)
        with open("/tmp/hook.log", "a") as f:
            f.write(json.dumps({"t": time.strftime("%H:%M:%S"), "sig_header_present": "X-Arene-Signature" in self.headers, "sig_len": len(self.headers.get("X-Arene-Signature", "")), "body": body.decode("utf-8", "replace")[:400]}) + "\n")
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", 9911), H).serve_forever()
