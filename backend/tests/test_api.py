import json
import struct

from fastapi.testclient import TestClient

from pacore.app import create_app


def test_state_library_play_queue(env):
    with TestClient(create_app()) as c:
        st = c.get("/api/state").json()
        assert st["mock_audio"] and st["library"]["tracks"] == 4
        assert st["outputs"]["current"]["kind"] == "usb"
        assert len(c.get("/api/library").json()) == 4
        assert {f["folder"] for f in c.get("/api/library/folders").json()} == {"music", "jazz", "announcements"}
        pl = c.get("/api/library/playlists").json()[0]
        assert len(c.get(f"/api/library/playlists/{pl['id']}").json()) == 2
        r = c.post("/api/play", json={"target": {"type": "folder", "folder": "music"}, "mode": "queue", "added_by": "vib"})
        assert r.json()["count"] == 2
        p = c.get("/api/player").json()
        assert p["current"] and p["layer"] == "queue" and len(p["queue"]["items"]) == 1
        tid = c.get("/api/library", params={"q": "cool"}).json()[0]["id"]
        c.post("/api/play", json={"target": {"type": "tracks", "ids": [tid]}, "mode": "now"})
        assert c.get("/api/player").json()["current"]["title"] == "Cool Vibes"
        assert c.post("/api/play", json={"target": {"type": "tracks", "ids": ["zz"]}}).status_code == 404
        assert c.post("/api/volume", json={"level": 33}).json()["volume"] == 33
        assert c.post("/api/library/rescan").json()["total"] == 4


def test_schedule_api(env):
    with TestClient(create_app()) as c:
        bad = c.post("/api/schedule", json={"name": "x", "time": "25:00", "target": {"type": "folder", "folder": "jazz"}})
        assert bad.status_code == 400
        e = c.post("/api/schedule", json={"name": "Jazz", "time": "09:00", "repeat": "weekdays", "volume": 50,
                                         "target": {"type": "folder", "folder": "jazz"}}).json()
        lst = c.get("/api/schedule").json()["entries"]
        assert lst[0]["next_run"] and lst[0]["repeat"] == "weekdays"
        assert c.post(f"/api/schedule/{e['id']}/run").json()["status"] == "started"
        p = c.get("/api/player").json()
        assert p["layer"] == "schedule" and p["effective_volume"] == 50
        assert c.delete(f"/api/schedule/{e['id']}").status_code == 200


def test_outputs_and_bluetooth_api(env):
    with TestClient(create_app()) as c:
        o = c.get("/api/outputs").json()
        assert [s["kind"] for s in o["sinks"]] == ["usb", "jack", "hdmi"]
        assert c.post("/api/outputs", json={"preference": "jack"}).json()["current"]["kind"] == "jack"
        devs = c.post("/api/bluetooth/scan", params={"seconds": 3}).json()
        mac = devs[0]["mac"]
        r = c.post(f"/api/bluetooth/{mac}/connect").json()
        assert r["connected"]
        c.post("/api/outputs", json={"preference": "bluetooth"})
        assert c.get("/api/outputs").json()["current"]["kind"] == "bluetooth"
        assert c.get("/api/bluetooth").json()["remembered"] == mac
        assert c.post("/api/bluetooth/zz/connect").status_code == 400
        assert c.post("/api/outputs/test").json()["ok"]
    # preference persisted in SQLite
    with TestClient(create_app()) as c:
        assert c.get("/api/outputs").json()["preference"] == "bluetooth"


def test_admin_pin(env, monkeypatch):
    monkeypatch.setenv("PA_ADMIN_PIN", "9")
    with TestClient(create_app()) as c:
        assert c.post("/api/player/stop").status_code == 401
        assert c.post("/api/outputs", json={"preference": "jack"}).status_code == 401
        assert c.post("/api/player/stop", headers={"X-PA-PIN": "9"}).status_code == 200
        # anyone may queue music
        assert c.post("/api/play", json={"target": {"type": "folder", "folder": "jazz"}}).status_code == 200


def test_ptt_websocket_pauses_music(env):
    app = create_app()
    with TestClient(app) as c:
        pa = app.state.pa
        c.post("/api/play", json={"target": {"type": "folder", "folder": "music"}})
        with c.websocket_connect("/ws/ptt") as a, c.websocket_connect("/ws/ptt") as b:
            a.send_text(json.dumps({"t": "hello", "name": "Ravi", "rate": 48000}))
            assert a.receive_json()["t"] == "welcome"
            b.send_text(json.dumps({"t": "hello", "name": "Asha"}))
            b.receive_json()
            a.send_text(json.dumps({"t": "claim"}))
            m = a.receive_json()
            while m["t"] != "granted":
                m = a.receive_json()
            assert pa.player.paused and pa.engine.hold
            b.send_text(json.dumps({"t": "claim"}))
            m = b.receive_json()
            while m["t"] == "floor":
                m = b.receive_json()
            assert m == {"t": "busy", "by": "Ravi"}
            before = pa.voice.bytes_written
            for _ in range(5):
                a.send_bytes(struct.pack("<960h", *([1000] * 960)))
            a.send_text(json.dumps({"t": "ping"}))
            m = a.receive_json()
            while m["t"] != "pong":
                m = a.receive_json()
            assert pa.voice.bytes_written - before >= 5 * 480 - 8
            a.send_text(json.dumps({"t": "release"}))
            m = a.receive_json()
            while m["t"] != "released":
                m = a.receive_json()


def test_static(env):
    with TestClient(create_app()) as c:
        assert "PA" in c.get("/").text
        assert c.get("/static/js/app.js").status_code == 200
