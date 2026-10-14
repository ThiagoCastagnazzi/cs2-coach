"""Ligações entre app.js e index.html do visualizador (sem navegador)."""

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "src" / "cs2coach" / "viewer_static"


def _ids():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    return set(re.findall(r'id="([^"]+)"', html))


def test_todo_id_usado_no_app_existe_no_html():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    usados = set(re.findall(r"\$\('([A-Za-z0-9_-]+)'\)", js))
    faltando = sorted(usados - _ids())
    assert not faltando, f"app.js usa ids que não existem no index.html: {faltando}"


def test_ids_unicos_no_html():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    ids = re.findall(r'id="([^"]+)"', html)
    repetidos = sorted({i for i in ids if ids.count(i) > 1})
    assert not repetidos, repetidos


def test_atalhos_de_jogador_cobrem_as_10_teclas():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    # 1 → slot 0 … 9 → slot 8, 0 → slot 9 (como o espectador do CS2)
    assert "setPov(slots[(+k + 9) % 10])" in js
    assert [(k + 9) % 10 for k in (1, 2, 5, 6, 9, 0)] == [0, 1, 4, 5, 8, 9]


def test_importmap_aponta_para_arquivos_do_vendor():
    import json
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    imap = json.loads(re.search(r'<script type="importmap">(.*?)</script>', html, re.S).group(1))
    vendor = STATIC.parent / "report" / "vendor"
    for name, url in imap["imports"].items():
        assert url.startswith("/vendor/"), name
        assert (vendor / url[len("/vendor/"):]).is_file(), f"{name} → {url} não existe em report/vendor"
    assert "three-mesh-bvh" in imap["imports"]


def test_todas_as_cameras_tem_botao():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    cams = re.search(r"const CAMS = \[([^\]]+)\]", js).group(1)
    for c in re.findall(r"'(\w+)'", cams):
        assert f'data-cam="{c}"' in html, c
