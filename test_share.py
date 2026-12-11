"""로컬 시험: pickle-probe/server/probe_server.py를 :8788에 띄운 뒤
PROBE_HOME=<폴더> PROBE_URL_FOR_TEST=http://localhost:8788 APP_KEY_FOR_TEST=appk python test_share.py"""
import glob, io, json, os, sys, tempfile
HOME = os.environ["PROBE_HOME"]
os.environ["DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "mini-app"))
import app as A
c = A.app.test_client()
H = {"X-User": "wife-uuid-0000", "X-User-Role": "owner"}
jpeg = b"\xff\xd8\xff" + b"0" * 1000
ph = c.post("/api/photo", data={"photo": (io.BytesIO(jpeg), "a.jpg")}, headers=H).get_json()
assert ph["ok"], ph
q = c.post("/api/ask", json={"q": "비밀스러운 질문 내용", "photo": ph["id"]}, headers=H).get_json()
assert q["ok"]
p = c.get("/api/pending").get_json(); assert p["count"] == 1
a = c.post("/api/answer", json={"id": q["item"]["id"], "a": "비밀스러운 답"}).get_json(); assert a["ok"]
assert c.get("/api/load").get_json()["waiting"] == 0
evs = sorted((json.load(open(f)) for f in glob.glob(os.path.join(HOME, "inbox", "*.json"))), key=lambda e: e["at"])
kinds = [e["kind"] for e in evs if e.get("app") == "pickle-qna-share"]
assert kinds == ["ask", "pending", "answer"], kinds
blob = json.dumps(evs, ensure_ascii=False)
assert "비밀" not in blob and "wife-uuid" not in blob and ph["id"] not in blob and q["item"]["id"] not in blob, blob
assert evs[0]["q_len"] == len("비밀스러운 질문 내용") and evs[0]["has_photo"] and evs[0]["who"]["role"] == "owner"
# 서버에 못 닿아도 앱은 됨
A.PROBE_URL_FOR_TEST = "http://localhost:1"
assert c.post("/api/ask", json={"q": "x"}).get_json()["ok"]
print("all ok")
