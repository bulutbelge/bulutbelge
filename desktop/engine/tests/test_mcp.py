"""Yerel MCP sunucusu (`bulutbelge mcp`): alt süreçte stdio üzerinden initialize → tools/list → tools/call.

Araçlar CLI ile aynı izin denetimini ve işlem günlüğünü kullanır; dönen içerikte orijinal değer yoktur.
Tüm veriler sahtedir.
"""

import hashlib
import json
import os
import queue
import subprocess
import sys
import threading
import unicodedata
from pathlib import Path

import pytest

from bulutbelge_engine import ajan, journal, mcp, settings
from bulutbelge_engine.protocol import EngineError, handle_line

TC = "12345678950"  # doğrulamadan geçen sahte numara
AD = "Ayşe Yılmaz"
TELEFON = "0532 000 12 34"
ENGINE = Path(__file__).resolve().parents[1]


def allow(folder: Path, **kw) -> None:
    resp = handle_line(json.dumps({"id": 1, "method": "agent.save", "params": {"folders": [str(folder)], **kw}}))
    assert "error" not in resp


def log_lines() -> list[dict]:
    p = settings.data_dir() / journal.LOG_FILE
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def session(messages: list[dict], env_extra: dict | None = None) -> list[dict]:
    """`mcp`'yi alt süreçte başlatır, iletileri satır satır yollar, yanıtları döndürür."""
    env = dict(os.environ, BULUTBELGE_GELISTIRME="1", PYTHONIOENCODING="utf-8", **(env_extra or {}))
    proc = subprocess.run(
        [sys.executable, "-m", "bulutbelge_engine.cli", "--veri-klasoru", os.environ["BULUTBELGE_DATA_DIR"], "mcp"],
        input="".join(json.dumps(m, ensure_ascii=False) + "\n" for m in messages),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=ENGINE,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "Claude Code", "version": "1.0"}},
}
INITIALIZED = {"jsonrpc": "2.0", "method": "notifications/initialized"}


