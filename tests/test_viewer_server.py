"""Servidor do visualizador: lista e troca de demo (CS-40), sem navegador."""

import json
import threading
import time
import urllib.request
from urllib.error import HTTPError

from cs2coach.viewer import make_server, safe_demo_path


def test_safe_demo_path_so_dentro_da_pasta(tmp_path):
    demos = tmp_path / "demos"; demos.mkdir()
    (demos / "a.dem").write_bytes(b"x")
    (demos / "nota.txt").write_text("x")
    (tmp_path / "fora.dem").write_bytes(b"x")
    assert safe_demo_path(demos, "a.dem") == (demos / "a.dem").resolve()
    for ruim in ["../fora.dem", "nota.txt", "nao_existe.dem", "", str(tmp_path / "fora.dem"), "..\\fora.dem", ".a.dem"]:
        assert safe_demo_path(demos, ruim) is None, ruim


def _req(url, data=None, origin=None):
    r = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(), method="POST" if data is not None else "GET")
    if origin:
        r.add_header("Origin", origin)
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_trocar_de_demo_pelo_servidor(tmp_path):
    demos = tmp_path / "demos"; demos.mkdir()
    (demos / "a.dem").write_bytes(b"x"); (demos / "b.dem").write_bytes(b"y")
    pedidos = []

    def loader(path, progress):
        progress("Lendo a demo…"); pedidos.append(path.name); time.sleep(0.05)
        return {"/api/meta.json": json.dumps({"file": path.name}).encode()}

    srv, port = make_server({"/api/meta.json": b'{"file": "a.dem"}'}, 18765, loader, demos, "a.dem")
    th = threading.Thread(target=srv.serve_forever, daemon=True); th.start()
    base = f"http://127.0.0.1:{port}"
    try:
        code, d = _req(base + "/api/demos")
        assert code == 200 and d["can_open"] and {x["name"] for x in d["demos"]} == {"a.dem", "b.dem"}
        assert [x["current"] for x in d["demos"] if x["name"] == "a.dem"] == [True]
        assert _req(base + "/api/open", {"name": "../x.dem"})[0] == 400                 # fora da pasta
        assert _req(base + "/api/open", {"name": "b.dem"}, origin="http://exemplo.com")[0] == 403
        code, d = _req(base + "/api/open", {"name": "b.dem"}, origin=base)
        assert code == 200 and d["ok"]
        for _ in range(100):
            st = _req(base + "/api/status")[1]
            if st["status"] == "ready":
                break
            time.sleep(0.02)
        assert st == {"status": "ready", "step": "", "error": None, "demo": "b.dem"}
        assert pedidos == ["b.dem"]
        assert _req(base + "/api/meta.json")[1] == {"file": "b.dem"}                   # arquivos trocados
    finally:
        srv.shutdown(); srv.server_close()


def test_erro_ao_abrir_vai_para_o_status(tmp_path):
    demos = tmp_path / "demos"; demos.mkdir(); (demos / "a.dem").write_bytes(b"x")

    def loader(path, progress):
        raise ValueError("A demo não tem eventos de tiro (weapon_fire).")

    srv, port = make_server({}, 18785, loader, demos)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        assert _req(base + "/api/open", {"name": "a.dem"})[0] == 200
        for _ in range(100):
            st = _req(base + "/api/status")[1]
            if st["status"] != "loading":
                break
            time.sleep(0.02)
        assert st["status"] == "error" and "weapon_fire" in st["error"]
    finally:
        srv.shutdown(); srv.server_close()
