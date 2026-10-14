"""Linha de comando.

    cs2coach players  demos/partida.dem
    cs2coach analyze  demos/partida.dem --player "seu nick"
    cs2coach analyze                       (usa a demo mais recente da pasta demos/)
    cs2coach coach    demos/partida.dem -p "seu nick"   (+ feedback da Claude API; precisa de ANTHROPIC_API_KEY)
"""

from __future__ import annotations

import argparse
import re
import sys
import webbrowser
from pathlib import Path

from rich.console import Console
from rich.table import Table

from .analysis import TEAMS, analyze
from .config import DEFAULT_CONFIG
from .parsing import list_players, load_demo
from .report.html import write_html, write_json
from .report.terminal import print_report

console = Console()
DEMOS_DIR = Path("demos")
REPORTS_DIR = Path("reports")


def _resolve_demos(paths: list[str]) -> list[Path]:
    if paths:
        out = []
        for p in map(Path, paths):
            out.extend(sorted(p.glob("*.dem")) if p.is_dir() else [p])
        return out
    found = sorted(DEMOS_DIR.glob("*.dem"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not found:
        console.print("[red]Nenhuma demo informada e a pasta demos/ está vazia.[/] "
                      "Coloque um arquivo .dem em demos/ ou passe o caminho.")
        sys.exit(1)
    return found[:1]


def cmd_players(args: argparse.Namespace) -> None:
    for demo in _resolve_demos(args.demos):
        with console.status(f"Lendo {demo.name}..."):
            map_name, players = list_players(demo)
        t = Table(title=f"{demo.name} · {map_name}")
        t.add_column("Nick")
        t.add_column("Time")
        t.add_column("SteamID")
        t.add_column("Tiros", justify="right")
        for p in players.itertuples(index=False):
            t.add_row(p.name, TEAMS.get(int(p.team), "?"), p.player, str(p.shots))
        console.print(t)


def cmd_analyze(args: argparse.Namespace) -> None:
    out_dir = Path(args.out)
    for demo in _resolve_demos(args.demos):
        with console.status(f"Lendo {demo.name}..."):
            match = load_demo(demo, include_warmup=args.include_warmup)
        map_file = None if args.no_duels else _get_duel_map(match.map_name, args)
        with console.status("Analisando..." + (" (duelos: ~15 s)" if map_file else "")):
            try:
                report = analyze(match, DEFAULT_CONFIG, player_filter=_default_player(args),
                                 with_scene=not (args.no_html or args.no_3d), map_file=map_file)
            except ValueError as e:
                console.print(f"[red]{e}[/]")
                sys.exit(1)

        if not args.quiet:
            print_report(report, console)
        failed = False
        if getattr(args, "coach", False):
            report["coach"] = _run_coach(report, _default_player(args))
            failed = report["coach"] is None
            if report["coach"] and not args.quiet:
                _print_coach(report["coach"])

        who = _default_player(args)
        safe = re.sub(r"[^\w.-]+", "_", who)[:40] if who else ""
        stem = demo.stem + (f"_{safe}" if safe else "")
        if not args.no_html:
            html = write_html(report, out_dir / f"{stem}.html")
            console.print(f"[green]Relatório HTML:[/] {html.resolve()}")
            if args.open:
                webbrowser.open(html.resolve().as_uri())
        if args.json:
            js = write_json(report, out_dir / f"{stem}.json")
            console.print(f"[green]JSON:[/] {js.resolve()}")
        if failed:
            sys.exit(1)


def _run_coach(report: dict, player: str | None) -> dict | None:
    """Feedback da Claude API (CS-10); None (com a mensagem impressa) se não der."""
    from .coach import CoachError, coach, explain_api_error
    try:
        with console.status("Pedindo o feedback ao coach (Claude API)..."):
            return coach(report, player)
    except CoachError as e:
        console.print(f"[red]{e}[/]")
    except Exception as e:  # noqa: BLE001 — erros do SDK viram uma mensagem em português
        console.print(f"[red]{explain_api_error(e)}[/]")
    return None


def _print_coach(c: dict) -> None:
    console.rule(f"[bold]Coach · {c['nick']}[/]")
    console.print(c["resumo"])
    for i, pr in enumerate(c["prioridades"], 1):
        console.print(f"\n[bold]{i}. {pr['titulo']}[/]")
        console.print(f"[dim]Por que importa:[/] {pr['por_que']}")
        console.print(f"[dim]Nesta partida:[/] {pr['evidencia']}")
        for ex in pr["exercicios"]:
            console.print(f"  • {ex}")
        for rv in pr["rever"]:
            console.print(f"  [cyan]{rv['comando']}[/] — {rv['o_que_olhar']}")
    if c["plano_de_treino"]:
        console.print("\n[bold]Plano de treino[/]")
        for item in c["plano_de_treino"]:
            console.print(f"  • {item}")
    console.print(f"[dim]Gerado por {c['model']}. Confira os números no relatório.[/]")


MAPS_DIR = Path("maps")
PLAYER_FILE = Path("jogador.txt")


def _default_player(args) -> str | None:
    """--player, ou a 1ª linha de jogador.txt (nick ou SteamID64), ou None = todos."""
    if getattr(args, "player", None):
        return args.player
    if PLAYER_FILE.exists():
        line = PLAYER_FILE.read_text(encoding="utf-8").strip().splitlines()
        return line[0].strip() if line and line[0].strip() else None
    return None
TOOLS_DIR = Path("tools")


def _get_map(map_name: str, args) -> Path | None:
    from .mapgeo import ensure_map
    try:
        return ensure_map(map_name, MAPS_DIR, TOOLS_DIR, cs2=getattr(args, "cs2", None),
                          force=getattr(args, "force", False), log=lambda m: console.print(f"[dim]{m}[/]"))
    except Exception as e:  # noqa: BLE001 — o visualizador funciona sem a malha
        console.print(f"[yellow]Não consegui extrair o mapa 3D ({e}). Vou usar a nuvem de pontos.[/]")
        return None


def _get_duel_map(map_name: str, args) -> Path | None:
    """Malha do mapa para a linha de visão dos duelos (a mesma do visualizador; extraída do CS2 na 1ª vez)."""
    from .mapgeo import ensure_map
    try:
        return ensure_map(map_name, MAPS_DIR, TOOLS_DIR, cs2=getattr(args, "cs2", None),
                          log=lambda m: console.print(f"[dim]{m}[/]"))
    except Exception as e:  # noqa: BLE001 — o relatório sai sem os duelos
        console.print(f"[yellow]Sem o mapa 3D ({e}): o relatório sai sem os duelos.[/]")
        return None


def _get_textured_map(map_name: str, args) -> Path | None:
    from .maptex import ensure_textured_map
    try:
        return ensure_textured_map(map_name, MAPS_DIR, TOOLS_DIR, cs2=getattr(args, "cs2", None),
                                   force=getattr(args, "force", False), log=lambda m: console.print(f"[dim]{m}[/]"))
    except Exception as e:  # noqa: BLE001 — o mapa sem textura continua valendo
        console.print(f"[yellow]Não consegui gerar o mapa com texturas ({e}).[/]")
        return None


def _get_agents(args) -> dict | None:
    from .models import ensure_agents
    try:
        return ensure_agents(MAPS_DIR / "models", TOOLS_DIR, cs2=getattr(args, "cs2", None),
                             log=lambda m: console.print(f"[dim]{m}[/]"))
    except Exception as e:  # noqa: BLE001 — sem agentes o visualizador usa cápsulas
        console.print(f"[yellow]Não consegui extrair os agentes ({e}). Vou usar cápsulas.[/]")
        return None


def _get_viewmodels(match, args) -> dict | None:
    from .models import ensure_viewmodels
    weapons = [str(w) for w in getattr(match.ticks["weapon"], "cat", None).categories]         if hasattr(match.ticks["weapon"], "cat") else sorted(match.ticks["weapon"].dropna().astype(str).unique())
    try:
        return ensure_viewmodels(weapons, MAPS_DIR / "models", TOOLS_DIR, cs2=getattr(args, "cs2", None),
                                 log=lambda m: console.print(f"[dim]{m}[/]"))
    except Exception as e:  # noqa: BLE001 — sem a arma na mão o resto funciona
        console.print(f"[yellow]Não consegui extrair a arma na mão ({e}).[/]")
        return None


def cmd_map(args: argparse.Namespace) -> None:
    for name in args.maps:
        path = _get_map(name, args)
        if path:
            console.print(f"[green]Pronto:[/] {path.resolve()}")
        if args.textures:
            tex = _get_textured_map(name, args)
            if tex:
                console.print(f"[green]Pronto (texturas):[/] {tex.resolve()}")


def _prepare_view(demo: Path, args, progress=lambda m: None) -> dict:
    """Lê a demo e monta os arquivos do visualizador (mapa, agentes, arma na mão). Usado na abertura e quando o
    navegador pede outra demo (CS-40)."""
    from .viewer import prepare
    progress("Lendo a demo…")
    match = load_demo(demo)
    progress("Preparando o mapa…")
    map_file = None if args.no_map else _get_map(match.map_name, args)
    tex_file = None if args.no_map or args.no_textures else MAPS_DIR / f"{match.map_name}.cs2tex"
    if tex_file and not tex_file.exists():
        tex_file = None   # não gera sozinho (é pesado): `cs2coach map --textures <mapa>`
    progress("Preparando os jogadores…")
    agents = None if args.no_agents else _get_agents(args)
    viewmodels = None if (args.no_agents or args.no_viewmodel or not agents) else _get_viewmodels(match, args)
    progress("Montando a partida…")
    return prepare(match, _default_player(args), map_file, tex_file, agents, viewmodels)


def cmd_view(args: argparse.Namespace) -> None:
    from .viewer import serve
    demo = _resolve_demos(args.demos)[0]
    with console.status(f"Preparando {demo.name}..."):
        try:
            files = _prepare_view(demo, args)
        except ValueError as e:
            console.print(f"[red]{e}[/]")
            sys.exit(1)

    def loader(path: Path, progress) -> dict:
        console.print(f"[dim]Abrindo {path.name} pelo navegador…[/]")
        return _prepare_view(path, args, progress)

    serve(files, port=args.port, open_browser=not args.no_open, query=("errors=1" if args.errors else ""),
          loader=loader, demos_dir=DEMOS_DIR, current=demo.name if demo.parent.resolve() == DEMOS_DIR.resolve() else None)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="cs2coach", description="Análise mecânica de demos de CS2")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("players", help="lista os jogadores da demo")
    p.add_argument("demos", nargs="*", help=".dem ou pasta (padrão: demo mais recente em demos/)")
    p.set_defaults(func=cmd_players)

    for name, help_text in (("analyze", "analisa a demo e gera o relatório"),
                            ("coach", "analisa a demo e pede o feedback do coach à Claude API (precisa de ANTHROPIC_API_KEY)")):
        a = sub.add_parser(name, help=help_text)
        a.add_argument("demos", nargs="*", help=".dem ou pasta (padrão: demo mais recente em demos/)")
        a.add_argument("-p", "--player", help="nick (ou parte dele) ou SteamID64 do jogador")
        a.add_argument("-o", "--out", default=str(REPORTS_DIR), help="pasta de saída (padrão: reports/)")
        a.add_argument("--json", action="store_true", help="também salva o resultado em JSON")
        a.add_argument("--no-html", action="store_true", help="não gera o HTML")
        a.add_argument("--no-3d", action="store_true", help="HTML sem o mapa 3D / replay (arquivo menor)")
        a.add_argument("--open", action="store_true", help="abre o HTML no navegador")
        a.add_argument("--include-warmup", action="store_true", help="inclui o aquecimento")
        a.add_argument("-q", "--quiet", action="store_true", help="não imprime o relatório no terminal")
        a.add_argument("--no-duels", action="store_true", help="não calcula os duelos (precisa do mapa extraído do CS2)")
        a.add_argument("--cs2", help="pasta game/csgo do CS2, se não for achada sozinha")
        a.set_defaults(func=cmd_analyze, coach=name == "coach")

    v = sub.add_parser("view", help="abre o visualizador 3D da demo no navegador (com seus erros)")
    v.add_argument("demos", nargs="*", help=".dem (padrão: demo mais recente em demos/)")
    v.add_argument("-p", "--player", help="nick (ou parte) ou SteamID64 do jogador analisado")
    v.add_argument("--port", type=int, default=8765)
    v.add_argument("--no-open", action="store_true", help="não abre o navegador sozinho")
    v.add_argument("--errors", action="store_true", help="já abre no modo 'Meus erros'")
    v.add_argument("--cs2", help="pasta game/csgo do CS2, se não for achada sozinha")
    v.add_argument("--no-map", action="store_true", help="não extrai o mapa 3D (usa a nuvem de pontos)")
    v.add_argument("--no-textures", action="store_true", help="usa o mapa sem texturas mesmo se existir o .cs2tex")
    v.add_argument("--no-agents", action="store_true", help="jogadores como cápsulas (sem os modelos do CS2)")
    v.add_argument("--no-viewmodel", action="store_true", help="sem a arma na mão na visão do jogador")
    v.set_defaults(func=cmd_view)

    mp = sub.add_parser("map", help="extrai o mapa 3D do seu CS2 (ex.: cs2coach map de_dust2 de_mirage)")
    mp.add_argument("maps", nargs="+")
    mp.add_argument("--cs2", help="pasta game/csgo do CS2")
    mp.add_argument("--force", action="store_true", help="extrai de novo mesmo se já existir")
    mp.add_argument("--textures", action="store_true",
                    help="também gera o mapa com texturas (maps/<mapa>.cs2tex, ~20 MB); o visualizador usa se existir")
    mp.set_defaults(func=cmd_map)
    return ap


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