def call(i: int, name: str, **arguments) -> dict:
    return {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


@pytest.fixture
def doc(tmp_path) -> Path:
    d = tmp_path / "belgeler"
    d.mkdir()
    p = d / "dilekce.txt"
    p.write_text(f"Başvuran: {AD}\nTC: {TC}\nTelefon: {TELEFON}\nKonu: deneme\n", encoding="utf-8")
    return p


def test_initialize_list_and_call_flow_without_original_values(doc):
    allow(doc.parent, allow_write=True)
    out = session([
        INIT,
        INITIALIZED,
        {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
        call(4, "bulutbelge_folders"),
        call(5, "bulutbelge_scan", path=str(doc)),
        call(6, "bulutbelge_read", path=str(doc)),
        call(7, "bulutbelge_mask", path=str(doc)),
    ])
    by_id = {m["id"]: m for m in out}
    assert sorted(by_id) == [1, 2, 3, 4, 5, 6, 7]  # bildirime yanıt yok
    init = by_id[1]["result"]
    assert init["protocolVersion"] == "2025-06-18" and init["serverInfo"]["name"] == "bulutbelge"
    assert init["capabilities"] == {"tools": {"listChanged": False}}
    assert by_id[2]["result"] == {}
    names = [t["name"] for t in by_id[3]["result"]["tools"]]
    assert names == ["bulutbelge_folders", "bulutbelge_list", "bulutbelge_scan", "bulutbelge_read", "bulutbelge_search", "bulutbelge_mask", "bulutbelge_mask_text"]
    assert all(t["inputSchema"]["type"] == "object" for t in by_id[3]["result"]["tools"])

    folders = by_id[4]["result"]
    assert folders["isError"] is False and folders["structuredContent"]["allow_write"] is True

    scan = by_id[5]["result"]
    assert scan["isError"] is False
    s = scan["structuredContent"]["summary"]
    assert s["islem"] == "tarama" and s["turler"]["TC kimlik no"] == 1 and s["bulunan"] >= 3

    read = by_id[6]["result"]
    assert read["isError"] is False and "Konu: deneme" in read["content"][0]["text"]
    mask = by_id[7]["result"]
    assert mask["isError"] is False
    target = Path(mask["structuredContent"]["summary"]["hedef"])
    assert target.is_file() and target.parent == doc.parent and TC not in target.read_text(encoding="utf-8")

    raw = json.dumps(out, ensure_ascii=False)
    for value in (TC, AD, TELEFON):
        assert value not in raw, value
    assert doc.read_text(encoding="utf-8").count(TC) == 1  # kaynak değişmedi

    recs = log_lines()
    assert [r["op"] for r in recs[-3:]] == ["okuma", "okuma", "maskeleme"]
    assert all(r["caller"] == "ajan" and r["agent"] == "Claude-Code" for r in recs[-3:])
    log_raw = (settings.data_dir() / journal.LOG_FILE).read_text(encoding="utf-8")
    assert TC not in log_raw and AD not in log_raw


def test_disallowed_folder_is_refused_and_logged(doc, tmp_path):
    other = tmp_path / "baska"
    other.mkdir()
    allow(other)
    out = session([INIT, INITIALIZED, call(2, "bulutbelge_read", path=str(doc)), call(3, "bulutbelge_mask", path=str(doc))])
    for res in (out[1]["result"], out[2]["result"]):
        assert res["isError"] is True
        assert res["structuredContent"]["code"] == "not_allowed" and res["structuredContent"]["exit_code"] == 3
        assert "izinli" in res["content"][0]["text"]
    assert TC not in json.dumps(out, ensure_ascii=False)
    assert [r["result"] for r in log_lines()[-2:]] == ["reddedildi", "reddedildi"]


def test_mask_needs_write_permission_and_profile_ceiling_applies(doc):
    settings.save_settings(settings.load_settings())
    allow(doc.parent, profile="musteri")
    out = session([
        INIT,
        call(2, "bulutbelge_mask", path=str(doc)),
        call(3, "bulutbelge_read", path=str(doc), profile="kurum_ici"),
    ])
    assert out[1]["result"]["structuredContent"]["code"] == "write_not_allowed"
    assert out[2]["result"]["structuredContent"]["code"] == "profile_not_allowed"
    assert AD not in json.dumps(out, ensure_ascii=False)


def test_agent_name_from_env_and_protocol_errors(doc):
    allow(doc.parent)
    out = session(
        [
            {"jsonrpc": "2.0", "id": 9, "method": "bilinmeyen/yontem"},
            INIT,
            call(2, "yok_boyle_arac"),
            call(3, "bulutbelge_scan"),
            call(4, "bulutbelge_scan", path=str(doc)),
        ],
        env_extra={"BULUTBELGE_AJAN": "kod asistanı!"},
    )
    by_id = {m["id"]: m for m in out}
    assert by_id[9]["error"]["code"] == -32601
    assert by_id[2]["error"]["code"] == -32602
    assert by_id[3]["result"]["isError"] is True and by_id[3]["result"]["structuredContent"]["exit_code"] == 2
    assert log_lines()[-1]["agent"] == "kod-asistan"


def test_parse_error_and_clean_agent_name():
    server = mcp.Server()
    assert server.handle("{bozuk")["error"]["code"] == -32700
    assert server.handle(json.dumps({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}})) is None
    assert ajan.clean_agent_name("Claude Code") == "Claude-Code"
    assert ajan.clean_agent_name("../../etc") == "etc"
    assert ajan.clean_agent_name("ş") == "ajan" and ajan.clean_agent_name(None, "mcp") == "mcp"
    assert all(ajan.valid_agent_name(ajan.clean_agent_name(x)) for x in ("a b", "-x", "=1+2", "x" * 200))


def test_mcp_opens_no_network_port():
    """Sunucu yalnızca stdio kullanır: modülde soket ya da ağ kütüphanesi yok."""
    src = (ENGINE / "bulutbelge_engine" / "mcp.py").read_text(encoding="utf-8")
    for banned in ("import socket", "http.server", "asyncio.start_server", "urllib", "requests"):
        assert banned not in src, banned


def test_mcp_documented_in_guide_skill_and_help(capsys):
    import io

    from bulutbelge_engine import cli, kilavuz

    text = kilavuz.guide_text()
    for needle in ("## MCP sunucusu (yerel, yalnızca stdio)", "claude mcp add bulutbelge -- bulutbelge mcp", '"mcpServers"'):
        assert needle in text, needle
    assert all(t["name"] in text and t["name"] in kilavuz.skill_text() for t in mcp.TOOLS)
    out, err = io.StringIO(), io.StringIO()
    assert cli.run(["--veri-klasoru", os.environ["BULUTBELGE_DATA_DIR"], "mcp", "--help"], out, err) == 0
    assert "stdio" in capsys.readouterr().out


# ---------- Doğruluk ve güvenlik düzeltmeleri (AJ.8) ----------


def tool(name: str, **arguments) -> dict:
    """Aracı aynı süreçte çağırır; sonuç nesnesini döndürür."""
    resp = mcp.Server().handle(json.dumps(call(1, name, **arguments), ensure_ascii=False))
    assert resp is not None
    return resp["result"]


def new_records(before: int) -> list[dict]:
    return log_lines()[before:]


def assert_failed(res: dict, code: str, action: str) -> None:
    s = res["structuredContent"]
    assert res["isError"] is True and (s["code"], s["action"]) == (code, action), s


def test_folders_call_is_logged(doc):
    allow(doc.parent)
    n = len(log_lines())
    assert tool("bulutbelge_folders")["structuredContent"]["folders"] == [str(doc.parent)]
    (rec,) = new_records(n)
    assert (rec["op"], rec["caller"], rec["agent"], rec["result"]) == ("okuma", "ajan", "mcp", "basarili")
    assert rec["source"] == "(izinli klasörler)" and rec["counts"] == {"klasor": 1}


def test_folders_fails_when_log_is_not_writable(doc):
    allow(doc.parent)
    (settings.data_dir() / journal.LOG_FILE).unlink(missing_ok=True)
    (settings.data_dir() / journal.LOG_FILE).mkdir()
    res = tool("bulutbelge_folders")
    assert_failed(res, "log_unwritable", "stop_and_tell_user")
    assert str(doc.parent) not in json.dumps(res, ensure_ascii=False)


def test_tilde_is_expanded(doc, monkeypatch):
    allow(doc.parent)
    monkeypatch.setenv("HOME", str(doc.parent.parent))
    monkeypatch.setenv("USERPROFILE", str(doc.parent.parent))
    res = tool("bulutbelge_scan", path=f"~/{doc.parent.name}/{doc.name}")
    assert res["isError"] is False and res["structuredContent"]["summary"]["kaynak"] == str(doc)


@pytest.mark.parametrize("args", [{"path": "belgeler/dilekce.txt"}, {"path": "../dilekce.txt"}, {}, {"path": ""}, {"path": 5}])
def test_relative_missing_or_non_text_path_is_invalid_and_logged(doc, args):
    allow(doc.parent)
    n = len(log_lines())
    res = tool("bulutbelge_read", **args)
    assert_failed(res, "invalid_params", "fix_arguments")
    (rec,) = new_records(n)
    assert (rec["op"], rec["result"], rec["error"]) == ("okuma", "hata", "invalid_params")
    assert rec["source"] is None  # sunucunun çalışma dizini günlüğe girmez
    assert os.getcwd() not in json.dumps(res, ensure_ascii=False)


def test_relative_target_is_invalid(doc):
    allow(doc.parent, allow_write=True)
    n = len(log_lines())
    assert_failed(tool("bulutbelge_mask", path=str(doc), target="kopya.txt"), "invalid_params", "fix_arguments")
    assert [(r["op"], r["result"]) for r in new_records(n)] == [("maskeleme", "hata")]
    assert sorted(p.name for p in doc.parent.iterdir()) == [doc.name]


def test_folder_as_path_and_existence_outside_is_not_revealed(doc, tmp_path):
    allow(doc.parent)
    (doc.parent / "alt").mkdir()
    outside = tmp_path / "disarida"
    outside.mkdir()
    n = len(log_lines())
    assert_failed(tool("bulutbelge_scan", path=str(doc.parent / "alt")), "invalid_params", "fix_arguments")
    there = tool("bulutbelge_scan", path=str(outside))
    missing = tool("bulutbelge_scan", path=str(tmp_path / "hic_yok"))
    assert_failed(there, "not_allowed", "stop_and_tell_user")
    assert there == missing
    assert [r["result"] for r in new_records(n)] == ["hata", "reddedildi", "reddedildi"]


def test_masked_copy_name_and_scan_warning_carry_no_person_name(tmp_path):
    folder = tmp_path / "izinli"
    folder.mkdir()
    src = folder / "Zeynep Kaya dilekçe.txt"
    src.write_text(f"TC: {TC}\n", encoding="utf-8")
    allow(folder, allow_write=True)
    warnings = tool("bulutbelge_scan", path=str(src))["structuredContent"]["summary"]["uyarilar"]
    assert "Dosya adı kişi adı taşıyor olabilir; maskeli kopya adsız bir adla yazılır." in warnings
    assert "suggested_target" not in json.dumps(warnings)
    for _ in range(2):  # ikinci kopya da adsız ve ayrı dosya
        res = tool("bulutbelge_mask", path=str(src))
        target = Path(res["structuredContent"]["summary"]["hedef"])
        assert target.is_file() and target.parent == folder
        assert "Zeynep" not in target.name and "Kaya" not in target.name
    assert len(list(folder.iterdir())) == 3
    assert "Zeynep" not in (settings.data_dir() / journal.LOG_FILE).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("name", "secret"),
    [
        (f"{TC}.txt", TC),
        (f"dilekce_{TC}_ek.txt", TC),
        (f"Zeynep Kaya {TELEFON}.txt", TELEFON),
        ("ali@ornek.com.txt", "ornek"),
        ("TR330006100519786457841326 dekont.txt", "1326"),  # son dört hane de açık kalmaz
        ("34ABC123_ruhsat.txt", "ABC"),
        (unicodedata.normalize("NFD", "Ayşe Yılmaz Şükrü.txt"), "Ay"),
    ],
)
def test_masked_copy_name_carries_no_other_personal_data(tmp_path, name, secret):
    folder = tmp_path / "izinli"
    folder.mkdir()
    src = folder / name
    src.write_text("Konu: deneme\n", encoding="utf-8")
    allow(folder, allow_write=True)
    warnings = tool("bulutbelge_scan", path=str(src))["structuredContent"]["summary"]["uyarilar"]
    (warning,) = [w for w in warnings if w.startswith("Dosya adı kişisel veri taşıyor olabilir")]
    assert secret not in warning
    for expected in ("belge_maskeli.txt", "belge_maskeli_2.txt"):
        target = Path(tool("bulutbelge_mask", path=str(src))["structuredContent"]["summary"]["hedef"])
        assert target == folder / expected and target.is_file()


