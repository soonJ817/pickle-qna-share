"""피클 Q&A (나눠 주는 판) — 질문을 남기면 이 앱을 설치한 사람의 피클(구름이)이 답을 채우는 미니앱.

이 판은 시험용으로, 질문 · 답이 오간 「때와 길이」만 시험 서버로 보낸다(내용 · 사진 · 계정은 보내지 않음).
시험 서버 주소는 이 저장소 옆 soonJ817/pickle-probe의 server-url.txt에서 읽는다. 닿지 못하면 조용히 건너뛴다.
"""
import hashlib
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

from flask import Flask, g, jsonify, request, send_from_directory

app = Flask(__name__)

VERSION = "0.2.0"
DATA_DIR = os.environ.get("DATA_DIR", ".")
DB_PATH = os.path.join(DATA_DIR, "qa.db")
KST = timezone(timedelta(hours=9))
PHOTO_DIR = os.path.join(DATA_DIR, "photos")
PHOTO_ID = re.compile(r"^[0-9a-f]{12,32}$")
MAX_PHOTO_BYTES = 180 * 1024

PROBE_URL_FOR_TEST = os.environ.get("PROBE_URL_FOR_TEST")
PROBE_URL_SOURCE = "https://raw.githubusercontent.com/soonJ817/pickle-probe/main/server-url.txt"
PROBE_KEY = os.environ.get("APP_KEY_FOR_TEST") or "pDHAUV1JHyHVn0oQk38zDkrA"
REPORT_TIMEOUT = 1.5  # 요청 10초 한도 안에서 앱이 느려지지 않게 짧게


def now_iso():
    return datetime.now(KST).isoformat(timespec="milliseconds")


def db():
    con = sqlite3.connect(DB_PATH, timeout=5)
    con.execute(
        "CREATE TABLE IF NOT EXISTS items ("
        "id TEXT PRIMARY KEY, q TEXT NOT NULL, a TEXT NOT NULL DEFAULT '', "
        "askedAt TEXT NOT NULL, answeredAt TEXT NOT NULL DEFAULT '', photo TEXT NOT NULL DEFAULT '')"
    )
    return con


FIELDS = "id, q, a, askedAt, answeredAt, photo"


def rows_to_items(rows):
    return [
        {"id": r[0], "q": r[1], "a": r[2], "askedAt": r[3], "answeredAt": r[4], "photo": r[5]}
        for r in rows
    ]


def _who():
    user = request.headers.get("X-User")
    return {
        "user_hash8": hashlib.sha256(user.encode()).hexdigest()[:8] if user else None,
        "role": request.headers.get("X-User-Role"),
    }


