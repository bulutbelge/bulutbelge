"""Ajan komut satırı kılavuzu (kilavuz.md: kılavuzun TEK kaynağı, 22 Kasım 2026 kararı).

Kılavuz motorun içinde gelir; böylece kurulu uygulamada internet ya da repo olmadan
`bulutbelge kilavuz` ile okunur. Kopyalar (`docs/AJAN-KOMUT-SATIRI.md`, `site/ajan.md`, `site/ajan.html`)
`desktop/scripts/kilavuz-esitle.py` ile bu dosyadan üretilir (testler farkı yakalar).

Claude Code becerisi `skill/SKILL.md` de paketle gelir: `bulutbelge kilavuz --skill`.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

GUIDE_FILE = Path(__file__).with_name("kilavuz.md")
SKILL_FILE = Path(__file__).with_name("skill") / "SKILL.md"
PROMPT_START = "<!-- yonerge-basla -->"
PROMPT_END = "<!-- yonerge-bitis -->"


def guide_text() -> str:
    return GUIDE_FILE.read_text(encoding="utf-8")


def command_parts() -> list[str]:
    """Bu kurulumda ajan komutunun gerçek çağrılışı: program ve argümanları.

    PATH'te `bulutbelge` varsa kısa ad; paketli uygulamada motor exe'sinin tam yolu; geliştirmede
    `python -m bulutbelge_engine.cli`.
    """
    if shutil.which("bulutbelge"):
        return ["bulutbelge"]
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-m", "bulutbelge_engine.cli"]


def command_here() -> str:
    """`command_parts` tek satır olarak; boşluklu yollar tırnaklanır."""
    return " ".join(f'"{part}"' if " " in part else part for part in command_parts())


def mcp_config() -> dict[str, str]:
    """Bu kuruluma uygun MCP ayarı: ajan araçlarının ortak `mcpServers` JSON'u ve Claude Code komutu."""
    program, *args = command_parts()
    server = {"command": program, "args": [*args, "mcp"]}
    return {
        "json": json.dumps({"mcpServers": {"bulutbelge": server}}, ensure_ascii=False, indent=2),
        "claude_code": f"claude mcp add bulutbelge -- {command_here()} mcp",
    }


_WINDOWS_PATH = re.compile(r"([A-Za-z]):[\\/](.*)", re.S)
# Claude Code izin kuralında desen ya da kaçış sayılan karakterler ve denetim karakterleri.
_RULE_SPECIAL = re.compile(r"[*?\[\]!\\\x00-\x1f\x7f-\x9f]")


def _read_deny_rule(folder: str) -> str | None:
    """Klasör için Claude Code okuma yasağı; güvenle yazılamayan yol (UNC, desen karakteri) için None."""
    windows = _WINDOWS_PATH.fullmatch(folder)
    if windows:
        path = f"/{windows[1].lower()}/" + windows[2].replace("\\", "/")
    elif folder.startswith("/") and not folder.startswith("//"):
        path = folder
    else:
        return None
    if _RULE_SPECIAL.search(path):
        return None  # yanlış satır koruma var sanılmasına yol açar
    return f"Read(/{path.rstrip('/')}/**)"


def read_deny(folders: Iterable[str]) -> dict[str, Any]:
    """İzinli klasörlerde Claude Code'un alışılmış okuma yollarını kapatan hazır metin (kullanıcı kopyalar).

    BulutBelge hiçbir ajan ayar dosyasına yazmaz. Satır üretilemeyen klasörler `skipped` içinde döner.
    Karar: docs/kararlar/2026-12-22-ajan-dogrudan-okuma-yasagi.md.
    """
    rules, skipped = [], []
    for folder in folders:
        rule = _read_deny_rule(folder)
        if rule is None:
            skipped.append(folder)
        else:
            rules.append(rule)
    text = json.dumps({"permissions": {"deny": rules}}, ensure_ascii=False, indent=2) if rules else ""
    return {"json": text, "count": len(rules), "skipped": skipped}


def _with_command(text: str, command: str | None) -> str:
    """Metindeki `bulutbelge <komut>` çağrıları, bu kurulumda çalışan gerçek komutla değiştirilir."""
    if not command or command == "bulutbelge":
        return text
    return re.sub(r"\bbulutbelge (?=(?:folders|scan|read|mask|kilavuz|mcp)\b)", lambda _m: command + " ", text)


def skill_text(command: str | None = None) -> str:
    """Claude Code beceri dosyası (SKILL.md); komut adı bu kuruluma göre yazılır."""
    return _with_command(SKILL_FILE.read_text(encoding="utf-8"), command)


def guide_prompt(command: str | None = None) -> str:
    """Kılavuzdaki "ajana verilecek hazır yönerge" bloğu (işaretçiler arası, kod çiti dahil değil)."""
    text = guide_text()
    start, end = text.find(PROMPT_START), text.find(PROMPT_END)
    if start < 0 or end < start:
        return ""
    block = text[start + len(PROMPT_START):end].strip()
    lines = block.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].startswith("```"):
        lines = lines[:-1]
    return _with_command("\n".join(lines).strip() + "\n", command)