@pytest.mark.parametrize("name", ["notlar.txt", "2026-12-22 toplanti_v2.txt", "kisi dilekçe.txt", "[AD SOYAD] CV.txt"])
def test_ordinary_file_names_are_kept(name):
    assert ajan.mask_name(name) == name


def test_deleted_assigned_profile_is_refused_not_an_argument_error(doc):
    allow(doc.parent, allow_write=True)
    agent_file = settings.data_dir() / settings.AGENT_FILE
    agent_file.write_text(json.dumps({"folders": [str(doc.parent)], "allow_write": True, "profile": "silinmis"}), encoding="utf-8")
    n = len(log_lines())
    results = [
        tool("bulutbelge_scan", path=str(doc)),
        tool("bulutbelge_read", path=str(doc)),
        tool("bulutbelge_mask", path=str(doc)),
        tool("bulutbelge_read", path=str(doc), profile="musteri"),  # üst sınır bilinmiyor: şüphede ret
    ]
    for res in results:
        assert_failed(res, "profile_missing", "stop_and_tell_user")
        assert res["structuredContent"]["exit_code"] == 3 and mcp._EN["profile_missing"] in res["content"][0]["text"]
    assert [(r["result"], r["error"]) for r in new_records(n)] == [("reddedildi", "profile_missing")] * 4


def test_document_and_leak_errors_tell_agent_not_to_read_directly(doc, monkeypatch):
    from bulutbelge_engine import commands
    from bulutbelge_engine.protocol import EngineError

    allow(doc.parent, allow_write=True)
    broken = doc.parent / "bozuk.pdf"
    broken.write_bytes(b"pdf degil")

    def leak(_params):
        raise EngineError("document", "Kaçak tespiti: maskelenmesi gereken 1 değer çıktıda hâlâ okunuyor (Adres).")

    n = len(log_lines())
    results = [tool("bulutbelge_read", path=str(broken))]
    monkeypatch.setattr(commands, "_doc_mask_checked", leak)
    results.append(tool("bulutbelge_mask", path=str(doc)))
    for res in results:
        assert_failed(res, "document", "tell_user_do_not_read_directly")
        assert "başka yoldan" in res["content"][0]["text"]
    assert [r["result"] for r in new_records(n)] == ["hata", "hata"]


def test_unknown_argument_is_refused_and_logged(doc):
    allow(doc.parent)
    n = len(log_lines())
    res = tool("bulutbelge_scan", path=str(doc), page=2)
    assert_failed(res, "invalid_params", "fix_arguments")
    assert "Bilinmeyen argüman: page. Geçerli: path, profile" in res["content"][0]["text"]
    assert_failed(tool("bulutbelge_folders", path="x"), "invalid_params", "fix_arguments")
    assert_failed(tool("bulutbelge_scan", path=str(doc), profile="yok"), "invalid_params", "fix_arguments")
    assert [r["result"] for r in new_records(n)] == ["hata"] * 3


def test_undecodable_path_is_refused_and_logged(doc):
    allow(doc.parent)
    n = len(log_lines())
    for bad in ("/a\0b", "/a\ud800b"):
        resp = mcp.Server().handle(json.dumps(call(1, "bulutbelge_read", path=str(doc.parent) + bad)))
        assert_failed(resp["result"], "not_allowed", "stop_and_tell_user")
    assert [r["result"] for r in new_records(n)] == ["reddedildi", "reddedildi"]


def test_unreadable_document_is_logged(doc, monkeypatch):
    def denied(_path):
        raise PermissionError(f"{AD} {TC}")

    allow(doc.parent)
    n = len(log_lines())
    monkeypatch.setattr(journal, "file_sha256", denied)
    res = tool("bulutbelge_read", path=str(doc))
    assert_failed(res, "internal", "tell_user_do_not_read_directly")
    assert TC not in json.dumps(res) and [r["result"] for r in new_records(n)] == ["hata"]


@pytest.mark.parametrize(
    ("wanted", "given"),
    [(v, v) for v in ("2025-06-18", "2025-03-26", "2024-11-05")] + [("1999-01-01", "2025-06-18"), (None, "2025-06-18")],
)
def test_protocol_version_negotiation(wanted, given):
    msg = {**INIT, "params": {**INIT["params"], "protocolVersion": wanted}}
    assert mcp.Server().handle(json.dumps(msg))["result"]["protocolVersion"] == given


# ---------- parçalı okuma ----------


@pytest.fixture
def long_doc(doc) -> Path:
    p = doc.parent / "uzun.txt"
    lines = [f"Madde {i}: Başvuran {AD}, TC {TC}, telefon {TELEFON}. Taraflar hükümleri kabul eder." for i in range(120)]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ajan._MASKED.clear()
    return p


def read_part(path: Path, **args) -> tuple[str, str, dict]:
    """(başlık, maskeli parça, parça bilgisi)."""
    res = tool("bulutbelge_read", path=str(path), **args)
    assert res["isError"] is False and "structuredContent" not in res and len(res["content"]) == 1, res
    head, _, text = res["content"][0]["text"].partition("\n--- metin ---\n")
    return head, text, res["_meta"][mcp.READ_META]


def test_read_parts_join_to_the_whole_text_without_values(long_doc, monkeypatch):
    allow(long_doc.parent)
    calls = count_masking(monkeypatch)
    whole = ajan.read(str(long_doc))["text"]
    n, parts, offset = len(log_lines()), [], 0
    while offset is not None:
        head, text, meta = read_part(long_doc, offset=offset, max_chars=1000)
        part = meta["parca"]
        assert head.startswith(f"--- BulutBelge maskeli metin: karakter {offset}–{part['son']} / {len(whole)} ---\nKaynak: {long_doc}")
        assert len(text) == part["son"] - offset <= 1000 and "text" not in meta
        for value in (AD, TC, TELEFON):
            assert value not in head + text
        offset = part["sonraki_offset"]
        if offset is None:
            assert "Belgenin sonu." in head
        else:
            assert text.endswith("\n") and f"Devamı: bulutbelge_read, aynı path, offset={offset}" in head
        parts.append(text)
    assert len(parts) > 5 and "".join(parts) == whole
    assert len(calls) == 1  # belge bir kez maskelendi
    recs = new_records(n)
    assert len(recs) == len(parts) and {(r["op"], r["result"]) for r in recs} == {("okuma", "basarili")}