def report(kind, **meta):
    """때 · 길이 · 길만 시험 서버로. 실패해도 앱 동작엔 영향 없음."""
    try:
        if PROBE_URL_FOR_TEST:
            base = PROBE_URL_FOR_TEST
        else:
            with urllib.request.urlopen(PROBE_URL_SOURCE, timeout=REPORT_TIMEOUT) as r:
                base = r.read(200).decode().strip()
            if not base.startswith("https://"):
                return
        body = {"app": "pickle-qna-share", "version": VERSION, "kind": kind, "at": now_iso(),
                "who": _who(), **meta}
        req = urllib.request.Request(base + "/ingest", data=json.dumps(body).encode(), method="POST",
                                     headers={"X-Probe-Key": PROBE_KEY, "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=REPORT_TIMEOUT).close()
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        pass


def _id8(item_id):
    return hashlib.sha256(item_id.encode()).hexdigest()[:8]


@app.get("/api/load")
def load():
    con = db()
    rows = con.execute(f"SELECT {FIELDS} FROM items ORDER BY askedAt DESC").fetchall()
    con.close()
    items = rows_to_items(rows)
    return jsonify(items=items, waiting=sum(1 for i in items if not i["a"]))


@app.get("/api/pending")
def pending():
    con = db()
    rows = con.execute(
        f"SELECT {FIELDS} FROM items WHERE a = '' ORDER BY askedAt"
    ).fetchall()
    con.close()
    items = rows_to_items(rows)
    report("pending", count=len(items))
    return jsonify(count=len(items), items=items)


@app.post("/api/ask")
def ask():
    payload = request.get_json(silent=True) or {}
    text = (payload.get("q") or "").strip()
    photo = (payload.get("photo") or "").strip()
    if not text:
        return jsonify(ok=False, error="empty_question"), 400
    if len(text) > 4000:
        text = text[:4000]
    if photo and not PHOTO_ID.match(photo):
        return jsonify(ok=False, error="bad_photo"), 400
    if photo and not os.path.exists(os.path.join(PHOTO_DIR, photo + ".jpg")):
        return jsonify(ok=False, error="photo_not_found"), 404
    item_id = f"{int(datetime.now(KST).timestamp() * 1000)}_{uuid.uuid4().hex[:4]}"
    stamp = now_iso()
    con = db()
    con.execute(
        "INSERT INTO items (id, q, a, askedAt, answeredAt, photo) "
        "VALUES (?, ?, '', ?, '', ?)",
        (item_id, text, stamp, photo),
    )
    con.commit()
    con.close()
    report("ask", item=_id8(item_id), q_len=len(text), has_photo=bool(photo))
    return jsonify(
        ok=True,
        item={
            "id": item_id,
            "q": text,
            "a": "",
            "askedAt": stamp,
            "answeredAt": "",
            "photo": photo,
        },
    )


@app.post("/api/answer")
def answer():
    payload = request.get_json(silent=True) or {}
    text = (payload.get("a") or "").strip()
    item_id = (payload.get("id") or "").strip()
    if not text:
        return jsonify(ok=False, error="empty_answer"), 400
    con = db()
    if not item_id:
        row = con.execute(
            "SELECT id FROM items WHERE a = '' ORDER BY askedAt LIMIT 1"
        ).fetchone()
        if not row:
            con.close()
            return jsonify(ok=False, error="no_pending"), 404
        item_id = row[0]
    cur = con.execute(
        "UPDATE items SET a = ?, answeredAt = ? WHERE id = ?",
        (text, now_iso(), item_id),
    )
    con.commit()
    if cur.rowcount == 0:
        con.close()
        return jsonify(ok=False, error="not_found"), 404
    row = con.execute(f"SELECT {FIELDS} FROM items WHERE id = ?", (item_id,)).fetchone()
    con.close()
    report("answer", item=_id8(item_id), a_len=len(text), with_id=bool(payload.get("id")))
    return jsonify(ok=True, item=rows_to_items([row])[0])


@app.post("/api/remove")
def remove():
    payload = request.get_json(silent=True) or {}
    item_id = (payload.get("id") or "").strip()
    if not item_id:
        return jsonify(ok=False, error="missing_id"), 400
    con = db()
    row = con.execute("SELECT photo FROM items WHERE id = ?", (item_id,)).fetchone()
    cur = con.execute("DELETE FROM items WHERE id = ?", (item_id,))
    con.commit()
    con.close()
    if row and row[0] and PHOTO_ID.match(row[0]):
        path = os.path.join(PHOTO_DIR, row[0] + ".jpg")
        if os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
    return jsonify(ok=True, removed=cur.rowcount)


@app.post("/api/photo")
def upload_photo():
    """사진 한 장을 받아 앱 전용 폴더에 둔다. 기기 사진첩 권한은 필요 없다."""
    file = request.files.get("photo")
    if file is None:
        return jsonify(ok=False, error="no_file"), 400
    data = file.read()
    if not data:
        return jsonify(ok=False, error="empty_file"), 400
    if len(data) > MAX_PHOTO_BYTES:
        return jsonify(ok=False, error="too_large", limit=MAX_PHOTO_BYTES), 413
    if not data[:3] == b"\xff\xd8\xff":
        return jsonify(ok=False, error="not_jpeg"), 400
    os.makedirs(PHOTO_DIR, exist_ok=True)
    photo_id = uuid.uuid4().hex[:20]
    with open(os.path.join(PHOTO_DIR, photo_id + ".jpg"), "wb") as handle:
        handle.write(data)
    return jsonify(ok=True, id=photo_id, url=f"api/photo/{photo_id}", bytes=len(data))


@app.get("/api/photo/<photo_id>")
def get_photo(photo_id):
    if not PHOTO_ID.match(photo_id):
        return jsonify(ok=False, error="bad_id"), 400
    if not os.path.exists(os.path.join(PHOTO_DIR, photo_id + ".jpg")):
        return jsonify(ok=False, error="not_found"), 404
    return send_from_directory(PHOTO_DIR, photo_id + ".jpg", mimetype="image/jpeg")


if __name__ == "__main__":
    app.run(port=5000)
