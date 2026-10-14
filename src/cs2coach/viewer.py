"""Visualizador de demo no navegador (servidor local).

    cs2coach view demos/partida.dem -p "seu nick"

Sobe um servidor HTTP só em 127.0.0.1 e abre o navegador. O mapa 3D vem do seu CS2
(ver mapgeo.py); se não der para extrair, cai para a "nuvem de pontos" das posições.
"""

from __future__ import annotations

import json
import mimetypes
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


from .analysis import analyze, enrich_shots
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
    report = analyze(match, DEFAULT_CONFIG, player_filter=player_filter)
    shots = enrich_shots(match, DEFAULT_CONFIG)
    meta, frames = build_playback(match, shots, report)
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


def serve(files: dict[str, bytes], port: int = 8765, open_browser: bool = True, query: str = "") -> None:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # silencioso
            pass

        def do_GET(self):
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                return self._file(STATIC / "index.html")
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
