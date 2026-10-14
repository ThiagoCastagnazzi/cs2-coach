"""Visualizador de demo no navegador (servidor local).

    cs2coach view demos/partida.dem -p "seu nick"

Sobe um servidor HTTP só em 127.0.0.1 e abre o navegador. O mapa 3D vem do seu CS2
(ver mapgeo.py); se não der para extrair, cai para a "nuvem de pontos" das posições.
"""

from __future__ import annotations

import json
import mimetypes
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse


from .analysis import analyze, build_match_duels, enrich_shots
from .config import DEFAULT_CONFIG
from .playback import build_playback
from .replay import build_map_cloud

STATIC = Path(__file__).parent / "viewer_static"
VENDOR = Path(__file__).parent / "report" / "vendor"


def prepare(match, player_filter: str | None, map_file: Path | None,
            tex_file: Path | None = None, agents: dict[str, Path] | None = None,
            viewmodels: dict | None = None) -> dict[str, bytes | Path]:
    """Monta tudo o que o navegador vai pedir, já em bytes. `tex_file` (.cs2tex) tem prioridade sobre o .cs2map.
    `agents` = {"ct": glb, "t": glb} (models.py); sem eles o navegador desenha cápsulas.
    `viewmodels` = saída de `models.ensure_viewmodels` (arma na mão, CS-30). Arquivos grandes entram como `Path`
    e só são lidos quando o navegador pede (as animações/armas são carregadas sob demanda)."""
    duels = None
    if map_file and Path(map_file).exists() and match.ticks is not None:
        try:                                  # duelos (CS-19/CS-51): ~15 s; sem eles o visualizador abre igual
            duels = build_match_duels(match, Path(map_file), DEFAULT_CONFIG)
        except Exception as e:  # noqa: BLE001
            print(f"Duelos não calculados: {e}")
    report = analyze(match, DEFAULT_CONFIG, player_filter=player_filter, duels=duels)
    shots = enrich_shots(match, DEFAULT_CONFIG)
    meta, frames = build_playback(match, shots, report, duels=duels)
    from .detectors.duels import duel_stats            # resumo de todos (CS-54: o painel segue o jogador da câmera)
    meta["duel_summary"] = {"match": report.get("duels"),
                            "players": {p["key"]: duel_stats(duels, p["key"]) if duels is not None else None
                                        for p in meta["players"]}}
    meta["has_map_tex"] = bool(tex_file and tex_file.exists())
    meta["has_map_mesh"] = bool(map_file and map_file.exists()) and not meta["has_map_tex"]
    meta["summary"] = [{"player": p["player"], "name": p["name"], "stats": p["stats"],
                        "diagnostics": p["diagnostics"]} for p in report["players"]]
    agents = {team: p for team, p in (agents or {}).items() if p and Path(p).exists()}
    meta["agents"] = {team: f"/api/agent_{team}.glb" for team in agents} if {"ct", "t"} <= set(agents) else None
    meta["viewmodels"] = None
    files = {"/api/meta.json": json.dumps(meta, ensure_ascii=False).encode(), "/api/frames.bin": frames}
    if meta["agents"]:
        for team, p in agents.items():
            files[f"/api/agent_{team}.glb"] = Path(p).read_bytes()
    if viewmodels and {"ct", "t"} <= set(viewmodels):
        vm = {}
        for team, d in viewmodels.items():
            if not Path(d["arms"]).exists():
                vm = None
                break
            files[f"/api/vm/{team}/arms.glb"] = Path(d["arms"])
            ws = {}
            for name, w in d["weapons"].items():
                if not (Path(w["glb"]).exists() and Path(w["anims"]).exists()):
                    continue
                key = Path(w["glb"]).stem
                files[f"/api/vm/weapons/{key}.glb"] = Path(w["glb"])
                files[f"/api/vm/{team}/{key}.glb"] = Path(w["anims"])
                ws[name] = {"mesh": f"/api/vm/weapons/{key}.glb", "anims": f"/api/vm/{team}/{key}.glb",
                            "clips": w["clips"], "skeleton": w["skeleton"]}
            vm[team] = {"arms": f"/api/vm/{team}/arms.glb", "weapons": ws}
        meta["viewmodels"] = vm
        files["/api/meta.json"] = json.dumps(meta, ensure_ascii=False).encode()
    if meta["has_map_tex"]:
        files["/api/maptex.bin"] = tex_file.read_bytes()
    elif meta["has_map_mesh"]:
        files["/api/map.bin"] = map_file.read_bytes()
    else:
        cloud = build_map_cloud(match.ticks)
        files["/api/cloud.json"] = json.dumps(cloud).encode()
    return files


