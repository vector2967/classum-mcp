"""파서 자체 점검(네트워크 없음): uv run python check.py"""
import io
import zipfile

from classum_mcp.server import _doc_text, _files, _office_text

doc = '{"version":1,"blocks":[{"t":"p","nodes":[{"t":"txt","txt":"시험 "},{"t":"link","link":"https://x.y","nodes":[{"t":"txt","txt":"안내"}]}]},{"t":"p","nodes":[{"t":"txt","txt":"둘째 줄"}]}]}'
assert _doc_text(doc) == "시험 안내 (https://x.y)\n둘째 줄", _doc_text(doc)
assert _doc_text('{"ops":[{"insert":"a"},{"insert":{"image":"x"}},{"insert":"b\\n"}]}') == "ab"
assert _doc_text(None) == ""

f = _files({"a": [{"attachments": [{"url": "p/q.pdf", "name": "q.pdf", "size": 2048}]}], "b": {"attachments": [{"url": "p/q.pdf"}]}})
assert f == ["- q.pdf (2KB) path=p/q.pdf"], f

b = io.BytesIO()
with zipfile.ZipFile(b, "w") as z:
    for n in (10, 2):
        z.writestr(f"ppt/slides/slide{n}.xml", f'<p:sld><a:p><a:r><a:t>슬라이드{n} &amp; 끝</a:t></a:r></a:p><a:p><a:r><a:t>둘</a:t></a:r></a:p></p:sld>')
t = _office_text(b.getvalue())
assert t.index("슬라이드2") < t.index("슬라이드10") and "슬라이드2 & 끝\n둘" in t, t
from classum_mcp.server import _kst
assert _kst("2026-12-21T14:59:00.000Z", "%m-%d({요일}) %H:%M") == "12-21(월) 23:59"
print("ok")
