# classum-mcp — 클라썸 MCP 서버

Claude, Cursor 같은 AI에게 **내 클라썸(Classum) 과목 정보**를 물어볼 수 있게 해 주는 [MCP](https://modelcontextprotocol.io) 서버입니다.
주차별 강의자료, 공지, 커뮤니티 글, 첨부파일(PDF·PPT)을 내 계정으로 그때그때 읽어서 답합니다.

> "이번 주에 마감되는 과제 있어?" · "이번 주 새 공지 뭐 있어?" · "기초확률 3주차 자료 요약해줘"
> "기말고사 범위랑 고사장 정리해줘" · "내 성적 보여줘" · "교수님이 내 메시지 읽으셨어?"

- 비공식 프로젝트입니다. 클라썸(Classum)과 관계없습니다.
- **메시지 보내기 말고는 읽기 전용**입니다. 글·댓글을 쓰지 않고, 영상 재생·출석 진도·과제 제출도 건드리지 않습니다.
- 메시지는 AI가 먼저 미리보기를 보여 주고, 내가 보내라고 해야만 보냅니다.
- 내 계정으로 볼 수 있는 것만 봅니다. 로그인 정보는 내 PC에만 저장되고, 어디로도 보내지 않습니다.
- 기본값은 울산대학교 클라썸입니다. 다른 기관은 [기관 바꾸기](#다른-기관에서-쓰기)를 보세요.

## 설치

**준비물: [uv](https://docs.astral.sh/uv/getting-started/installation/) + Edge 또는 Chrome**

- Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
- macOS / Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`

그다음 쓰는 앱에 아래처럼 등록합니다. 처음 실행할 때 자동으로 내려받아 실행됩니다.

### Claude Code

```bash
claude mcp add --scope user classum -- uvx --from git+https://github.com/vector2967/classum-mcp classum-mcp
```

### Claude Desktop

설정 → 개발자 → 구성 편집(`claude_desktop_config.json`)에 추가하고 Claude Desktop을 다시 켭니다.

```json
{
  "mcpServers": {
    "classum": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/vector2967/classum-mcp", "classum-mcp"]
    }
  }
}
```

### 그 밖의 앱 (HTTP)

```bash
uvx --from git+https://github.com/vector2967/classum-mcp classum-mcp --http
```

`http://127.0.0.1:44611/mcp`로 연결합니다. 내 PC에서만 접속할 수 있습니다.

## 로그인

처음 질문하면 AI가 `login` 도구를 실행하고, **Edge(없으면 Chrome) 창**이 울산대 클라썸 페이지로 열립니다.
평소처럼 로그인(학교 SSO 포함)하면 창이 저절로 닫히고, 그다음부터는 다시 로그인할 필요가 없습니다.

미리 해 두려면 터미널에서 실행합니다.

```bash
uvx --from git+https://github.com/vector2967/classum-mcp classum-mcp login
```

### 어떻게 동작하나요

- 로그인 창은 이 도구 전용 브라우저 프로필(`~/.classum-mcp/profile`)을 씁니다. 평소 쓰는 브라우저 프로필은 건드리지 않습니다.
- 로그인되면 클라썸 웹이 쓰는 갱신용 토큰과 세션 키를 `~/.classum-mcp/auth.json`에 저장합니다. 비밀번호는 저장하지 않습니다.
- 접속용 토큰은 1시간짜리라서 필요할 때마다 알아서 새로 받습니다.
- 클라썸에서 로그아웃하거나 세션이 끊기면 AI가 다시 로그인 창을 띄웁니다.

> `auth.json`은 내 클라썸 계정에 들어갈 수 있는 열쇠입니다. 다른 사람과 공유하지 마세요.
> 그만 쓰려면 `~/.classum-mcp` 폴더를 지우면 됩니다.

## 도구

| 도구 | 하는 일 |
|---|---|
| `todo` | 모든 과목에서 마감이 다가오는 미완료 과제·퀴즈·설문, 출석 안 된 영상 |
| `grades` | 성적부(교수님이 공개한 점수), 전 과목 총점 또는 과목별 항목 |
| `submission` | 내 과제 제출 상태: 제출 시각, 점수·채점 상태, 낸 파일, 피드백 댓글 |
| `notifications` | 클라썸 알림센터(새 자료·과제 시작·공지·영상 미시청 알림) |
| `messages` / `message` | 받은·보낸 메시지와 본문(보낸 메시지는 상대가 읽은 시각까지) |
| `send_message` | 과목 운영자(교수·조교)에게 메시지 보내기(미리보기 → 확인 후 전송) |
| `spaces` | 내 과목 목록(`space_id`) |
| `weeks` | 과목의 주차와 기간, 이번 주 표시 |
| `week_contents` | 한 주차의 강의자료·영상·링크·첨부(기본: 이번 주) |
| `announcements` / `announcement` | 과목 공지 목록 / 본문과 첨부 |
| `recent` | 모든 과목의 최근 N일 공지를 한 번에 |
| `posts` | 커뮤니티 글과 첨부 |
| `read_file` | 첨부를 텍스트로 읽기(PDF·PPTX·DOCX·XLSX) |
| `download` | 첨부를 PC에 저장(기본: `다운로드/classum-mcp`) |
| `login` | 로그인 창 띄우기 |

## 다른 기관에서 쓰기

로그인 창이 여는 기관 페이지는 환경변수 `CLASSUM_ORG`로 바꿉니다.
클라썸 주소 `classum.com/main/org/<기관>/home`의 `<기관>` 부분을 넣고, 빈 값이면 클라썸 첫 화면이 열립니다.

```bash
claude mcp add --scope user classum -e CLASSUM_ORG=<기관> -- uvx --from git+https://github.com/vector2967/classum-mcp classum-mcp
```

## 문제 해결

- **브라우저를 못 띄웠다고 나올 때**: Edge나 Chrome을 설치하세요. 둘 다 쓸 수 없으면 `uvx --from git+https://github.com/vector2967/classum-mcp playwright install chromium`으로 브라우저를 받습니다.
- **새 버전 받기**: `uv cache clean classum-mcp`를 실행한 뒤 앱을 다시 켭니다.
- 클라썸 웹이 바뀌면 동작이 깨질 수 있습니다. 그럴 땐 이슈로 알려 주세요.

## 개발

```bash
uv run classum-mcp login     # 로그인
uv run python check.py       # 파서 점검(네트워크 없음)
```

## 라이선스

MIT
