"""클라썸(Classum) MCP 서버 — 내 과목의 주차 자료·공지·커뮤니티·첨부를 읽는다(읽기 전용).

인증: 처음 한 번 `classum-mcp login`(또는 login 도구)으로 브라우저 창에서 로그인하면
Firebase refresh token과 Session-Key를 ~/.classum-mcp/auth.json에 저장하고, 이후 1시간짜리 토큰은 알아서 갱신한다.
"""
import datetime as dt
import functools
import html
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor

from mcp.server.mcpserver import MCPServer

API = "https://api.classum.com"
CDN = "https://cdn.classum.com/"
SITE = "https://www.classum.com/"
HOME = pathlib.Path(os.environ.get("CLASSUM_MCP_HOME") or pathlib.Path.home() / ".classum-mcp")
AUTH = HOME / "auth.json"
ORG = os.environ.get("CLASSUM_ORG", "ulsan")  # 로그인 창이 여는 기관 페이지(classum.com/main/org/<ORG>/home)
KST = dt.timezone(dt.timedelta(hours=9))
UA = "Mozilla/5.0 classum-mcp"

mcp = MCPServer("classum", instructions=(
    "클라썸(Classum) 내 과목 정보: spaces로 과목 id를 찾고, weeks/week_contents로 주차별 강의자료, "
    "announcements·announcement로 공지, posts로 커뮤니티, recent로 전 과목 최근 공지, "
    "read_file로 첨부(PDF·PPTX·DOCX) 본문, download로 첨부 저장. 로그인이 필요하다고 나오면 login을 실행한다."))


# ── 인증 ──────────────────────────────────────────────────────────────
class NeedLogin(Exception):
    pass


_tok = {"id": None, "exp": 0.0}


def _auth() -> dict:
    try:
        return json.loads(AUTH.read_text("utf-8"))
    except (OSError, ValueError):
        raise NeedLogin("저장된 로그인 정보 없음")


