"""Relatório no terminal (rich)."""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

SEV_STYLE = {"critical": ("✖", "bold red"), "warning": ("!", "bold yellow"), "good": ("✔", "bold green")}


def _fmt(v, suffix="%"):
    return "—" if v is None else f"{v:.0f}{suffix}"


def print_report(report: dict[str, Any], console: Console | None = None) -> None:
    console = console or Console()
    labels = report["labels"]
    console.print(Panel.fit(
        f"[bold]CS2 Coach[/] · {report['file']} · {report['map']} · {report['rounds']} rounds",
        border_style="cyan"))

    for p in report["players"]:
        st = p["stats"]
        console.rule(f"[bold]{p['name']}[/] ({p['team']})")

        t = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
        for col in ["Tiros", "1º tiros", "Acerto 1º", "Acerto parado", "Acerto mov.", "C-strafe"]:
            t.add_column(col, justify="right")
        t.add_row(str(st["shots_total"]), str(st["first_shots"]), _fmt(st["first_shot_accuracy"]),
                  _fmt(st["hit_when_stopped"]), _fmt(st["hit_when_moving"]), _fmt(st["counter_strafe_rate"]))
        console.print(t)

        dist = Table(title="Como você estava ao dar o 1º tiro", title_justify="left", box=None)
        dist.add_column("Situação")
        dist.add_column("%", justify="right")
        dist.add_column("Lobby", justify="right", style="dim")
        for c in report["categories"]:
            dist.add_row(labels[c], _fmt(st["first_shot_dist"][c]), _fmt(report["lobby"]["first_shot_dist"][c]))
        console.print(dist)

        for d in p["diagnostics"]:
            icon, style = SEV_STYLE[d["severity"]]
            console.print(f"[{style}]{icon} {d['title']}[/]: {d['text']}")

        if p["worst_moments"]:
            wm = Table(title="Momentos para rever (cole no console do CS2)", title_justify="left", box=None)
            for col in ["Round", "Arma", "Erro", "Vel.", "Morreu?", "Comando"]:
                wm.add_column(col)
            for m in p["worst_moments"][:5]:
                wm.add_row(str(m["round"]), m["weapon"], m["label"], f"{m['speed']}/{m['accurate_speed']}",
                           "sim" if m["died_after"] else "", f"[cyan]{m['console']}[/]")
            console.print(wm)
        console.print()
