"""Tabela de armas: velocidade máxima (unidades/s) e categoria.

Valores aproximados do CS2. Se a Valve mudar alguma arma num patch,
atualize aqui. `scoped` é a velocidade máxima com a luneta aberta.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class WeaponInfo:
    name: str          # nome amigável
    category: str      # rifle | sniper | pistol | smg | heavy
    max_speed: float
    scoped_speed: float | None = None


WEAPONS: dict[str, WeaponInfo] = {
    # Rifles
    "weapon_ak47": WeaponInfo("AK-47", "rifle", 215),
    "weapon_m4a1": WeaponInfo("M4A4", "rifle", 225),
    "weapon_m4a1_silencer": WeaponInfo("M4A1-S", "rifle", 225),
    "weapon_famas": WeaponInfo("FAMAS", "rifle", 220),
    "weapon_galilar": WeaponInfo("Galil AR", "rifle", 215),
    "weapon_aug": WeaponInfo("AUG", "rifle", 220, 150),
    "weapon_sg556": WeaponInfo("SG 553", "rifle", 210, 150),
    # Snipers
    "weapon_awp": WeaponInfo("AWP", "sniper", 200, 100),
    "weapon_ssg08": WeaponInfo("SSG 08", "sniper", 230),
    "weapon_g3sg1": WeaponInfo("G3SG1", "sniper", 215, 120),
    "weapon_scar20": WeaponInfo("SCAR-20", "sniper", 215, 120),
    # Pistolas
    "weapon_glock": WeaponInfo("Glock-18", "pistol", 240),
    "weapon_hkp2000": WeaponInfo("P2000", "pistol", 240),
    "weapon_usp_silencer": WeaponInfo("USP-S", "pistol", 240),
    "weapon_p250": WeaponInfo("P250", "pistol", 240),
    "weapon_fiveseven": WeaponInfo("Five-SeveN", "pistol", 240),
    "weapon_tec9": WeaponInfo("Tec-9", "pistol", 240),
    "weapon_cz75a": WeaponInfo("CZ75-Auto", "pistol", 240),
    "weapon_elite": WeaponInfo("Dual Berettas", "pistol", 240),
    "weapon_deagle": WeaponInfo("Desert Eagle", "pistol", 230),
    "weapon_revolver": WeaponInfo("R8 Revolver", "pistol", 220),
    # SMGs
    "weapon_mac10": WeaponInfo("MAC-10", "smg", 240),
    "weapon_mp9": WeaponInfo("MP9", "smg", 240),
    "weapon_mp7": WeaponInfo("MP7", "smg", 220),
    "weapon_mp5sd": WeaponInfo("MP5-SD", "smg", 235),
    "weapon_ump45": WeaponInfo("UMP-45", "smg", 230),
    "weapon_p90": WeaponInfo("P90", "smg", 230),
    "weapon_bizon": WeaponInfo("PP-Bizon", "smg", 240),
    # Pesadas
    "weapon_nova": WeaponInfo("Nova", "heavy", 220),
    "weapon_xm1014": WeaponInfo("XM1014", "heavy", 215),
    "weapon_sawedoff": WeaponInfo("Sawed-Off", "heavy", 210),
    "weapon_mag7": WeaponInfo("MAG-7", "heavy", 225),
    "weapon_m249": WeaponInfo("M249", "heavy", 195),
    "weapon_negev": WeaponInfo("Negev", "heavy", 150),
}


def is_gun(weapon: str) -> bool:
    return weapon in WEAPONS


def max_speed(weapon: str, scoped: bool = False) -> float:
    info = WEAPONS[weapon]
    if scoped and info.scoped_speed is not None:
        return info.scoped_speed
    return info.max_speed


def display_name(weapon: str) -> str:
    info = WEAPONS.get(weapon)
    return info.name if info else weapon.replace("weapon_", "")


_KNIFE_WORDS = ("knife", "bayonet", "karambit", "dagger", "talon")
_ONE_HAND = ("grenade", "flashbang", "molotov", "decoy", "c4", "zeus", "incendiary")


def anim_kind(name: str) -> str:
    """Conjunto de animação do agente para a arma na mão (nome como vem no tick, ex.: "AK-47", "knife_t").

    rifle (rifles, SMGs, pesadas, snipers) | pistol (pistolas, granadas, C4, Zeus) | knife.
    """
    low = name.lower()
    if any(w in low for w in _KNIFE_WORDS):
        return "knife"
    if any(w in low for w in _ONE_HAND):
        return "pistol"
    for info in WEAPONS.values():
        if info.name.lower() == low:
            return "pistol" if info.category == "pistol" else "rifle"
    return "rifle"