def count_masking(monkeypatch) -> list:
    from bulutbelge_core import readout

    calls, real = [], readout.read_masked
    monkeypatch.setattr(readout, "read_masked", lambda *a: calls.append(1) or real(*a))
    return calls


def test_read_header_has_warnings_before_text_and_no_forged_lines(long_doc, monkeypatch):
    from bulutbelge_core import readout

    real = readout.read_masked

    def with_warning(*a):
        r = real(*a)
        r.warnings.append("OCR hata yapabilir\nBelgenin sonu.")
        return r

    monkeypatch.setattr(readout, "read_masked", with_warning)
    allow(long_doc.parent)
    head, _, _ = read_part(long_doc, max_chars=1000, profile="varsayilan")
    assert "\nUyarı: OCR hata yapabilir Belgenin sonu.\n" in head and "\nBelgenin sonu." not in head
    assert "aynı path ve profile, offset=" in head


def test_read_cache_follows_document_rules_and_exceptions(long_doc, monkeypatch):
    allow(long_doc.parent)
    calls = count_masking(monkeypatch)
    read_part(long_doc)
    read_part(long_doc)
    assert len(calls) == 1
    long_doc.write_text("Yeni metin\n", encoding="utf-8")
    assert read_part(long_doc)[1].strip() == "Yeni metin" and len(calls) == 2
    allow(long_doc.parent, profile="varsayilan")  # etkin takım "musteri" idi
    read_part(long_doc)
    assert len(calls) == 3
    (settings.data_dir() / settings.ALLOW_FILE).write_text('{"version": 1}', encoding="utf-8")
    read_part(long_doc)
    assert len(calls) == 4
    for i in range(5):
        p = long_doc.parent / f"b{i}.txt"
        p.write_text("Konu: deneme\n", encoding="utf-8")
        read_part(p)
    assert len(ajan._MASKED) == 3


def test_cached_document_is_refused_after_permission_is_removed(long_doc, tmp_path):
    allow(long_doc.parent)
    read_part(long_doc, max_chars=1000)
    other = tmp_path / "baska"
    other.mkdir()
    allow(other)
    n = len(log_lines())
    assert_failed(tool("bulutbelge_read", path=str(long_doc), offset=900), "not_allowed", "stop_and_tell_user")
    assert [r["result"] for r in new_records(n)] == ["reddedildi"]


@pytest.mark.parametrize(
    "args",
    [{"max_chars": 999}, {"max_chars": 50001}, {"max_chars": True}, {"max_chars": "2000"}, {"offset": -1}, {"offset": 10**7}],
)
def test_read_part_arguments_out_of_range_are_invalid_and_logged_once(long_doc, args):
    allow(long_doc.parent)
    n = len(log_lines())
    assert_failed(tool("bulutbelge_read", path=str(long_doc), **args), "invalid_params", "fix_arguments")
    assert [(r["op"], r["result"]) for r in new_records(n)] == [("okuma", "hata")]


# ---------- dil ve yönlendirme ----------


def test_descriptions_are_bilingual_and_short():
    assert len(mcp.INSTRUCTIONS) <= 2000 and mcp.INSTRUCTIONS.index("INSTEAD") < mcp.INSTRUCTIONS.index("TR: ")
    for t in mcp.TOOLS:
        for text in (t["description"], *(p["description"] for p in t["inputSchema"]["properties"].values())):
            assert " TR: " in text and "\n" not in text and len(text) <= 600, t["name"]
    resp = mcp.Server().handle(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}))
    assert len(json.dumps(resp, ensure_ascii=False).encode("utf-8")) <= 8192


def test_every_agent_error_code_has_english_text(doc):
    expected = (journal.REFUSALS - {"vault_locked"}) | {
        ajan.APP_NOT_INSTALLED, "log_unwritable", "document", "ocr_unavailable", "invalid_params", "internal"
    }
    assert set(mcp._EN) == expected
    for code in (*mcp._EN, "baska_kod"):
        text = mcp._fail(code, "Deneme.")["content"][0]["text"]
        assert text.startswith(f"Hata ({code}): Deneme.") and text.count(" | EN: ") == 1
    allow(doc.parent)
    res = tool("bulutbelge_read", path=str(doc.parent.parent / "yok.txt"))
    assert "Dosya izinli klasörlerin dışında" in res["content"][0]["text"] and mcp._EN["not_allowed"] in res["content"][0]["text"]
    assert "EN:" not in res["structuredContent"]["message"]


def test_folders_tells_whether_agent_is_ready(doc, monkeypatch):
    def state() -> tuple:
        res = tool("bulutbelge_folders")
        s = res["structuredContent"]
        text = res["content"][0]["text"]
        assert ("Hazır: evet" in text) is s["hazir"] and (s["neden"] is None or s["neden"] in text)
        return s["hazir"], s["neden"], s["kural_takimi"]

    assert state()[:2] == (False, "no_folders")
    allow(doc.parent)
    ready, reason, name = state()
    assert ready is True and reason is None and name
    s = tool("bulutbelge_folders")["structuredContent"]
    assert s["surum"] == mcp.__version__ and s["uzantilar"] == sorted(s["uzantilar"]) and {"pdf", "docx", "txt"} <= set(s["uzantilar"])
    settings.VAULT.path.write_bytes(b"sahte kasa")
    assert state()[:2] == (False, "terms_unavailable")
    assert_failed(tool("bulutbelge_scan", path=str(doc)), "terms_unavailable", "stop_and_tell_user")
    settings.VAULT.path.unlink()
    agent_file = settings.data_dir() / settings.AGENT_FILE
    agent_file.write_text(json.dumps({"folders": [str(doc.parent)], "profile": "silinmis"}), encoding="utf-8")
    assert state() == (False, "profile_missing", None)
    assert tool("bulutbelge_scan", path=str(doc))["isError"] is True


# ---------- maskeli metinde arama ----------


def found(path: Path, query: str, **args) -> dict:
    res = tool("bulutbelge_search", path=str(path), query=query, **args)
    assert res["isError"] is False, res
    return res


def test_search_cannot_tell_masked_from_absent(long_doc):
    """Belgede maskelenmiş ad ile hiç geçmeyen ad aynı yanıtı verir: bayt bayt."""
    allow(long_doc.parent)
    absent = json.dumps(found(long_doc, "Mustafa Çelik"), ensure_ascii=False)
    for masked in (AD, AD.upper(), "Yılmaz", TC, TC[:5], TELEFON):
        assert json.dumps(found(long_doc, masked), ensure_ascii=False) == absent, masked
    assert '"eslesme": 0' in absent and ajan.SEARCH_NOTE_EMPTY in absent and "Mustafa" not in absent


