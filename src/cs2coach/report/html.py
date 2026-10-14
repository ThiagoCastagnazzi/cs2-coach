"""Relatório HTML (um arquivo, sem dependências externas)."""

from __future__ import annotations

import base64
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

TEMPLATES = Path(__file__).parent / "templates"
VENDOR = Path(__file__).parent / "vendor"


@lru_cache(maxsize=None)
def _vendor_url(name: str) -> str:
    """three.js embutido como data: URL. Módulos ES não carregam de arquivos locais
    via file:// no Chrome, e assim o relatório também funciona offline."""
    data = (VENDOR / name).read_bytes()
    return "data:text/javascript;base64," + base64.b64encode(data).decode("ascii")


def _fmt(v, suffix="%"):
    return "—" if v is None else f"{v:.0f}{suffix}"


def _delta(me, lobby, higher_is_better: bool = True) -> dict | None:
    """Diferença em pontos percentuais vs lobby, com o tom (bom/ruim) já decidido."""
    if me is None or lobby is None:
        return None
    d = round(me - lobby)
    if d == 0:
        return {"text": "igual ao lobby", "tone": "neutral", "sign": "="}
    good = (d > 0) == higher_is_better
    return {"text": f"{'+' if d > 0 else '−'}{abs(d)} p.p. vs lobby", "tone": "good" if good else "bad",
            "sign": "↑" if d > 0 else "↓"}


def _script_json(obj: Any) -> str:
    """JSON seguro para colocar dentro de <script type="application/json">."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def render_html(report: dict[str, Any]) -> str:
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html"]))
    meta = {
        "players": [p["player"] for p in report["players"]],
        "worst": [[m["tick"] for m in p["worst_moments"]] for p in report["players"]],
        "labels": report["labels"],
        "rounds": report["rounds"],
    }
    scene = report.get("scene")
    return env.get_template("report.html").render(
        r=report, fmt=_fmt, delta=_delta,
        scene_json=_script_json(scene) if scene else "",
        meta_json=_script_json(meta),
        three_url=_vendor_url("three.module.min.js") if scene else "",
        orbit_url=_vendor_url("OrbitControls.js") if scene else "",
    )


def write_html(report: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_html(report), encoding="utf-8")
    return path


def write_json(report: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    # O JSON fica só com as métricas; os dados binários do 3D vão apenas no HTML.
    slim = {k: v for k, v in report.items() if k != "scene"}
    path.write_text(json.dumps(slim, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
