"""Ajan kılavuzu: paketteki kopya, `kilavuz` komutu, `agent.guide`, paketli exe'den CLI çağrısı."""

import importlib.util
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from bulutbelge_engine import cli, kilavuz, settings
from bulutbelge_engine.protocol import handle_line

ROOT = Path(__file__).resolve().parents[3]


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.run(["--veri-klasoru", os.environ["BULUTBELGE_DATA_DIR"], *argv], out, err)
    return code, out.getvalue(), err.getvalue()


def test_guide_copies_are_in_sync_with_source():
    spec = importlib.util.spec_from_file_location("kilavuz_esitle", ROOT / "desktop" / "scripts" / "kilavuz-esitle.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for path, content in mod.outputs().items():
        if not path.parent.exists():  # açık depoda site/ yok
            continue
        assert path.read_text(encoding="utf-8") == content, (
            f"{path.relative_to(ROOT)} eski; `python desktop/scripts/kilavuz-esitle.py` çalıştırın"
        )


def test_guide_prompt_has_the_rules_agents_must_follow():
    prompt = kilavuz.guide_prompt()
    for needle in ("bulutbelge read", "bulutbelge mask", "bulutbelge folders", "3 (izin yok)", "Kaçak tespiti", "OCR"):
        assert needle in prompt, needle
    assert "```" not in prompt and "yonerge-basla" not in prompt


def test_kilavuz_command_prints_guide_without_touching_settings_or_log():
    code, out, _ = run_cli("kilavuz")
    assert code == 0 and out == kilavuz.guide_text()
    code, prompt, _ = run_cli("kilavuz", "--yonerge")
    assert code == 0 and prompt == kilavuz.guide_prompt(kilavuz.command_here())
    assert not (settings.data_dir() / "islem-gunlugu.jsonl").exists()


def test_agent_guide_protocol_method():
    resp = handle_line(json.dumps({"id": 1, "method": "agent.guide", "params": {}}))
    assert resp["result"]["prompt"] == kilavuz.guide_prompt(kilavuz.command_here())
    assert resp["result"]["command"] == kilavuz.command_here()


def test_engine_with_arguments_runs_as_cli(tmp_path):
    """Paketli exe `bulutbelge-engine kilavuz ...` ile CLI olarak çalışır; argümansız protokol sunar."""
    env = dict(os.environ, BULUTBELGE_DATA_DIR=str(tmp_path))
    r = subprocess.run(
        [sys.executable, "-m", "bulutbelge_engine", "kilavuz", "--yonerge"], capture_output=True, text=True, env=env, timeout=60
    )
    # Yönergedeki komut, bu kurulumdaki gerçek komutla yazılır (geliştirmede python -m bulutbelge_engine.cli).
    assert r.returncode == 0 and ("bulutbelge read" in r.stdout or "bulutbelge_engine.cli read" in r.stdout)
    r = subprocess.run(
        [sys.executable, "-m", "bulutbelge_engine", "cli", "folders", "--json"], capture_output=True, text=True, env=env, timeout=60
    )
    data = json.loads(r.stdout)
    assert r.returncode == 0 and data["folders"] == [] and data["allow_write"] is False
    assert list(data) == [a for a, _, _ in cli.JSON_OUTPUTS["folders"]]
    assert data["hazir"] is False and data["neden"] == "no_folders"


def test_prompt_uses_the_real_command_of_this_installation():
    p = kilavuz.guide_prompt(r'"C:\Users\Ayse Hanim\AppData\Local\BulutBelge\bulutbelge-engine.exe"')
    assert 'bulutbelge-engine.exe" folders' in p and 'bulutbelge-engine.exe" read "<dosya>"' in p
    assert "\nbulutbelge " not in p and "bulutbelge read" not in p
    # Komut adı olmayan geçişler (ör. dosya adı, "BulutBelge" markası) değişmez.
    assert "BulutBelge komutu" in p or "BulutBelge" in p


def test_command_here_in_development_points_to_this_python(monkeypatch):
    monkeypatch.setattr(kilavuz.shutil, "which", lambda _n: None)
    assert kilavuz.command_here().endswith("-m bulutbelge_engine.cli")
    monkeypatch.setattr(kilavuz.shutil, "which", lambda _n: "/usr/local/bin/bulutbelge")
    assert kilavuz.command_here() == "bulutbelge"


def test_agent_guide_has_ready_mcp_config(monkeypatch):
    """Panelin "MCP ayarını kopyala" düğmesi: ayrıştırılabilen JSON, bu kurulumun gerçek komutuyla."""
    windows = r"C:\Program Files\BulutBelge\engine\bulutbelge-engine.exe"
    cases = [
        ("/usr/local/bin/bulutbelge", False, sys.executable, ["bulutbelge"], "bulutbelge mcp"),
        (None, True, windows, [windows], f'"{windows}" mcp'),
        (None, False, "/opt/py/python", ["/opt/py/python", "-m", "bulutbelge_engine.cli"], "/opt/py/python -m bulutbelge_engine.cli mcp"),
    ]
    for on_path, frozen, exe, parts, line in cases:
        monkeypatch.setattr(kilavuz.shutil, "which", lambda _n, found=on_path: found)
        monkeypatch.setattr(kilavuz.sys, "frozen", frozen, raising=False)
        monkeypatch.setattr(kilavuz.sys, "executable", exe)
        guide = handle_line(json.dumps({"id": 1, "method": "agent.guide", "params": {}}))["result"]
        server = json.loads(guide["mcp"]["json"])["mcpServers"]["bulutbelge"]
        assert kilavuz.command_parts() == parts
        assert [server["command"], *server["args"]] == [*parts, "mcp"] and set(server) == {"command", "args"}
        assert guide["mcp"]["claude_code"] == f"claude mcp add bulutbelge -- {line}"
        assert "BULUTBELGE_GELISTIRME" not in json.dumps(guide["mcp"])


def test_read_deny_rules_for_claude_code():
    """Panelin "Okuma yasağını kopyala" düğmesi: yanlış satır üretmektense klasör atlanır."""
    uygun = {
        "/Users/ornek/Belgeler": "Read(//Users/ornek/Belgeler/**)",
        "/home/ornek/Sözleşme Dosyaları (2026)": "Read(//home/ornek/Sözleşme Dosyaları (2026)/**)",
        r"C:\Users\Örnek Kişi\Belgeler (1)": "Read(//c/Users/Örnek Kişi/Belgeler (1)/**)",
        "D:/Arsiv/": "Read(//d/Arsiv/**)",
    }
    atlanan = [
        r"\\sunucu\paylasim", "//sunucu/paylasim", r"\\?\C:\Belgeler", "goreli/yol", "C:goreli",
        "/veri/a*b", "/veri/a?b", "/veri/[a]", "/veri/a]b", "/veri/!a", "/veri/a\\b", "/veri/a\nb", "/veri/a\x7fb",
        r"C:\Belgeler\[eski]", r"C:\Belgeler\!onemli",
    ]
    sonuc = kilavuz.read_deny([*uygun, *atlanan])
    assert json.loads(sonuc["json"]) == {"permissions": {"deny": list(uygun.values())}}
    assert (sonuc["count"], sonuc["skipped"]) == (len(uygun), atlanan)
    assert "Sözleşme" in sonuc["json"]  # Türkçe harf kaçışlanmaz: kullanıcı okuyabilsin
    # Klasör ya da üretilecek satır yoksa boş "deny" listesi verilmez.
    assert kilavuz.read_deny([]) == {"json": "", "count": 0, "skipped": []}
    assert kilavuz.read_deny(["/veri/a*b"]) == {"json": "", "count": 0, "skipped": ["/veri/a*b"]}


def test_agent_guide_read_deny_uses_saved_folders(tmp_path):
    def yasak() -> dict:
        return handle_line(json.dumps({"id": 1, "method": "agent.guide", "params": {}}))["result"]["read_deny"]

    assert yasak()["count"] == 0
    belgeler = tmp_path / "İzinli Belgeler"
    belgeler.mkdir()
    kayit = handle_line(json.dumps({"id": 1, "method": "agent.save", "params": {"folders": [str(belgeler)]}}))
    assert yasak() == kilavuz.read_deny(kayit["result"]["folders"]) and yasak()["count"] == 1


def _guide_table(heading: str) -> list[list[str]]:
    """Kılavuzda başlığın altındaki ilk tablonun gövde satırları."""
    lines = kilavuz.guide_text().split("\n")
    i = lines.index(heading)
    while not lines[i].startswith("|"):
        i += 1
    rows = []
    while i < len(lines) and lines[i].startswith("|"):
        rows.append([c.strip() for c in re.split(r"(?<!\\)\|", lines[i].strip().strip("|"))])
        i += 1
    return rows[2:]


def test_exit_code_dict_matches_guide_table():
    rows = _guide_table("### Çıkış kodları")
    assert {int(k): (a, b) for k, a, b in rows} == cli.EXIT_CODES


def test_json_summary_fields_match_guide_schema():
    rows = _guide_table("## JSON çıktı şeması")  # ilk tablo: read alanları
    assert [r[0].strip("`") for r in rows] == [a for a, _, _ in cli.JSON_OUTPUTS["read"]]
    lines = kilavuz.guide_text().split("\n")
    start = lines.index("`summary` nesnesi (read ve mask için aynı):")
    summary = _guide_table(lines[start])
    assert [(a.strip("`"), t.replace("\\|", "|"), d.replace("\\|", "|")) for a, t, d in summary] == cli.SUMMARY_FIELDS


def test_json_folders_fields_match_guide_table():
    rows = _guide_table("`folders --json`:")
    assert [(a.strip("`"), t.replace("\\|", "|"), d) for a, t, d in rows] == cli.JSON_OUTPUTS["folders"]


def help_of(capsys, *argv):
    code = run_cli(*argv, "--help")[0]
    return code, capsys.readouterr().out


def test_help_has_examples_exit_codes_and_json_fields(capsys):
    for argv in ([], ["read"], ["mask"], ["folders"], ["kilavuz"]):
        code, out = help_of(capsys, *argv)
        assert code == 0
        assert "Örnekler:" in out and "bulutbelge" in out and "Çıkış kodları:" in out
        for k in cli.EXIT_CODES:
            assert f"\n  {k}  " in out
        assert "ornek_" in out or argv in ([], ["folders"], ["kilavuz"])
    for argv, fields in (("read", ["text", "summary"]), ("mask", ["summary", "kural_takimi"]), ("folders", ["allow_write"])):
        _, out = help_of(capsys, argv)
        assert all(f in out for f in fields) and "--json çıktısı" in out
    _, out = help_of(capsys, "read")
    assert all(f in out for f, _, _ in cli.SUMMARY_FIELDS)


def test_help_does_not_change_exit_codes(capsys):
    assert run_cli("--help")[0] == 0
    assert run_cli("read")[0] == 2  # dosya yok: kullanım hatası
    assert run_cli("yok")[0] == 2


def test_prompt_tells_agent_to_scan_first_and_suggest_masked_read():
    prompt = kilavuz.guide_prompt()
    assert "bulutbelge scan" in prompt
    for needle in ("ilk adım bulutbelge scan", "maskeli okumayı (read) öner", "onay verdiğinde", "zorlama"):
        assert needle in prompt, needle


def test_kilavuz_skill_prints_claude_code_skill():
    code, out, _ = run_cli("kilavuz", "--skill")
    assert code == 0 and out == kilavuz.skill_text(kilavuz.command_here())
    head = kilavuz.skill_text().split("---")[1]
    assert "\nname: bulutbelge\n" in head and "\ndescription: " in head
    body = kilavuz.skill_text()
    for needle in ("bulutbelge scan", "bulutbelge read", "bulutbelge mask", "bulutbelge folders", "Çıkış kodları", "Örnek akış"):
        assert needle in body, needle
    for code_ in cli.EXIT_CODES:
        assert f"| {code_} |" in body
    assert run_cli("kilavuz", "--skill", "--yonerge")[0] == 2
    assert not (settings.data_dir() / "islem-gunlugu.jsonl").exists()


def test_skill_uses_the_real_command_and_is_packaged():
    text = kilavuz.skill_text('"C:\\Program Files\\BulutBelge\\engine\\bulutbelge-engine.exe"')
    assert '"C:\\Program Files\\BulutBelge\\engine\\bulutbelge-engine.exe" scan "<dosya>"' in text
    assert "name: bulutbelge\n" in text  # ön bilgi değişmez
    engine = ROOT / "desktop" / "engine"
    assert '"skill/SKILL.md"' in (engine / "pyproject.toml").read_text(encoding="utf-8")
    assert "'skill' / 'SKILL.md'" in (engine / "build.py").read_text(encoding="utf-8")