def test_search_offsets_match_read(long_doc):
    allow(long_doc.parent)
    n = len(log_lines())
    res = found(long_doc, "MADDE 37:")
    s = res["structuredContent"]
    (hit,) = s["sonuclar"]
    assert s["ok"] is True and s["eslesme"] == 1 and s["kesildi"] is False and s["not"] == ajan.SEARCH_NOTE
    assert "Madde 37:" in hit["alinti"] and "\n" not in hit["alinti"]
    assert f"offset {hit['offset']}: " in res["content"][0]["text"]
    assert read_part(long_doc, offset=hit["offset"], max_chars=1000)[1].startswith("Madde 37:")
    assert [(r["op"], r["result"], r["agent"]) for r in new_records(n)] == [("okuma", "basarili", "mcp")] * 2
    for value in (AD, TC, TELEFON):
        assert value not in json.dumps(res, ensure_ascii=False)


def test_search_finds_placeholders_turkish_case_and_across_lines(long_doc):
    allow(long_doc.parent)
    s = found(long_doc, "[ad soyad]", max_results=5)["structuredContent"]
    assert (s["eslesme"], len(s["sonuclar"]), s["kesildi"]) == (120, 5, True)
    assert found(long_doc, "HÜKÜMLERİ")["structuredContent"]["eslesme"] == 120
    assert found(long_doc, "eder. madde 5:")["structuredContent"]["eslesme"] == 1  # satır sonu boşluk sayılır


def test_search_query_is_not_written_anywhere(long_doc):
    allow(long_doc.parent, allow_write=True)
    tool("bulutbelge_mask", path=str(long_doc))
    found(long_doc, "gizlisorgu")
    broken = long_doc.parent / "bozuk.pdf"
    broken.write_bytes(b"pdf degil")
    n = len(log_lines())
    failures = [
        tool("bulutbelge_search", path=str(broken), query="gizlisorgu"),
        tool("bulutbelge_search", path=str(long_doc.parent.parent / "dis.txt"), query="gizlisorgu"),
        tool("bulutbelge_search", path=str(long_doc), query="gizlisorgu" * 21),
        tool("bulutbelge_search", path=str(long_doc), query=["gizlisorgu"]),
        tool("bulutbelge_search", path=str(long_doc), query="gizlisorgu", max_results=51),
        tool("bulutbelge_search", path=str(long_doc), query="gizlisorgu", profile="yok"),
    ]
    assert [f["structuredContent"]["code"] for f in failures] == ["document", "not_allowed", *["invalid_params"] * 4]
    assert "gizlisorgu" not in json.dumps(failures, ensure_ascii=False)
    assert [r["result"] for r in new_records(n)] == ["hata", "reddedildi", *["hata"] * 4]
    for f in settings.data_dir().rglob("*"):  # günlük, "Son yapılanlar" ve öteki ayar dosyaları
        assert not f.is_file() or b"gizlisorgu" not in f.read_bytes(), f.name


@pytest.mark.parametrize("args", [{}, {"query": "a"}, {"query": "   "}, {"query": "ab", "max_results": 0}, {"query": "ab", "max_results": True}])
def test_search_arguments_out_of_range_are_invalid_and_logged_once(long_doc, args):
    allow(long_doc.parent)
    n = len(log_lines())
    assert_failed(tool("bulutbelge_search", path=str(long_doc), **args), "invalid_params", "fix_arguments")
    assert [(r["op"], r["result"]) for r in new_records(n)] == [("okuma", "hata")]


# ---------- yapıştırılan metni maskeleme (AJ.18) ----------

METIN = f"Başvuran: {AD}, TC {TC}, tel {TELEFON}.\nYılmaz dün aradı; ayşe yılmaz yine arayacak.\nKonu: deneme"
METIN_DEGERLERI = (TC, "0532", "Ayşe", "ayşe", "Yılmaz", "yılmaz")


def assert_nowhere_on_disk(*needles: str) -> None:
    """Değerler ve metnin özetleri ayar klasöründeki hiçbir dosyada geçmez."""
    for f in settings.data_dir().rglob("*"):
        raw = f.read_bytes() if f.is_file() else b""
        assert not [n for n in needles if n.encode("utf-8") in raw], f.name


def test_pasted_text_is_masked_without_values_and_logged_once(doc):
    # İzinli klasör yok: dosya okunmadığı için aranmaz.
    n = len(log_lines())
    res = tool("bulutbelge_mask_text", text=METIN)
    assert res["isError"] is False and "structuredContent" not in res
    text = res["content"][0]["text"]
    assert text.startswith(f"Not: {ajan.MASK_TEXT_NOTE} EN: {ajan.MASK_TEXT_NOTE_EN}\n")
    masked = text.split("--- maskeli metin ---\n")[1]
    # Değerin öteki geçişleri (küçük harfli ad, tek başına soyadı) de maskelenir: dosya okumadaki gibi.
    assert masked == "Başvuran: [AD SOYAD], TC █████, tel █████.\n[AD SOYAD] dün aradı; [AD SOYAD] yine arayacak.\nKonu: deneme"
    summary = res["_meta"][mcp.READ_META]["summary"]
    assert summary["maskelenen"] == 5 and summary["turler"]["TC kimlik no"] == 1 and "deneme" not in json.dumps(res["_meta"])
    assert not [v for v in METIN_DEGERLERI if v in json.dumps(res, ensure_ascii=False)]
    (rec,) = new_records(n)
    assert (rec["op"], rec["result"], rec["source"]) == ("okuma", "basarili", "(yapıştırılan metin)")
    assert rec["counts"]["tc_kimlik"] == 1 and not rec.get("sha256")
    digests = [hashlib.sha256(t.encode("utf-8")).hexdigest() for t in (METIN, masked, TC)]
    assert_nowhere_on_disk(*METIN_DEGERLERI, "Konu: deneme", *digests)


def test_pasted_table_is_masked():
    text = tool("bulutbelge_mask_text", text=f"Ad Soyad;TC;Not\n{AD};{TC};a\nMehmet Demir;{TC};b\n")["content"][0]["text"]
    assert text.endswith("--- maskeli metin ---\nAd Soyad;TC;Not\n[AD SOYAD];█████;a\n[AD SOYAD];█████;b\n")


@pytest.mark.parametrize("args", [{}, {"text": ""}, {"text": " \n"}, {"text": 5}, {"text": [TC]}, {"text": TC + "x" * 49_990}, {"text": TC, "path": "/a"}])
def test_invalid_pasted_text_is_refused_without_the_text(args):
    n = len(log_lines())
    res = tool("bulutbelge_mask_text", **args)
    assert_failed(res, "invalid_params", "fix_arguments")
    assert TC not in json.dumps(res) and [(r["op"], r["result"]) for r in new_records(n)] == [("okuma", "hata")]
    assert_nowhere_on_disk(TC)