def safe_demo_path(demos_dir: Path, name: str) -> Path | None:
    """Só aceita um .dem que esteja direto dentro de `demos_dir` (nada de ../, caminho absoluto ou link para fora)."""
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    base = Path(demos_dir).resolve()
    p = (base / name).resolve()
    if p.parent != base or p.suffix.lower() != ".dem" or not p.is_file():
        return None
    return p


def list_demos(demos_dir: Path | None, current: str | None = None) -> list[dict]:
    if not demos_dir or not Path(demos_dir).is_dir():
        return []
    out = []
    for p in sorted(Path(demos_dir).glob("*.dem"), key=lambda q: q.stat().st_mtime, reverse=True):
        st = p.stat()
        out.append({"name": p.name, "mb": round(st.st_size / 1e6, 1),
                    "date": time.strftime("%d/%m/%Y %H:%M", time.localtime(st.st_mtime)), "current": p.name == current})
    return out


def make_server(files: dict[str, bytes], port: int = 8765,
                loader: Callable[[Path, Callable[[str], None]], dict] | None = None,
                demos_dir: Path | None = None, current: str | None = None):
    """Cria o servidor (sem rodar). `loader(demo, progresso)` prepara outra demo (CS-40) e devolve os arquivos novos;
    sem `loader`, a troca de demo fica desligada. Devolve (servidor, porta)."""
    state = {"files": files, "status": "ready", "step": "", "error": None, "demo": current}
    lock = threading.Lock()

    def open_demo(path: Path):
        def progress(msg: str):
            state["step"] = msg
        try:
            new = loader(path, progress)
            with lock:
                state.update(files=new, status="ready", step="", error=None, demo=path.name)
        except Exception as e:  # noqa: BLE001 — o erro vai para o navegador
            with lock:
                state.update(status="error", step="", error=str(e) or e.__class__.__name__)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # silencioso
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            path = urlparse(self.path).path
            # só a própria página pode pedir (outro site aberto no navegador não troca a demo)
            origin = self.headers.get("Origin")
            if origin and origin not in (f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}"):
                return self._json({"error": "origem não permitida"}, 403)
            if path != "/api/open":
                return self._json({"error": "rota desconhecida"}, 404)
            if loader is None:
                return self._json({"error": "trocar de demo não está disponível"}, 400)
            try:
                n = int(self.headers.get("Content-Length") or 0)
                name = json.loads(self.rfile.read(min(n, 4096)) or b"{}").get("name", "")
            except (ValueError, AttributeError):
                return self._json({"error": "pedido inválido"}, 400)
            demo = safe_demo_path(demos_dir, name) if demos_dir else None
            if demo is None:
                return self._json({"error": "demo não encontrada na pasta demos"}, 400)
            with lock:
                if state["status"] == "loading":
                    return self._json({"error": "já estou abrindo outra demo"}, 409)
                state.update(status="loading", step="Lendo a demo…", error=None)
            threading.Thread(target=open_demo, args=(demo,), daemon=True).start()
            return self._json({"ok": True})

        def do_GET(self):
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                return self._file(STATIC / "index.html")
            if path == "/api/demos":
                return self._json({"demos": list_demos(demos_dir, state["demo"]), "can_open": loader is not None})
            if path == "/api/status":
                return self._json({k: state[k] for k in ("status", "step", "error", "demo")})
            files = state["files"]
            if path in files:
                body = files[path]
                if isinstance(body, Path):          # lido sob demanda (modelos da arma na mão)
                    body = body.read_bytes()
                ctype = ("model/gltf-binary" if path.endswith(".glb") else
                         "application/octet-stream" if path.endswith(".bin") else "application/json")
                return self._send(body, ctype)
            if path.startswith("/static/"):
                return self._file(STATIC / path[len("/static/"):])
            if path.startswith("/vendor/"):
                return self._file(VENDOR / path[len("/vendor/"):])
            self.send_error(404)

        def _file(self, p: Path):
            p = p.resolve()
            if not (str(p).startswith(str(STATIC.resolve())) or str(p).startswith(str(VENDOR.resolve()))) or not p.is_file():
                return self.send_error(404)
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            if p.suffix == ".js":
                ctype = "text/javascript"
            self._send(p.read_bytes(), ctype)

        def _send(self, body: bytes, ctype: str):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    srv = None
    for p in range(port, port + 20):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            port = p
            break
        except OSError:
            continue
    if srv is None:
        raise OSError("Nenhuma porta livre entre %d e %d" % (port, port + 19))
    return srv, port


def serve(files: dict[str, bytes], port: int = 8765, open_browser: bool = True, query: str = "",
          loader=None, demos_dir: Path | None = None, current: str | None = None) -> None:
    srv, port = make_server(files, port, loader, demos_dir, current)
    url = f"http://127.0.0.1:{port}/{('?' + query) if query else ''}"
    print(f"Visualizador em {url}  (Ctrl+C para fechar)")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
