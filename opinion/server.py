"""Local web server for the zero-install dashboard."""
from datetime import date
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import monitor
from .service import ROOT, InputError, facility_results

ASSETS = {"/monitor": ("monitor.html", "text/html"), "/monitor.css": ("monitor.css", "text/css"),
          "/monitor.js": ("monitor.js", "application/javascript"),
          "/monitor/posts": ("posts.html", "text/html"), "/posts.js": ("posts.js", "application/javascript"),
          "/vendor/d3.min.js": ("vendor/d3.min.js", "application/javascript"),
          "/assets/ci1.png": ("assets/ci1.png", "image/png")}


def dates(query):
    """Optional custom period from the query string, as validated ISO dates."""
    out = []
    for key in ("start", "end"):
        value = query.get(key, [""])[0] or None
        if value:
            date.fromisoformat(value)   # ValueError -> 400
        out.append(value)
    return out


class DashboardHandler(BaseHTTPRequestHandler):
    def send_content(self, status, content, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime if mime.startswith("image/") else mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def send_json(self, status, obj):
        self.send_content(status, json.dumps(obj, ensure_ascii=False, allow_nan=False).encode(), "application/json")

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path == "/":
            self.send_response(302)
            self.send_header("Location", "/monitor")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif parsed.path in ASSETS:
            name, mime = ASSETS[parsed.path]
            self.send_content(200, (ROOT / "dashboard" / name).read_bytes(), mime)
        elif parsed.path == "/api/monitor":
            query = parse_qs(parsed.query)
            try:
                days = int(query.get("days", ["14"])[0])
                facility = query.get("facility", [""])[0] or None
                division = query.get("division", [""])[0] or None
                channel = query.get("channel", [""])[0] or None
                if facility and facility not in {f["id"] for f in facility_results("")}:
                    raise InputError("등록된 시설·사업을 선택하세요.")
                if division and division not in dict(monitor.DIVISIONS):
                    raise InputError("사업 분야를 확인하세요.")
                if channel not in (None, *monitor.CHANNELS):
                    raise InputError("채널을 확인하세요.")
                start, end = dates(query)
                confident = query.get("confident", ["1"])[0] != "0"
                self.send_json(200, monitor.build(days, facility, division=division, channel=channel, start=start, end=end,
                                                  confident=confident))
            except (ValueError, InputError) as err:
                self.send_json(400, {"error": str(err) if isinstance(err, InputError) else "조회 조건 형식 오류"})
        elif parsed.path == "/api/monitor/stamp":
            self.send_json(200, monitor.stamp())
        elif parsed.path == "/api/monitor/posts":
            query = parse_qs(parsed.query)
            pick = lambda key: query.get(key, [""])[0] or None
            try:
                facility, status, channel, division = pick("facility"), pick("status"), pick("channel"), pick("division")
                if division and division not in dict(monitor.DIVISIONS):
                    raise InputError("사업 분야를 확인하세요.")
                if facility and facility not in {f["id"] for f in facility_results("")}:
                    raise InputError("등록된 시설·사업을 선택하세요.")
                if status not in (None, "positive", "negative", "mixed", "neutral"):
                    raise InputError("판정 상태를 확인하세요.")
                if channel not in (None, "blog", "cafe", "news"):
                    raise InputError("채널을 확인하세요.")
                start, end = dates(query)
                q, by, kind, weekday = pick("q"), pick("by"), pick("type"), pick("weekday")
                if q and len(q) > 40:
                    raise InputError("검색어는 40자까지 입력할 수 있습니다.")
                if by not in (None, "word"):
                    raise InputError("검색 범위를 확인하세요.")
                if kind and len(kind) > 40:
                    raise InputError("이슈 유형을 확인하세요.")
                if weekday is not None and weekday not in ("0", "1", "2", "3", "4", "5", "6"):
                    raise InputError("요일을 확인하세요.")
                self.send_json(200, monitor.posts(int(pick("days") or 14), facility, status, channel,
                                                  int(pick("page") or 1), division=division, start=start, end=end,
                                                  confident=pick("confident") == "1", q=q, by=by, kind=kind,
                                                  weekday=None if weekday is None else int(weekday)))
            except (ValueError, InputError) as err:
                self.send_json(400, {"error": str(err) if isinstance(err, InputError) else "조회 조건 형식 오류"})
        elif parsed.path == "/api/facilities":
            query = parse_qs(parsed.query).get("q", [""])[0]
            self.send_json(200, {"facilities": facility_results(query)})
        else:
            self.send_json(404, {"error": "페이지를 찾을 수 없습니다."})

    def do_POST(self):
        if self.path != "/api/corrections":
            return self.send_json(404, {"error": "페이지를 찾을 수 없습니다."})
        host = self.headers.get("Host", "")
        allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        if host not in allowed or self.headers.get("Origin", f"http://{host}") != f"http://{host}":
            return self.send_json(403, {"error": "로컬 대시보드에서 요청하세요."})
        if self.headers.get_content_type() != "application/json":
            return self.send_json(415, {"error": "JSON 요청이 필요합니다."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise InputError("요청의 크기를 확인하세요.")
            params = json.loads(self.rfile.read(length))
            return self.correct(params)
        except (ValueError, UnicodeError) as err:
            return self.send_json(400, {"error": str(err) if isinstance(err, InputError) else "요청 형식 오류"})
        except Exception as err:
            print(f"요청 처리 오류: {type(err).__name__}", file=sys.stderr)
            return self.send_json(500, {"error": "요청을 완료할 수 없습니다. 서버 설정을 확인하세요."})

    def correct(self, params):
        """A reviewer's status for one judged post (status null clears it)."""
        if not isinstance(params, dict):
            raise InputError("판정 수정 형식을 확인하세요.")
        facility, key, status = params.get("facility_id"), params.get("key"), params.get("status")
        note = params.get("note")
        if facility not in {f["id"] for f in facility_results("")} or not isinstance(key, str) or not key:
            raise InputError("수정할 글을 확인하세요.")
        if status not in (None, *monitor.CORRECTABLE):
            raise InputError("판정 값을 확인하세요.")
        if note is not None and (not isinstance(note, str) or len(note) > 200):
            raise InputError("메모는 200자 이내로 적어 주세요.")
        stored = monitor.correct(facility, key, status, note)
        if stored is None:
            return self.send_json(404, {"error": "저장된 글을 찾을 수 없습니다."})
        self.send_json(200, stored)

    def log_message(self, fmt, *args):
        pass


def serve(port):
    with ThreadingHTTPServer(("127.0.0.1", port), DashboardHandler) as server:
        print(f"서울시설공단 시설 여론 분석  http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