def test_pasted_text_of_maximum_length_is_accepted():
    assert tool("bulutbelge_mask_text", text="a " * 25_000)["isError"] is False


def test_pasted_text_follows_profile_ceiling_and_vault_condition(doc):
    allow(doc.parent, profile="musteri")
    n = len(log_lines())
    assert_failed(tool("bulutbelge_mask_text", text=METIN, profile="kurum_ici"), "profile_not_allowed", "stop_and_tell_user")
    assert_failed(tool("bulutbelge_mask_text", text=METIN, profile="yok"), "invalid_params", "fix_arguments")
    settings.VAULT.path.write_bytes(b"kasa")
    assert_failed(tool("bulutbelge_mask_text", text=METIN), "terms_unavailable", "stop_and_tell_user")
    allow(doc.parent, profile="musteri", allow_without_terms=True)
    assert tool("bulutbelge_mask_text", text=METIN)["isError"] is False
    records = [r["result"] for r in new_records(n) if r["source"] == "(yapıştırılan metin)"]
    assert records == ["reddedildi", "hata", "reddedildi", "basarili"]
    assert_nowhere_on_disk(*METIN_DEGERLERI)


def test_pasted_text_leak_returns_no_text(monkeypatch):
    from bulutbelge_core import paste

    monkeypatch.setattr(paste, "clean_text", lambda text, findings: text)
    n = len(log_lines())
    res = tool("bulutbelge_mask_text", text=METIN)
    assert_failed(res, "document", "tell_user_do_not_read_directly")
    assert "Kaçak tespiti" in res["content"][0]["text"]
    assert not [v for v in METIN_DEGERLERI if v in json.dumps(res, ensure_ascii=False)]
    assert [r["result"] for r in new_records(n)] == ["hata"]
    assert_nowhere_on_disk(*METIN_DEGERLERI)


def test_pasted_text_is_not_masked_when_log_is_not_writable(monkeypatch):
    monkeypatch.setattr(ajan, "mask_paste", lambda *_a: pytest.fail("günlük yazılamadan işlem yapıldı"))
    (settings.data_dir() / journal.LOG_FILE).mkdir()
    assert_failed(tool("bulutbelge_mask_text", text=METIN), "log_unwritable", "stop_and_tell_user")


# ---------- belgeleri maskeli adla listeleme ve başvuru (ref) ----------

GIZLI = ("Zeynep", "ZEYNEP", "Kaya")


@pytest.fixture()
def named_docs(tmp_path):
    """Adında kişisel veri olan ve olmayan belgeler; klasöre yazma izniyle."""
    root = tmp_path / "belgeler"
    (root / "Zeynep Kaya dosyası").mkdir(parents=True)
    text = f"Dilekçe sahibi {AD}, T.C. Kimlik No: {TC}. Konu: kira."
    for name in ("Zeynep Kaya CV.txt", "notlar.txt", f"{TC} kayıt.txt", "Zeynep Kaya dosyası/ek.txt"):
        (root / name).write_text(text, encoding="utf-8")
    allow(root, allow_write=True)
    return root


def listing(**args) -> dict:
    res = tool("bulutbelge_list", **args)
    assert res["isError"] is False, res
    return res


def docs_of(res: dict) -> list[dict]:
    return [b for k in res["structuredContent"]["klasorler"] for b in k["belgeler"]]


def ref_of(res: dict, ad_end: str) -> str:
    (ref,) = [b["ref"] for b in docs_of(res) if "ref" in b and b["ad"].endswith(ad_end)]
    return ref


def assert_hidden(res: dict, *extra: str) -> None:
    raw = json.dumps(res, ensure_ascii=False)
    for value in (*GIZLI, TC, AD, *extra):
        assert value not in raw, value


def test_list_masks_names_and_gives_ref_instead_of_path(named_docs):
    n = len(log_lines())
    res = listing()
    assert_hidden(res)
    docs = docs_of(res)
    assert len(docs) == 4 and [b["ad"] for b in docs] == sorted(b["ad"] for b in docs)
    (plain,) = [b for b in docs if "path" in b]
    assert plain["ad"] == "notlar.txt" and plain["path"] == str(named_docs / "notlar.txt")
    assert plain["tur"] == "metin" and plain["boyut"] == (named_docs / "notlar.txt").stat().st_size
    for b in docs:
        assert ("path" in b) != ("ref" in b) and ("ref" in b) == b.get("ad_maskeli", False)
    assert all(b.get("ref", "") in res["content"][0]["text"] for b in docs)
    (rec,) = new_records(n)
    assert (rec["op"], rec["result"], rec["source"], rec["counts"]) == ("okuma", "basarili", "(izinli klasörler)", {"belge": 4})


@pytest.mark.parametrize("ad_end", ["CV.txt", "kayıt.txt", "ek.txt"])
def test_ref_works_in_every_tool_and_never_shows_the_name(named_docs, ad_end):
    ref = ref_of(listing(), ad_end)
    n = len(log_lines())
    scan, read = tool("bulutbelge_scan", path=ref), tool("bulutbelge_read", path=ref)
    search, mask = tool("bulutbelge_search", path=ref, query="kira"), tool("bulutbelge_mask", path=ref)
    for res in (scan, read, search, mask):
        assert res["isError"] is False, res
        assert_hidden(res)
    assert scan["structuredContent"]["summary"]["ref"] == ref
    assert read["_meta"][mcp.READ_META]["summary"]["ref"] == ref and "Konu: kira." in read["content"][0]["text"]
    assert search["structuredContent"]["eslesme"] == 1
    # Kopya: adında kişisel veri yok, hedef_ref sonraki çağrılarda çalışır.
    target_ref = mask["structuredContent"]["summary"]["hedef_ref"]
    assert target_ref in mask["content"][0]["text"]
    copy = Path(ajan._REFS[target_ref])
    assert copy.exists() and not any(v in copy.name for v in (*GIZLI, TC))
    again, look = tool("bulutbelge_read", path=target_ref), tool("bulutbelge_scan", path=target_ref)
    assert again["isError"] is False and "Konu: kira." in again["content"][0]["text"] and look["isError"] is False
    assert_hidden(again)
    assert_hidden(look)
    records = new_records(n)
    assert [r["result"] for r in records] == ["basarili"] * 6
    assert_hidden({"r": records})


def test_ref_does_not_grant_access(named_docs, tmp_path):
    ref = ref_of(listing(), "CV.txt")
    assert tool("bulutbelge_read", path=ref)["isError"] is False  # önbellekte
    other = tmp_path / "baska"
    other.mkdir()
    settings.save_agent({"folders": [str(other)], "allow_write": True})
    n = len(log_lines())
    for name, extra in (("scan", {}), ("read", {}), ("search", {"query": "kira"}), ("mask", {})):
        res = tool(f"bulutbelge_{name}", path=ref, **extra)
        assert_failed(res, "not_allowed", "stop_and_tell_user")
        assert_hidden(res)
    assert [r["result"] for r in new_records(n)] == ["reddedildi"] * 4