def _id_token(force: bool = False) -> str:
    a = _auth()
    if force or not _tok["id"] or time.time() > _tok["exp"] - 120:
        body = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": a["refreshToken"]}).encode()
        req = urllib.request.Request(f"https://securetoken.googleapis.com/v1/token?key={a['apiKey']}", body, {
            "Content-Type": "application/x-www-form-urlencoded", "Referer": SITE, "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                j = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):  # refresh token 만료·폐기
                raise NeedLogin("로그인이 만료됨")
            raise
        _tok.update(id=j["id_token"], exp=time.time() + int(j["expires_in"]))
        if j.get("refresh_token") and j["refresh_token"] != a["refreshToken"]:
            _save_auth({**a, "refreshToken": j["refresh_token"]})
    return _tok["id"]


def _save_auth(a: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = AUTH.with_suffix(".tmp")
    tmp.write_text(json.dumps(a), "utf-8")
    tmp.replace(AUTH)


def api(path: str, body: dict | None = None):
    """GET, body를 주면 POST(JSON). 401(토큰 만료)은 처리 전 거절이라 POST도 한 번 다시 보낸다."""
    a = _auth()
    for i in range(2):
        req = urllib.request.Request(API + path, data=None if body is None else json.dumps(body).encode(), headers={
            "Authorization": "Bearer " + _id_token(force=i > 0), "Session-Key": a["sessionKey"],
            "Institute-Member-Id": str(a["memberId"]), "Client-Os": "web", "Client-Api-Version": "4.87.0",
            "Accept": "application/json", "Content-Type": "application/json", "User-Agent": UA})
        try:
            for k in range(3 if body is None else 1):  # 연결 끊김은 GET만 재시도(POST는 중복 전송 위험)
                try:
                    with urllib.request.urlopen(req, timeout=30) as r:
                        raw = r.read()
                        return json.loads(raw) if raw.strip() else {}
                except urllib.error.HTTPError:
                    raise
                except (urllib.error.URLError, ConnectionError, TimeoutError):
                    if k == (2 if body is None else 0):
                        raise RuntimeError(f"클라썸 서버에 연결하지 못했습니다: {path}") from None
                    time.sleep(0.5 * (k + 1))
        except urllib.error.HTTPError as e:
            if e.code == 401 and i == 0:
                continue
            if e.code in (401, 403) and "/spaces/" not in path:
                raise NeedLogin(f"API가 {e.code}를 돌려줌 — 세션이 끊겼을 수 있음")
            raise RuntimeError(f"클라썸 API {e.code}: {path}") from None


def tool(fn):
    """도구 등록 + 로그인 필요·API 오류를 사람이 읽을 문장으로."""
    @functools.wraps(fn)
    def w(*a, **k):
        try:
            return fn(*a, **k)
        except NeedLogin as e:
            return f"클라썸 로그인이 필요합니다({e}). login 도구를 실행해 열린 창에서 로그인하세요."
        except RuntimeError as e:
            return str(e)
    return mcp.tool()(w)


# 로그인 창 안에서 돌려 로그인 정보를 꺼내는 스크립트. 로그인 전이면 null.
GRAB_JS = """async () => {
  const ks = JSON.parse(localStorage.getItem("loginSessionKeys") || "null");
  if (!ks || !Object.keys(ks).length) return null;
  const users = await new Promise((res) => {
    const q = indexedDB.open("firebaseLocalStorageDb");
    q.onerror = () => res([]);
    q.onsuccess = () => { try {
      const g = q.result.transaction("firebaseLocalStorage", "readonly").objectStore("firebaseLocalStorage").getAll();
      g.onsuccess = () => res(g.result); g.onerror = () => res([]);
    } catch (e) { res([]); } };
  });
  const u = users.map((x) => x.value).find((v) => v && v.stsTokenManager && v.stsTokenManager.refreshToken);
  if (!u) return null;
  const key = ks[u.tenantId] ? u.tenantId : Object.keys(ks)[0];
  const inst = (key.match(/tn-(\\d+)/) || [])[1];
  if (!inst || !ks[key].sessionKey) return null;
  return { apiKey: u.apiKey, refreshToken: u.stsTokenManager.refreshToken, tenant: key, inst,
           sessionKey: ks[key].sessionKey, memberId: ks[key].mainProfileInstituteMemberId };
}"""


def login_cli(timeout: int = 300) -> int:
    """브라우저 창을 띄워 사용자가 로그인하면 정보를 저장한다. 전용 프로필이라 다음엔 로그인이 남아 있다."""
    from playwright.sync_api import Error, sync_playwright
    with sync_playwright() as p:
        ctx, last = None, None
        for ch in ("msedge", "chrome", None):  # PC에 깔린 Edge/Chrome 우선, 없으면 Playwright Chromium
            try:
                ctx = p.chromium.launch_persistent_context(str(HOME / "profile"), channel=ch, headless=False,
                                                           no_viewport=True)
                break
            except Error as e:
                last = e
        if not ctx:
            print(f"브라우저를 못 띄웠습니다. Edge나 Chrome을 설치하거나 `playwright install chromium`을 실행하세요.\n{last}")
            return 1
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(f"{SITE}main/org/{ORG}/home" if ORG else SITE)
        print("열린 창에서 클라썸에 로그인하세요(학교 SSO 포함). 로그인되면 창이 저절로 닫힙니다.", flush=True)
        end = time.time() + timeout
        while time.time() < end:
            try:
                got = next((g for pg in ctx.pages if "classum.com" in pg.url for g in [pg.evaluate(GRAB_JS)] if g), None)
            except Error:  # 페이지 이동 중이거나 사용자가 창을 닫음
                got = None
                if not ctx.pages:
                    break
            if got:
                _save_auth({**got, "savedAt": dt.datetime.now(KST).isoformat(timespec="seconds")})
                ctx.close()
                _tok.update(id=None, exp=0)
                n = len(api(f"/v4/institutes/{got['inst']}/spaces"))
                print(f"로그인 완료. 과목 {n}개를 볼 수 있습니다. 저장 위치: {AUTH}")
                return 0
            time.sleep(2)
        try:
            ctx.close()
        except Error:
            pass
    print("로그인을 확인하지 못했습니다(시간 초과 또는 창 닫힘). 다시 실행하세요.")
    return 1


@tool
def login() -> str:
    """클라썸 로그인 창(Edge/Chrome)을 띄운다. 사용자가 로그인하면 정보를 저장하고 창이 닫힌다(최대 5분).
    처음 쓸 때나 '로그인이 필요합니다'가 나올 때만 실행한다."""
    r = subprocess.run([sys.executable, "-m", "classum_mcp", "login"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=330, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    return (r.stdout + r.stderr).strip()


# ── 공통 ──────────────────────────────────────────────────────────────
def _inst() -> str:
    return str(_auth()["inst"])


def _kst(s: str | None, fmt: str = "%m-%d %H:%M") -> str:
    """ISO(UTC) → 한국 시각 문자열. fmt의 {요일}은 한글 요일로."""
    if not s:
        return ""
    t = dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(KST)
    return t.strftime(fmt.replace("{요일}", "월화수목금토일"[t.weekday()]))


def _doc_text(s) -> str:
    """docBlock(JSON 문자열) 또는 Quill delta → 글자. 링크는 (주소)로 덧붙인다."""
    if not s:
        return ""
    try:
        o = json.loads(s) if isinstance(s, str) else s
    except ValueError:
        return str(s)
    if isinstance(o, dict) and "ops" in o:
        return "".join(op["insert"] for op in o["ops"] if isinstance(op.get("insert"), str)).strip()

    def text(n) -> str:
        if isinstance(n, list):
            return "".join(text(x) for x in n)
        if not isinstance(n, dict):
            return ""
        out = n.get("txt", "") if n.get("t") == "txt" else ""
        out += "".join(text(v) for k, v in n.items() if isinstance(v, (list, dict)))
        if n.get("t") == "link" and isinstance(n.get("link"), str) and n["link"] not in out:
            out += f" ({n['link']})"
        return out

    blocks = o.get("blocks", []) if isinstance(o, dict) else []
    return "\n".join(text(b) for b in blocks).strip()


def _size(n) -> str:
    n = float(n or 0)
    return f"{n / 1048576:.1f}MB" if n >= 1048576 else f"{n / 1024:.0f}KB"


def _files(o) -> list[str]:
    """응답 어디에 있든 attachments를 모아 '- 이름 (크기) path=…'로."""
    out, seen = [], set()

    def walk(x):
        if isinstance(x, dict):
            for a in x.get("attachments") or []:
                if isinstance(a, dict) and isinstance(a.get("url"), str) and a["url"] not in seen:
                    seen.add(a["url"])
                    out.append(f"- {a.get('name') or a['url'].rsplit('/', 1)[-1]} ({_size(a.get('size'))}) path={a['url']}")
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(o)
    return out


def _clip(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n] + "…"


# ── 과목·주차 ──────────────────────────────────────────────────────────
@tool
def spaces(include_inactive: bool = False) -> str:
    """내 과목(스페이스) 목록: [space_id] 이름. 다른 도구에 space_id를 넘긴다."""
    rows = [f"[{s['id']}] {s.get('name')}" + ("" if s.get("isActive") is not False else " (종료)")
            for s in api(f"/v4/institutes/{_inst()}/spaces")
            if include_inactive or s.get("isActive") is not False]
    return "\n".join(rows) or "과목이 없습니다."


def _sections(space_id: int) -> list[dict]:
    secs = api(f"/v4/institutes/spaces/{space_id}/sections/summary")["list"]
    return [{**s, "wk": s.get("week") or i + 1} for i, s in enumerate(secs)]


def _current_week(secs: list[dict]) -> int | None:
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    return next((s["wk"] for s in secs if s.get("weekStartedAt") and s["weekStartedAt"] <= now <= s["weekEndedAt"]), None)


@tool
def weeks(space_id: int) -> str:
    """과목의 주차(섹션) 목록과 기간. 이번 주에는 ◀ 표시."""
    secs = _sections(space_id)
    cur = _current_week(secs)
    rows = [f"{s['wk']}. {s['title']}"
            + (f" ({_kst(s['weekStartedAt'], '%m-%d')} ~ {_kst(s['weekEndedAt'], '%m-%d')})" if s.get("weekStartedAt") else "")
            + (" ◀ 이번 주" if s["wk"] == cur else "") + (" [새 자료]" if s.get("hasNewContent") else "")
            for s in secs]
    return "\n".join(rows) or "주차가 없습니다."


@tool
def week_contents(space_id: int, week: int = 0, body_chars: int = 1500) -> str:
    """한 주차의 강의자료·영상·링크 콘텐츠: 제목, 종류, 출석 상태, 본문, 첨부(path). week=0이면 이번 주."""
    base = f"/v4/institutes/spaces/{space_id}"
    secs = _sections(space_id)
    week = week or _current_week(secs) or 0
    sec = next((s for s in secs if s["wk"] == week), None)
    if not sec:
        return f"{week}주차가 없습니다. weeks로 목록을 보세요."
    out = [f"# {sec['title']}"]
    for skip in range(0, 2000, 20):
        d = api(f"{base}/contents?order=ASC&sectionId={sec['id']}&take=20&skip={skip}")["data"]
        for it in d["spaceContents"]:
            c = it["content"]
            lec = c.get("lecture") or {}
            try:
                det = api(f"{base}/contents/{c['id']}?docBlockVersion=1")["data"]["content"]
                lec = det.get("lecture") or lec
            except RuntimeError as e:
                det = {}
                out.append(f"(상세 실패: {e})")
            head = f"\n## {lec.get('title') or c['id']} [{lec.get('lectureType', '?')}]"
            att = it.get("onlineAttendanceStatus")
            if att and att != "NONE":
                head += f" 출석:{att}"
            out.append(head + f" (content_id={c['id']}, {_kst(c.get('createdAt'))})")
            if lec.get("lectureType") in TASK_TYPES:
                score = f", 점수 {lec['score']}/{lec.get('maxScore')}" if lec.get("score") is not None else ""
                out.append(f"마감 {_kst(c.get('endedAt'), '%Y-%m-%d %H:%M') or '없음'} · "
                           f"{'완료' if (det or c).get('isComplete') else '미완료'}{score}")
            body = _doc_text(lec.get("descriptionDocBlock") or lec.get("description"))
            if body:
                out.append(_clip(body, body_chars))
            p = lec.get("provider") or {}
            if p.get("link"):
                out.append(f"영상: {p['link'].split('?')[0]}")  # ? 뒤는 사용자 id가 든 진도 토큰
            elif lec.get("lectureType") == "VOD":
                out.append("영상: 클라썸 자체 영상(앱에서 재생)")
            out += [f"링크: {u}" for u in lec.get("urls") or []]
            if lec.get("outlink"):
                out.append(f"링크: {lec['outlink']}")
            out += _files(det)
        if skip + 20 >= d["totalCount"]:
            break
    return "\n".join(out)


TASK_TYPES = ("ASSIGNMENT", "QUIZ", "SURVEY")
TYPE_KO = {"ASSIGNMENT": "과제", "QUIZ": "퀴즈", "SURVEY": "설문", "VOD": "영상"}


def _all_contents(space_id: int) -> list[dict]:
    """과목의 콘텐츠 전체(주차 구분 없이 한 번에)."""
    out = []
    for skip in range(0, 5000, 100):
        d = api(f"/v4/institutes/spaces/{space_id}/contents?order=ASC&take=100&skip={skip}")["data"]
        out += d["spaceContents"]
        if skip + 100 >= d["totalCount"]:
            return out
    return out


def _active_spaces() -> list[dict]:
    return [s for s in api(f"/v4/institutes/{_inst()}/spaces") if s.get("isActive") is not False]


def _each_space(fn, spaces: list[dict]) -> list:
    _id_token()  # 스레드들이 동시에 갱신하지 않게 먼저 한 번
    with ThreadPoolExecutor(8) as ex:
        return list(ex.map(fn, spaces))


@tool
def todo(days: int = 14) -> str:
    """전 과목 할 일: 마감이 N일 안에 있는 미완료 과제·퀴즈·설문, 출석 인정이 안 된 영상(출석 기간 중).
    마감 순으로 D-day와 함께. 이미 지난 것은 빼고, 과목·content_id를 같이 준다."""
    now = dt.datetime.now(dt.timezone.utc)
    lim, now_s = (now + dt.timedelta(days=days)).isoformat(), now.isoformat()

    def scan(s):
        try:
            items = _all_contents(s["id"])
        except RuntimeError:
            return []
        rows, vods = [], {}  # 영상은 (마감) 단위로 묶는다 — 특강 하나에 수십 개라서

        def when(end):
            left = dt.datetime.fromisoformat(end.replace("Z", "+00:00")) - now
            dday = f"D-{left.days}" if left.days else f"{int(left.total_seconds() // 3600)}시간 남음"
            return f"{dday} {_kst(end, '%m-%d({요일}) %H:%M')}"

        for it in items:
            c = it["content"]
            lec = c.get("lecture") or {}
            t = lec.get("lectureType")
            if t in TASK_TYPES and not c.get("isComplete"):
                end, start = c.get("endedAt"), c.get("startedAt")
            elif t == "VOD" and it.get("onlineAttendance") and it.get("onlineAttendanceStatus") != "PRESENT":
                end, start = it["onlineAttendance"].get("endedAt"), it["onlineAttendance"].get("startedAt")
            else:
                continue
            if not end or not (now_s <= end <= lim):
                continue
            if t == "VOD":
                vods.setdefault(end, []).append(lec.get("title") or "")
                continue
            rows.append((end, f"{when(end)} [{TYPE_KO.get(t, t)}] {s.get('name')} / {lec.get('title')}"
                              + (" (아직 안 열림)" if start and start > now_s else "")
                              + f" (space_id={s['id']}, content_id={c['id']})"))
        for end, titles in vods.items():
            ex = ", ".join(titles[:2]) + (" 등" if len(titles) > 2 else "")
            rows.append((end, f"{when(end)} [영상 출석] {s.get('name')} / 출석 안 된 영상 {len(titles)}개: {ex}"
                              f" (space_id={s['id']})"))
        return rows

    rows = sorted(r for rs in _each_space(scan, _active_spaces()) for r in rs)
    return "\n".join(r for _, r in rows) or f"{days}일 안에 마감되는 할 일이 없습니다."


@tool
def grades(space_id: int = 0) -> str:
    """성적부(교수님이 공개한 점수). space_id를 주면 항목별, 0이면 전 과목 총점만."""
    def one(sid: int) -> dict | None:
        try:
            return (api(f"/v4/statistics/spaces/{sid}/activity/grade") or {}).get("grade")
        except RuntimeError:
            return None

    if space_id:
        g = one(space_id)
        if not g or not g.get("categories"):
            return "공개된 성적이 없습니다."
        out = []
        for cat in g["categories"]:
            out.append(f"## {cat['name']} (반영 {cat.get('scorePercentage')}%) — {cat.get('acquiredScore')}")
            for it in cat.get("items") or []:
                got = it.get("convertedScore")
                out.append(f"- {it.get('name')}: 원점수 {it.get('acquiredScore') if it.get('acquiredScore') is not None else '-'}"
                           f"/{it.get('maxScore')}, 환산 {got if got is not None else '-'}/{it.get('convertedMaxScore')}")
        return "\n".join(out + [f"\n총점 {g.get('totalScore')} / 100"])
    rows = []
    for s, g in _each_space(lambda s: (s, one(s["id"])), _active_spaces()):
        if g and g.get("categories"):
            rows.append(f"[{s['id']}] {s.get('name')}: 총점 {g.get('totalScore')} / 100")
    return "\n".join(rows) or "공개된 성적이 없습니다."


@tool
def submission(space_id: int, content_id: int) -> str:
    """내 과제 제출 상태: 마감, 제출 시각, 점수·채점 상태, 내가 낸 본문·첨부(path), 교수님 피드백 댓글.
    content_id는 week_contents·todo가 준 값."""
    base = f"/v4/institutes/spaces/{space_id}/contents/{content_id}"
    c = api(f"{base}?docBlockVersion=1")["data"]["content"]
    lec = c.get("lecture") or {}
    aid = (lec.get("assignment") or {}).get("id")
    if lec.get("lectureType") != "ASSIGNMENT" or not aid:
        return "과제 콘텐츠가 아닙니다(퀴즈·설문은 아직 지원하지 않음)."
    out = [f"# {lec.get('title')}",
           f"마감 {_kst(c.get('endedAt'), '%Y-%m-%d({요일}) %H:%M') or '없음'}"
           + (" · 늦은 제출 허용" if lec.get("allowLateSubmit") else "")]
    s = api(f"{base}/assignments/{aid}/submits/me?docBlockVersion=1").get("data")
    if not s:
        return "\n".join(out + ["상태: **미제출**"])
    out.append(f"상태: 제출함 {_kst(s.get('submittedAt'), '%Y-%m-%d %H:%M')} · 채점 {s.get('reviewStatus')}"
               + (f" {_kst(s['reviewedAt'])}" if s.get("reviewedAt") else ""))
    if s.get("score") is not None:
        out.append(f"점수: {s['score']} / {lec.get('maxScore')}")
    body = _doc_text(s.get("docBlock") or s.get("body"))
    if body:
        out += ["", "내 제출 본문:", body]
    f = _files(s)
    if f:
        out += ["", "내 제출 파일:"] + f
    mid = str(_auth()["memberId"])  # 댓글 경로는 accountId가 아니라 이 기관 프로필의 userId를 쓴다
    uid = next((p["userId"] for p in api("/v4/auth/accounts/me/profiles").get("profiles", [])
                if str(p.get("instituteMemberId")) == mid), None)
    try:  # 화면의 '과제 코멘트'(관리자와 나만 보임)와 같은 목록
        cm = api(f"{base}/assignments/{aid}/reviewees/{uid}/comments/cursor?limit=30&cursorDirection=next").get("list", [])
    except RuntimeError:
        cm = []
    out += ["", f"과제 코멘트 {len(cm)}개" + ("" if cm else " (교수님 피드백 없음)")]
    for x in sorted(cm, key=lambda x: x.get("createdAt") or ""):
        a = x.get("author") or {}
        role = "학생" if (a.get("role") or {}).get("permission") == "PARTICIPANT" else "교수·조교"
        text = _doc_text(x.get("body")) or "(글 없음)"
        out.append(f"- {a.get('displayName', '')}({role}) {_kst(x.get('createdAt'))}: {text}")
        out += ["  " + f for f in _files(x)]
    return "\n".join(out).rstrip()


@tool
def notifications(unread_only: bool = False, cursor: str = "") -> str:
    """클라썸 알림센터(새 자료·과제 시작·공지·영상 미시청 알림 등) 최신순 20개씩. 다음 쪽은 끝의 cursor로."""
    q = ""
    if cursor:
        last_id, _, last_sort = cursor.partition(":")
        q = f"?lastId={last_id}&lastSort={last_sort or 1}"
    r = api(f"/institutes/{_inst()}/notifications{q}")
    rows = [f"{'•' if not n.get('isRead') else ' '} {_kst(n.get('createdAt'))} [{n.get('spaceName') or '기관'}] {n.get('title')}"
            for n in r.get("data", []) if not (unread_only and n.get("isRead"))]
    head = f"알림 (안 읽음 {r.get('badgeCount', '?')}개, •=안 읽음)"
    nxt = f"\n\n다음 쪽 cursor={r['lastId']}:{r.get('lastSort', 1)}" if r.get("lastId") and r.get("data") else ""
    return head + "\n" + ("\n".join(rows) or "없음.") + nxt


# ── 공지·커뮤니티 ──────────────────────────────────────────────────────
@tool
def announcements(space_id: int, page: int = 1, limit: int = 20, keyword: str = "") -> str:
    """과목 공지 목록(최신순): [announcement_id] 날짜 제목 (첨부 n) •안읽음. 본문은 announcement."""
    a = api(f"/v4/institutes/{_inst()}/spaces/{space_id}/announcements?page={page}&limit={limit}"
            f"&keyword={urllib.parse.quote(keyword)}")
    rows = [f"[{x['id']}] {_kst(x.get('publishedAt') or x.get('createdAt'))} {x['title']}"
            + (f" (첨부 {x['attachmentCount']})" if x.get("attachmentCount") else "")
            + ("" if x.get("isRead", True) else " •안읽음") for x in a["list"]]
    m = a.get("meta") or {}
    return ("\n".join(rows) or "공지가 없습니다.") + f"\n\n({m.get('page', page)}/{m.get('totalPages', 1)}쪽, 전체 {m.get('totalCount', len(rows))}개)"


@tool
def announcement(space_id: int, announcement_id: int) -> str:
    """공지 본문과 첨부(path)."""
    d = api(f"/v4/institutes/{_inst()}/spaces/{space_id}/announcements/{announcement_id}")
    who = (d.get("author") or {}).get("displayName", "")
    out = [f"# {d['title']}", f"{who} · {_kst(d.get('publishedAt') or d.get('createdAt'), '%Y-%m-%d %H:%M')}", "",
           _doc_text(d.get("contentDocBlock") or d.get("content"))]
    f = _files(d)
    return "\n".join(out + (["", "첨부:"] + f if f else []))


@tool
def recent(days: int = 7) -> str:
    """모든 진행 중 과목에서 최근 N일 공지를 모아 최신순으로: 과목 / [space_id:announcement_id] 날짜 제목."""
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).isoformat()
    inst, rows = _inst(), []

    def fetch(s):
        try:
            return s, api(f"/v4/institutes/{inst}/spaces/{s['id']}/announcements?page=1&limit=20&keyword=")["list"]
        except RuntimeError:
            return s, []
    for s, lst in _each_space(fetch, _active_spaces()):
        for x in lst:
            t = x.get("publishedAt") or x.get("createdAt") or ""
            if t >= since:
                rows.append((t, f"{s.get('name')} / [{s['id']}:{x['id']}] {_kst(t)} {x['title']}"
                             + ("" if x.get("isRead", True) else " •안읽음")))
    return "\n".join(r for _, r in sorted(rows, reverse=True)) or f"최근 {days}일 공지가 없습니다."


@tool
def posts(space_id: int, limit: int = 15, cursor: str = "", body_chars: int = 400) -> str:
    """커뮤니티 글(최신순): 제목, 작성자, 날짜, 본문 앞부분, 첨부(path). 다음 쪽은 끝에 나오는 cursor로."""
    q = f"limit={limit}&filter=all&contentDocBlockVersion=1" + (f"&cursor={urllib.parse.quote(cursor)}" if cursor else "")
    r = api(f"/v4/institutes/spaces/{space_id}/posts?{q}").get("data") or {}
    out = []
    for p in r.get("list", []):
        who = (p.get("author") or {}).get("displayName", "")
        body = _doc_text(p.get("contentDocBlock") or p.get("content"))
        out.append(f"## {p.get('title') or '(제목 없음)'} — {who}, {_kst(p.get('createdAt'))} (post_id={p['id']})")
        if body:
            out.append(_clip(body, body_chars))
        out += _files(p)
    nxt = (r.get("meta") or {}).get("nextCursor")
    return ("\n".join(out) or "글이 없습니다.") + (f"\n\n다음 쪽 cursor={nxt}" if nxt else "")


# ── 메시지(쪽지) ──────────────────────────────────────────────────────
def _pm() -> str:
    return f"/v4/institutes/{_inst()}/private-messages"


@tool
def messages(box: str = "inbox", keyword: str = "", unread_only: bool = False, cursor: str = "") -> str:
    """메시지함. box는 inbox(받은)·sent(보낸). [message_id] 날짜 과목 / 상대: 미리보기.
    보낸 메시지에는 상대가 읽은 시각을 붙인다. 본문은 message."""
    sent = box.lower() in ("sent", "outbox", "보낸", "발신", "발신함")
    q = f"boxType={'OUTBOX' if sent else 'INBOX'}&keyword={urllib.parse.quote(keyword)}"
    r = api(f"{_pm()}?{q}" + (f"&cursor={urllib.parse.quote(cursor)}" if cursor else ""))
    rows = []
    for m in r.get("list", []):
        other = (m.get("receiver") if sent else m.get("sender")) or {}
        read = m.get("receiverReadAt")
        if unread_only and not sent and read:
            continue
        tail = (f" (읽음 {_kst(read)})" if read else " (안 읽음)") if sent else ("" if read else " •안읽음")
        rows.append(f"[{m['id']}] {_kst(m.get('createdAt'))} {(m.get('space') or {}).get('name', '')} / "
                    f"{'→ ' if sent else ''}{other.get('displayName', '')}: {_clip(m.get('partialDescription') or '', 60)}{tail}")
    nxt = (r.get("meta") or {}).get("nextCursor")
    head = f"{'보낸' if sent else '받은'} 메시지" + ("" if sent else f" (안 읽음 {r.get('unreadCount', 0)})")
    return head + "\n" + ("\n".join(rows) or "없음.") + (f"\n\n다음 쪽 cursor={nxt}" if nxt else "")


@tool
def message(message_id: int) -> str:
    """메시지 본문과 첨부(path). 받은 메시지를 열면 클라썸에서 읽음으로 바뀔 수 있다."""
    m = api(f"{_pm()}/{message_id}")
    s, r = m.get("sender") or {}, m.get("receiver") or {}
    out = [f"과목: {(m.get('space') or {}).get('name', '')}",
           f"보낸 사람: {s.get('displayName', '')} → 받는 사람: {r.get('displayName', '')}",
           f"보낸 시각: {_kst(m.get('createdAt'), '%Y-%m-%d %H:%M')}"
           + (f" · 읽은 시각: {_kst(m['receiverReadAt'], '%Y-%m-%d %H:%M')}" if m.get("receiverReadAt") else " · 안 읽음"),
           "", m.get("description") or ""]
    f = _files(m)
    return "\n".join(out + (["", "첨부:"] + f if f else []))


@tool
def send_message(space_id: int, to: str, text: str, confirm: bool = False) -> str:
    """과목 운영자(교수·조교)에게 메시지를 보낸다. 학생은 운영자에게만 보낼 수 있다.
    to는 받는 사람 이름(일부여도 됨, 비우면 받을 수 있는 사람 목록). confirm=false면 미리보기만 돌려준다.
    반드시 미리보기를 사용자에게 보여 주고, 사용자가 보내라고 한 뒤에만 confirm=true로 다시 호출한다."""
    people = api(f"{_pm()}/sendable-spaces/{space_id}/receivers?keyword=").get("list", [])
    if not people:
        return "이 과목에서는 메시지를 보낼 수 있는 사람이 없습니다."
    names = ", ".join(p.get("displayName", "") for p in people)
    hit = [p for p in people if to and to.replace(" ", "") in p.get("displayName", "").replace(" ", "")]
    if len(hit) != 1:
        return (f"받는 사람을 하나로 정하지 못했습니다('{to}'). 보낼 수 있는 사람: {names}")
    if not text.strip():
        return "보낼 내용이 비어 있습니다."
    p = hit[0]
    if not confirm:
        return (f"[미리보기 — 아직 안 보냄]\n과목 space_id={space_id}\n받는 사람: {p.get('displayName')}\n"
                f"내용:\n{text}\n\n사용자가 확인하면 confirm=true로 다시 호출하세요.")
    r = api(_pm(), {"spaceId": space_id, "description": text, "receiveSpaceMemberIds": [p["spaceMemberId"]],
                    "attachments": []})
    top = (api(f"{_pm()}?boxType=OUTBOX&keyword=").get("list") or [{}])[0]
    ok = top.get("partialDescription", "").strip() and text.strip().startswith(top["partialDescription"].strip()[:20])
    return (f"보냈습니다 → {p.get('displayName')} (message_id={top.get('id')})" if ok
            else f"보내기 요청은 성공했지만 발신함에서 바로 확인되지 않았습니다. 응답: {json.dumps(r, ensure_ascii=False)[:300]}")


# ── 첨부 ──────────────────────────────────────────────────────────────
def _cdn_url(path: str) -> str:
    if path.startswith(CDN):
        return path
    if path.startswith("http"):
        raise RuntimeError("클라썸 첨부(path=… 또는 cdn.classum.com 주소)만 받습니다.")
    return CDN + urllib.parse.quote(path, safe="!*'()")


def _get_file(path: str) -> bytes:
    req = urllib.request.Request(_cdn_url(path), headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def _office_text(raw: bytes) -> str:
    """PPTX·DOCX·XLSX(zip 속 XML)의 글자. 슬라이드는 번호 순서대로."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    names = z.namelist()
    key = lambda n: int((re.search(r"(\d+)\.xml$", n) or [0, 0])[1])
    parts = (sorted([n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)], key=key)
             or [n for n in names if n == "word/document.xml"]
             or [n for n in names if n == "xl/sharedStrings.xml"])
    out = []
    for i, n in enumerate(parts, 1):
        xml = z.read(n).decode("utf-8", "replace")
        xml = re.sub(r"</(?:a:p|w:p|si)>", "<t>\n</t>", xml)  # 문단 끝 → 줄바꿈
        t = "".join(re.findall(r"<(?:a:t|w:t|t)(?:\s[^>]*)?>([^<]*)</(?:a:t|w:t|t)>", xml))
        out.append((f"--- {i}쪽 ---\n" if n.startswith("ppt/") else "") + t.strip())
    return html.unescape("\n".join(out))


@tool
def read_file(path: str, max_chars: int = 15000) -> str:
    """클라썸 첨부를 텍스트로 읽는다(PDF·PPTX·DOCX·XLSX·텍스트). path는 다른 도구가 준 path=… 값."""
    raw = _get_file(path)
    if raw[:5] == b"%PDF-":
        from pypdf import PdfReader
        out = []
        for i, p in enumerate(PdfReader(io.BytesIO(raw)).pages, 1):
            out.append(f"--- {i}쪽 ---\n{p.extract_text() or '(글자 없음: 이미지 쪽)'}")
            if sum(map(len, out)) > max_chars:
                break
        return "\n".join(out)[:max_chars]
    if raw[:2] == b"PK":
        try:
            return _office_text(raw)[:max_chars] or "글자가 없습니다(이미지뿐인 문서)."
        except zipfile.BadZipFile:
            pass
    try:
        return raw.decode("utf-8")[:max_chars]
    except UnicodeDecodeError:
        return f"글자를 뽑을 수 없는 형식입니다(HWP·이미지 등). download로 받아 직접 여세요."


@tool
def download(path: str, folder: str = "") -> str:
    """클라썸 첨부를 내 PC에 저장한다. folder를 비우면 다운로드/classum-mcp."""
    dest = pathlib.Path(folder).expanduser() if folder else pathlib.Path.home() / "Downloads" / "classum-mcp"
    dest.mkdir(parents=True, exist_ok=True)
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", urllib.parse.unquote(path.rsplit("/", 1)[-1])) or "file"
    f = dest / name
    for i in range(2, 1000):
        if not f.exists():
            break
        f = dest / f"{pathlib.Path(name).stem} ({i}){pathlib.Path(name).suffix}"
    f.write_bytes(_get_file(path))
    return f"저장함: {f} ({_size(f.stat().st_size)})"


# ── 실행 ──────────────────────────────────────────────────────────────
def main() -> None:
    """classum-mcp         → stdio MCP 서버
    classum-mcp login   → 로그인 창을 띄워 인증 저장
    classum-mcp --http [포트] → http://127.0.0.1:44611/mcp"""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if sys.argv[1:2] == ["login"]:
        sys.exit(login_cli())
    if "--http" in sys.argv:
        i = sys.argv.index("--http")
        port = int(sys.argv[i + 1]) if len(sys.argv) > i + 1 else 44611
        print(f"classum-mcp: http://127.0.0.1:{port}/mcp", file=sys.stderr)
        mcp.run("streamable-http", host="127.0.0.1", port=port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