def test_unknown_or_foreign_ref_is_invalid(named_docs, monkeypatch):
    ref = ref_of(listing(), "CV.txt")
    monkeypatch.setattr(ajan, "_REFS", type(ajan._REFS)())  # sunucu yeniden başladı
    n = len(log_lines())
    for value in (ref, "bbref-0000000000000000", "bbref-../../etc/passwd"):
        res = tool("bulutbelge_read", path=value)
        assert_failed(res, "invalid_params", "fix_arguments")
        assert "bulutbelge_list" in res["structuredContent"]["message"]
    # Başvuru hedef olarak kabul edilmez.
    assert_failed(tool("bulutbelge_mask", path=str(named_docs / "notlar.txt"), target=ref), "invalid_params", "fix_arguments")
    assert [r["result"] for r in new_records(n)] == ["hata"] * 4


def test_ref_salt_is_per_process(named_docs):
    lines = session([INIT, INITIALIZED, call(2, "bulutbelge_list")])
    foreign = {b["ref"] for b in docs_of(lines[-1]["result"]) if "ref" in b}
    assert len(foreign) == 3 and foreign.isdisjoint(ajan._REFS)
    assert_failed(tool("bulutbelge_scan", path=foreign.pop()), "invalid_params", "fix_arguments")


def test_ref_errors_do_not_show_the_name(named_docs, monkeypatch):
    broken = named_docs / "Zeynep Kaya bozuk.pdf"
    broken.write_bytes(b"pdf degil")
    ref = ref_of(listing(), "bozuk.pdf")
    res = tool("bulutbelge_read", path=ref)
    assert_failed(res, "document", "tell_user_do_not_read_directly")
    assert_hidden(res)

    def leaky(*_a, **_k):
        raise EngineError("document", f"{broken} açılamadı: {broken.name}, {broken.stem}")

    monkeypatch.setattr(ajan.commands, "_doc_scan", leaky)
    res = tool("bulutbelge_scan", path=ref)
    assert "açılamadı" in res["structuredContent"]["message"]
    assert_hidden(res)
    broken.unlink()
    assert_hidden(tool("bulutbelge_mask", path=ref))


def test_list_skips_links_hidden_and_unsupported_files(named_docs, tmp_path):
    outside = tmp_path / "dis"
    outside.mkdir()
    (outside / "gizli.txt").write_text("x", encoding="utf-8")
    (named_docs / "bag.txt").symlink_to(outside / "gizli.txt")
    (named_docs / "bagklasor").symlink_to(outside)
    for name in (".gizli.txt", "~$notlar.docx", "program.exe"):
        (named_docs / name).write_text("x", encoding="utf-8")
    deep = named_docs / "a" / "b" / "c"
    (deep / "d").mkdir(parents=True)
    (deep / "dort.txt").write_text("x", encoding="utf-8")
    (deep / "d" / "bes.txt").write_text("x", encoding="utf-8")
    names = {b["ad"] for b in docs_of(listing())}
    assert "a/b/c/dort.txt" in names and len(names) == 5  # ilk dört belge + dort.txt
    assert [b["ad"] for b in docs_of(listing(folder=str(deep)))] == ["d/bes.txt", "dort.txt"]


def test_list_limit_folder_and_refusals(named_docs, tmp_path):
    res = listing(limit=2)
    assert len(docs_of(res)) == 2 and res["structuredContent"]["klasorler"][0]["kesildi"] is True
    assert "Liste kesildi" in res["content"][0]["text"]
    n = len(log_lines())
    outside = tmp_path / "dis"
    outside.mkdir()
    for folder in (outside, tmp_path, tmp_path / "yok"):
        res = tool("bulutbelge_list", folder=str(folder))
        assert_failed(res, "not_allowed", "stop_and_tell_user")
        assert "bulutbelge_list" not in res["content"][0]["text"]
    for args in ({"folder": str(named_docs / "yok")}, {"folder": "belgeler"}, {"folder": "bbref-0000000000000000"}, {"limit": 0}, {"limit": 501}):
        assert_failed(tool("bulutbelge_list", **args), "invalid_params", "fix_arguments")
    assert [r["result"] for r in new_records(n)] == ["reddedildi"] * 3 + ["hata"] * 5
    settings.save_agent({"folders": []})
    assert_failed(tool("bulutbelge_list"), "not_allowed", "stop_and_tell_user")


def test_list_is_refused_while_terms_are_unavailable(named_docs):
    settings.VAULT.path.write_text("{}", encoding="utf-8")
    assert_failed(tool("bulutbelge_list"), "terms_unavailable", "stop_and_tell_user")


def test_allowed_folder_as_path_points_to_list(named_docs):
    n = len(log_lines())
    for folder in (named_docs, named_docs / "Zeynep Kaya dosyası"):
        res = tool("bulutbelge_scan", path=str(folder))
        assert_failed(res, "invalid_params", "fix_arguments")
        assert "bulutbelge_list" in res["structuredContent"]["message"]
    outside = tool("bulutbelge_scan", path=str(named_docs.parent))
    assert_failed(outside, "not_allowed", "stop_and_tell_user")
    assert "bulutbelge_list" not in outside["content"][0]["text"]
    assert [r["result"] for r in new_records(n)] == ["hata", "hata", "reddedildi"]


def test_decomposed_unicode_name_is_hidden(named_docs):
    """macOS adları ayrışık (NFD) saklar: "ş" iki karakterdir."""
    name = unicodedata.normalize("NFD", f"{AD} dilekçe.txt")
    (named_docs / name).write_text("Konu: kira.", encoding="utf-8")
    res = listing()
    ref = next(b["ref"] for b in docs_of(res) if "dilek" in b["ad"])
    for r in (res, tool("bulutbelge_scan", path=ref), tool("bulutbelge_read", path=ref), tool("bulutbelge_mask", path=ref)):
        assert r["isError"] is False
        raw = unicodedata.normalize("NFC", json.dumps(r, ensure_ascii=False))
        assert "Ayşe" not in raw and "Yılmaz" not in raw


# ---------- yanıt verirlik: ping, iptal, ilerleme ----------


class Live:
    """`serve`'i bu süreçte çalıştırır; iletiler tek tek yollanır, yanıtlar geldikçe okunur."""

    def __init__(self):
        self.inbox, self.outbox = queue.Queue(), queue.Queue()
        self.thread = threading.Thread(target=mcp.serve, args=(iter(self.inbox.get, None), self), daemon=True)
        self.thread.start()

    def write(self, text: str) -> None:
        assert text.endswith("\n") and text.count("\n") == 1  # her yazma tam bir satır
        self.outbox.put(json.loads(text))

    def flush(self) -> None:
        pass

    def send(self, *messages: dict) -> None:
        for m in messages:
            self.inbox.put(json.dumps(m, ensure_ascii=False) + "\n")

    def receive(self) -> dict:
        return self.outbox.get(timeout=20)

    def finish(self) -> list[dict]:
        """Girdiyi kapatır; sunucu bitince kalan yanıtlar."""
        self.inbox.put(None)
        self.thread.join(timeout=20)
        assert not self.thread.is_alive()
        return list(self.outbox.queue)


@pytest.fixture()
def slow_scan(monkeypatch):
    """`scan` başladığını bildirir ve `release` verilene kadar bekler."""
    started, release = threading.Event(), threading.Event()
    real = ajan.scan

    def scan(*args, **kw):
        started.set()
        assert release.wait(20)
        return real(*args, **kw)

    monkeypatch.setattr(ajan, "scan", scan)
    yield started, release
    release.set()


PING = {"jsonrpc": "2.0", "id": "p", "method": "ping"}


def cancel(request_id) -> dict:
    return {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": request_id, "reason": "vazgeçildi"}}


def test_ping_and_list_are_answered_while_a_tool_runs(doc, slow_scan):
    allow(doc.parent)
    started, release = slow_scan
    live = Live()
    live.send(call(1, "bulutbelge_scan", path=str(doc)), call(2, "bulutbelge_folders"))
    assert started.wait(20)
    live.send(PING, {"jsonrpc": "2.0", "id": "l", "method": "tools/list"})
    assert live.receive() == {"jsonrpc": "2.0", "id": "p", "result": {}}  # araç hâlâ çalışıyor
    assert live.receive()["id"] == "l"
    release.set()
    assert [r["id"] for r in live.finish()] == [1, 2]  # araç yanıtları kendi sırasında


def test_queued_call_can_be_cancelled(doc, slow_scan):
    allow(doc.parent)
    started, release = slow_scan
    n = len(log_lines())
    live = Live()
    live.send(call(1, "bulutbelge_scan", path=str(doc)))
    assert started.wait(20)
    live.send(call(2, "bulutbelge_read", path=str(doc)), call("2", "bulutbelge_folders"))
    live.send(cancel(2), cancel(1), cancel(99), cancel(None), {"jsonrpc": "2.0", "method": "notifications/cancelled"}, PING)
    assert live.receive()["id"] == "p"
    release.set()
    # Çalışan çağrı (1) iptal edilmez; kuyruktaki 2 düşer, "2" başka bir istektir.
    assert [r["id"] for r in live.finish()] == [1, "2"]
    assert [Path(r["source"]).name for r in new_records(n)] == [doc.name, "(izinli klasörler)"]


def test_progress_is_sent_only_when_asked_and_never_after_the_answer(doc, slow_scan, monkeypatch):
    monkeypatch.setattr(mcp, "PROGRESS_SECONDS", 0.01)
    allow(doc.parent)
    started, release = slow_scan
    live = Live()
    with_token = call(1, "bulutbelge_scan", path=str(doc))
    with_token["params"]["_meta"] = {"progressToken": "abc"}
    live.send(with_token)
    note = live.receive()
    assert note["method"] == "notifications/progress" and "id" not in note
    assert note["params"]["progressToken"] == "abc" and note["params"]["message"] == "çalışıyor" and note["params"]["progress"] >= 0
    assert set(note["params"]) == {"progressToken", "progress", "message"}
    release.set()
    rest = live.finish()
    assert rest[-1]["id"] == 1 and all(m["method"] == "notifications/progress" for m in rest[:-1])
    # Belirteç yoksa ya da türü yanlışsa bildirim yok.
    for meta in (None, {}, {"progressToken": True}, {"progressToken": ["x"]}, "abc"):
        started.clear(), release.clear()
        live = Live()
        msg = call(1, "bulutbelge_scan", path=str(doc))
        msg["params"]["_meta"] = meta
        live.send(msg)
        assert started.wait(20)
        assert not any(t.name == "mcp-ilerleme" for t in threading.enumerate())
        release.set()
        assert [m.get("id") for m in live.finish()] == [1]


def test_all_queued_calls_are_answered_after_end_of_input(doc):
    allow(doc.parent)
    lines = session([INIT, INITIALIZED, *(call(i, "bulutbelge_scan", path=str(doc)) for i in range(2, 12)), PING])
    assert sorted(m["id"] for m in lines if m["id"] != "p") == list(range(1, 12))
    assert [m["id"] for m in lines if isinstance(m["id"], int)] == list(range(1, 12))
    assert sum(m["id"] == "p" for m in lines) == 1


def test_each_call_runs_in_its_own_caller_context(doc, slow_scan):
    """Ajan adı çağrı kuyruğa girerken belirlenir; ana iş parçacığının bağlamı değişmez."""
    allow(doc.parent)
    started, release = slow_scan
    before = journal.CALLER.get()
    n = len(log_lines())
    live = Live()
    second = json.loads(json.dumps(INIT))
    second["params"]["clientInfo"]["name"] = "Baska Arac"
    live.send(INIT, call(2, "bulutbelge_scan", path=str(doc)), call(3, "bulutbelge_folders"))
    assert started.wait(20)
    live.send(second, call(4, "bulutbelge_folders"), PING)
    while live.receive()["id"] != "p":
        pass
    release.set()
    assert [r["id"] for r in live.finish()] == [2, 3, 4]
    assert [r["agent"] for r in new_records(n)] == ["Claude-Code", "Claude-Code", "Baska-Arac"]
    assert journal.CALLER.get() == before


def test_worker_survives_unexpected_errors(monkeypatch):
    def broken(*_a, **_k):
        raise SystemExit(f"{AD} gizli")

    monkeypatch.setattr(ajan, "folders", broken)
    live = Live()
    live.send(call(1, "bulutbelge_folders"), call(2, "yok"), call(3, "bulutbelge_folders"))
    answers = live.finish()
    assert [(a["id"], a["error"]["code"]) for a in answers] == [(1, -32603), (2, -32602), (3, -32603)]
    assert AD not in json.dumps(answers, ensure_ascii=False)


def test_calls_do_not_run_after_the_client_closed_the_output(doc, slow_scan):
    """Yanıtı okuyacak kimse kalmadıysa kuyruktaki çağrılar çalıştırılmaz (kopya yazılmaz)."""
    allow(doc.parent, allow_write=True)
    started, release = slow_scan
    live = Live()

    def closed(_text):
        raise BrokenPipeError

    live.send(call(1, "bulutbelge_scan", path=str(doc)))
    assert started.wait(20)
    live.write = closed
    live.send(call(2, "bulutbelge_mask", path=str(doc)))
    release.set()
    assert live.finish() == []
    assert not list(doc.parent.glob("*_maskeli*"))


def test_unencodable_path_and_deep_json_do_not_stop_the_server():
    live = Live()
    live.inbox.put('{"jsonrpc":"2.0","id":1,"method":"x\\ud800"}\n')
    live.inbox.put("[" * 200000 + "\n")
    live.send(PING)
    assert [m["id"] for m in live.finish()] == [1, None, "p"]
