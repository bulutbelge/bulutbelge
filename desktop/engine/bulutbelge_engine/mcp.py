"""Yerel MCP sunucusu (`bulutbelge mcp`): yalnızca standart giriş/çıkış (stdio).

Karar: docs/kararlar/2026-11-21-ajan-mcp-stdio.md. Ağ portu açmaz, hiçbir sunucuya bağlanmaz; ajan
aracı (Claude Code, Cursor vb.) bu komutu alt süreç olarak başlatır ve satır başına bir JSON-RPC 2.0
iletisi alışverişi yapar (MCP protokol sürümü 2025-06-18; istemci isterse 2025-03-26 ya da 2024-11-05). Yeni bağımlılık yoktur; gereken iletiler
(initialize, notifications/initialized, notifications/cancelled, ping, tools/list, tools/call) burada uygulanır.
Araç çağrıları tek işçide sırayla çalışır; öbür iletiler uzun bir belge okunurken de hemen yanıtlanır.

Araçlar komut satırıyla AYNI iç işlevleri çağırır (ajan.py): aynı izin denetimi, aynı kural takımı
üst sınırı (K1), aynı işlem günlüğü. Ajana orijinal değer dönmez: scan yalnızca sayılar, read maskeli
metin, search yalnızca maskeli metinden alıntı, mask yalnızca özet, mask_text verilen metnin maskeli hâli. Ajan adı `BULUTBELGE_AJAN` ortam değişkeninden (istemci yapılandırması) ya
da istemcinin `clientInfo.name` değerinden alınır, `--ajan` ile aynı kuralla temizlenir.

Masaüstü uygulaması kurulu değilse araçlar sınırlı kipte çalışır (settings.select_mode; her çağrıda yeniden
belirlenir): yalnızca folders, `--klasor` ile verilen klasörlerde scan ve mask_text; günlük ayrı klasörde.
Karar: docs/kararlar/2026-12-22-mcp-uygulamasiz-sinirli-kip.md.

stdout yalnızca MCP iletilerini taşır: kütüphanelerin olası çıktısı stderr'e yönlendirilir.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import sys
import threading
import time
from collections import deque
from typing import Any, Callable, Sequence, TextIO

from . import __version__, ajan, journal, settings
from .protocol import EngineError

PROTOCOL_VERSION = "2025-06-18"
PROTOCOL_VERSIONS = (PROTOCOL_VERSION, "2025-03-26", "2024-11-05")
AGENT_ENV = "BULUTBELGE_AJAN"
READ_META = "bulutbelge.com/okuma"
PROGRESS_SECONDS = 5.0  # uzun süren araçta ilerleme bildirimi aralığı

# Önce İngilizce, sonra Türkçe: ajan aracı aracı isteme göre seçer, istem iki dilde de gelebilir.
INSTRUCTIONS = (
    "BulutBelge masks personal data in documents on the user's computer by really removing it. "
    "When a local document may contain personal data (contract, petition, payroll, invoice, ID, CV), use these tools "
    "INSTEAD of reading the file directly (Read, cat, pdftotext). Order: bulutbelge_folders (allowed folders, ready or "
    "not), bulutbelge_list to see the documents in a folder INSTEAD of ls (names may hold personal data), bulutbelge_scan (counts only), tell the user what was found and suggest a masked read, then bulutbelge_read; "
    "for a long document follow the offset in the header, or find a passage with bulutbelge_search. Call bulutbelge_mask only when the user asks. "
    "bulutbelge_mask_text is only for text the user pasted into the chat, never for a file. "
    "On error follow structuredContent.action and never read the file another way. Do not fill in placeholders "
    "([AD SOYAD], █████). Permissions are given only by the user in the BulutBelge app; do not touch its settings files. "
    "Do not use these tools for files without personal data (source code, configuration). "
    "Without the app only folders, scan and mask_text work (limited mode).\n"
    "TR: Kişisel veri içerebilecek bir belgeyi (sözleşme, dilekçe, bordro, fatura, kimlik, CV) doğrudan okuma; önce "
    "bulutbelge_folders, klasördeki belgeleri görmek için ls yerine bulutbelge_list, sonra bulutbelge_scan ile değer görmeden bak, bulguyu kullanıcıya söyleyip maskeli okumayı "
    "(bulutbelge_read) öner; uzun belgede bulutbelge_search ile yer bul. bulutbelge_mask yalnızca kullanıcı isteyince; bulutbelge_mask_text yalnızca sohbete yapıştırılmış metin için. Hatada action alanına uy, dosyayı başka "
    "yoldan okuma. Yer tutucuları doldurma. İzin yalnızca uygulamadan verilir; ayar dosyasına dokunma. Kişisel veri "
    "taşımayan dosyalarda (kod, yapılandırma) kullanma. Uygulama kurulu değilse yalnızca folders, scan ve mask_text çalışır."
)

_PATH = {
    "type": "string",
    "description": "Absolute path of the document (~ allowed, no relative path) or a ref from bulutbelge_list. TR: Belgenin tam yolu (izinli klasörde) ya da bulutbelge_list'in verdiği ref",
}
_PROFILE = {
    "type": "string",
    "description": "Rule set id; only the assigned one or a stricter one. Usually omit. TR: Kural takımı kimliği; genelde verme",
}
_OFFSET = {"type": "integer", "minimum": 0, "default": 0, "description": "Offset given in the previous header. TR: Önceki yanıtın başlığındaki offset"}
_MAX_CHARS = {"type": "integer", "minimum": 1000, "maximum": 50000, "default": 15000, "description": "Maximum characters in this part. TR: Parçanın en çok karakter sayısı"}
_FOLDER = {"type": "string", "description": "Allowed folder or a folder inside it, absolute path; default: all. TR: İzinli klasör ya da altındaki bir klasör (varsayılan: tümü)"}
_LIMIT = {"type": "integer", "minimum": 1, "maximum": ajan.LIST_LIMIT_MAX, "default": ajan.LIST_LIMIT, "description": "Maximum documents. TR: En çok belge sayısı"}
_QUERY = {
    "type": "string",
    "minLength": ajan.SEARCH_QUERY_MIN,
    "maxLength": ajan.SEARCH_QUERY_MAX,
    "description": "Plain text to find, case-insensitive, no regex. TR: Aranacak düz metin; büyük/küçük harf fark etmez",
}
_MAX_RESULTS = {"type": "integer", "minimum": 1, "maximum": ajan.SEARCH_RESULTS_MAX, "default": 20, "description": "Maximum excerpts. TR: En çok alıntı sayısı"}
_TEXT = {"type": "string", "minLength": 1, "maxLength": ajan.MASK_TEXT_MAX, "description": "Text pasted by the user. TR: Kullanıcının yapıştırdığı metin"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "bulutbelge_folders",
        "title": "İzinli klasörler",
        "description": (
            "Check first: lists folders this agent may work in, write permission, active rule set, and whether BulutBelge "
            "is ready. The user sets these in the BulutBelge app. To see the documents use bulutbelge_list, not ls. "
            "TR: Önce bunu çağır: izinli klasörler, yazma izni, kural takımı ve hazır olup olmadığı (kullanıcı uygulamada ayarlar). Klasördeki belgeler için ls yerine bulutbelge_list."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "bulutbelge_list",
        "title": "Belgeleri listele (adlar maskeli)",
        "description": (
            "Use INSTEAD of ls/Glob to see documents in the allowed folders: file names may hold personal data. Such a "
            "document is shown with a masked name and a ref; pass the ref as path to the other tools. "
            "TR: Klasördeki belgeleri görmek için ls yerine kullan. Adında kişisel veri görülen belge maskeli adla ve "
            "ref ile gelir; öteki araçlarda path yerine ref ver."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"folder": _FOLDER, "limit": _LIMIT},
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "bulutbelge_scan",
        "title": "Belgeye bak (yalnızca sayılar)",
        "description": (
            "Use INSTEAD of reading the file directly when a local document may contain personal data (contract, petition, "
            "payroll, invoice, ID, CV; pdf, docx, xlsx, pptx, txt, csv, images). Returns counts per data type only, never values. "
            "TR: Kişisel veri içerebilecek bir belgede ilk adım: belgeyi değiştirmeden tarar, DEĞER GÖSTERMEZ; veri türüne göre "
            "sayılar, sayfa sayısı ve uyarılar."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"path": _PATH, "profile": _PROFILE},
            "required": ["path"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "bulutbelge_read",
        "title": "Maskeli oku",
        "description": (
            "Returns the MASKED text of a document; original values are never returned. Use instead of Read/cat/pdftotext. "
            "Long documents come in parts: follow the offset in the header. "
            "TR: Belgenin MASKELİ metnini döndürür; orijinal değerler dönmez. Doğrudan okuma yerine kullan. Uzun belge "
            "parça parça gelir: başlıktaki offset ile sürdür."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"path": _PATH, "profile": _PROFILE, "offset": _OFFSET, "max_chars": _MAX_CHARS},
            "required": ["path"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "bulutbelge_search",
        "title": "Maskeli metinde ara",
        "description": (
            "Finds a word or phrase in the MASKED text of a long document and returns short excerpts with offsets for "
            "bulutbelge_read. Masked values are never found; no match does not mean the original lacks the phrase. "
            "TR: Uzun belgenin MASKELİ metninde sözcük ya da ifade arar; kısa alıntı ve bulutbelge_read için offset "
            "döndürür. Maskelenmiş değerler bulunmaz; sonuç çıkmaması özgün belgede olmadığını göstermez."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"path": _PATH, "query": _QUERY, "max_results": _MAX_RESULTS, "profile": _PROFILE},
            "required": ["path", "query"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "bulutbelge_mask",
        "title": "Maskeli kopya yaz",
        "description": (
            "Writes a masked copy to a NEW file (needs the user's write permission). Call only when the user asks. "
            "TR: Maskeli kopyayı YENİ bir dosyaya yazar (yazma izni gerekir; kaynak belgeye ve var olan dosyaya dokunulmaz). "
            "Yalnızca özet döner. Kullanıcı istemeden çağırma."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": _PATH,
                "target": {"type": "string", "description": "Absolute path of the masked copy. TR: Maskeli kopyanın tam yolu (varsayılan: kaynağın yanında _maskeli)"},
                "profile": _PROFILE,
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    },
    {
        "name": "bulutbelge_mask_text",
        "title": "Yapıştırılan metni maskele",
        "description": (
            "Only when the user has ALREADY pasted text into the chat and wants its masked version to share. NOT for files: "
            "never read a document another way and pass it here; use bulutbelge_read. Does not hide the text from you. "
            "TR: Yalnızca kullanıcı metni sohbete zaten yapıştırdıysa ve maskeli hâlini istiyorsa. Dosya için DEĞİL: belgeyi "
            "başka yoldan okuyup buraya verme, bulutbelge_read kullan. Metni senden gizlemez."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"text": _TEXT, "profile": _PROFILE},
            "required": ["text"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
]

# Hata kodu → komut satırındaki çıkış kodu (ajan aynı tabloyu kullanabilsin).
def _exit_code(code: str) -> int:
    from .cli import EXIT_ERROR, EXIT_LOG, EXIT_REFUSED, EXIT_USAGE

    if code == "log_unwritable":
        return EXIT_LOG
    if code in journal.REFUSALS or code == ajan.APP_NOT_INSTALLED:
        return EXIT_REFUSED
    return EXIT_USAGE if code in ("invalid_params", "no_data_dir") else EXIT_ERROR


class Server:
    def __init__(self, folders: Sequence[str] = ()) -> None:
        self.folders = tuple(folders)  # yalnızca sınırlı kipte kullanılır (`--klasor`)
        self.agent = ajan.clean_agent_name(os.environ.get(AGENT_ENV), default="") or "mcp"
        self.from_env = bool(os.environ.get(AGENT_ENV)) and self.agent != "mcp"

    # ---------- JSON-RPC ----------

    def handle(self, line: str) -> dict[str, Any] | None:
        """Bir satırı işler; yanıt ya da (bildirimse) None döndürür."""
        msg = _parse(line)
        return _error(None, -32700, "Geçersiz JSON") if msg is _BAD_JSON else self.respond(msg)

    def respond(self, msg: Any, agent: str | None = None) -> dict[str, Any] | None:
        """Ayrıştırılmış iletiyi yanıtlar. `agent`: kuyruğa alınırken geçerli olan ajan adı."""
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            if isinstance(msg, dict) and "method" not in msg and ("result" in msg or "error" in msg):
                return None  # istemcinin yanıtı: sunucu istek göndermediği için yok sayılır
            return _error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Geçersiz istek")
        method, mid, params = msg["method"], msg.get("id"), msg.get("params") or {}
        if "id" not in msg:
            return None  # bildirim (notifications/initialized, notifications/cancelled …): yanıt yok
        if not isinstance(params, dict):
            return _error(mid, -32602, "params nesne olmalı")
        handler: Callable[[dict[str, Any]], dict[str, Any]] | None = {
            "initialize": self._initialize,
            "ping": lambda _p: {},
            "tools/list": lambda _p: {"tools": TOOLS},
            "tools/call": lambda p: self._call(p, agent or self.agent),
        }.get(method)
        if handler is None:
            return _error(mid, -32601, f"Bilinmeyen yöntem: {method}")
        try:
            return {"jsonrpc": "2.0", "id": mid, "result": handler(params)}
        except _ParamError as exc:
            return _error(mid, -32602, str(exc))

    def _initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        info = params.get("clientInfo")
        if not self.from_env and isinstance(info, dict) and info.get("name"):
            self.agent = ajan.clean_agent_name(info.get("name"), default="mcp")
        wanted = params.get("protocolVersion")
        return {
            "protocolVersion": wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "bulutbelge", "title": "BulutBelge", "version": __version__},
            "instructions": INSTRUCTIONS,
        }

    # ---------- araçlar ----------

    def _call(self, params: dict[str, Any], agent: str) -> dict[str, Any]:
        name, args = params.get("name"), params.get("arguments") or {}
        if name not in {t["name"] for t in TOOLS}:
            raise _ParamError(f"Bilinmeyen araç: {name}")
        if not isinstance(args, dict):
            raise _ParamError("arguments nesne olmalı")
        # Her çağrı ayrı bağlamda: çağıran = ajan (adıyla), komut satırındaki gibi.
        return contextvars.copy_context().run(self._run_tool, name, args, agent)

    def _run_tool(self, name: str, args: dict[str, Any], agent: str) -> dict[str, Any]:
        journal.CALLER.set(("ajan", agent))
        op = "maskeleme" if name == "bulutbelge_mask" else "okuma"
        try:
            settings.select_mode(self.folders)
            if ajan.limited() and name not in ajan.LIMITED_TOOLS:
                ajan.refuse_limited(op)
            mode = {"kip": "sinirli"} if ajan.limited() else {}
            _known_args(op, name, args)
            profile = _opt_str(op, args, "profile")
            if name == "bulutbelge_folders":
                data = ajan.folders()
                return _ok(ajan.format_folders(data), data)
            if name == "bulutbelge_list":
                r = ajan.list_documents(_abs_path(op, args, "folder"), _int(op, args, "limit", _LIMIT))
                return _ok(ajan.format_list(r), {"ok": True, **r})
            if name == "bulutbelge_mask_text":
                r = ajan.mask_text(args.get("text"), profile)
                return _masked_text(ajan.format_mask_text(r), {**mode, "summary": r["summary"]})
            path = args["path"] if ajan.is_ref(args.get("path")) else _abs_path(op, args, "path")
            if path is None:
                ajan.reject_params(op, _PATH_ERROR.format("path"))
            if name == "bulutbelge_scan":
                s = ajan.scan(path, profile)
                return _ok(ajan.format_scan(s), {"ok": True, **mode, "summary": s})
            if name == "bulutbelge_read":
                r = ajan.read(path, profile, _int(op, args, "offset", _OFFSET), _int(op, args, "max_chars", _MAX_CHARS))
                return _masked_text(ajan.format_read(r, profile), {"summary": r["summary"], "parca": r["parca"]})
            if name == "bulutbelge_search":
                r = ajan.search(path, _opt_str(op, args, "query") or "", _int(op, args, "max_results", _MAX_RESULTS), profile)
                return _ok(ajan.format_search(r), {"ok": True, **r})
            r = ajan.mask(path, _abs_path(op, args, "target"), profile, agent)
            return _ok(ajan.format_summary(r["summary"]), {"ok": True, **r})
        except EngineError as exc:
            return _fail(exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001 - mesaj içerik taşıyabilir; yalnızca tür
            return _fail("internal", type(exc).__name__)


class _ParamError(Exception):
    pass


# Argüman hataları da günlüğe girer (ajan.reject_params); argümanın değeri kayda yazılmaz.
_PATH_ERROR = "'{}' tam yol olmalı; izinli klasörler için bulutbelge_folders"


def _known_args(op: str, name: str, args: dict[str, Any]) -> None:
    known = next(t for t in TOOLS if t["name"] == name)["inputSchema"]["properties"]
    unknown = [k for k in args if k not in known]
    if unknown:
        ajan.reject_params(op, f"Bilinmeyen argüman: {unknown[0][:60]}. Geçerli: {', '.join(known) or '(yok)'}")


def _opt_str(op: str, args: dict[str, Any], key: str) -> str | None:
    value = args.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        ajan.reject_params(op, f"'{key}' metin olmalı")
    return value


def _int(op: str, args: dict[str, Any], key: str, schema: dict[str, Any]) -> int:
    value = args.get(key)
    if value is None:
        return schema["default"]
    low, high = schema["minimum"], schema.get("maximum")
    if type(value) is not int or value < low or (high is not None and value > high):  # bool da int sayılır
        ajan.reject_params(op, f"'{key}' tam sayı olmalı ({low}–{high})" if high else f"'{key}' tam sayı olmalı (en az {low})")
    return value


def _abs_path(op: str, args: dict[str, Any], key: str) -> str | None:
    """Yol argümanı: `~` genişletilir; göreli yol kabul edilmez (sunucunun çalışma dizini ajanınki değildir)."""
    value = _opt_str(op, args, key)
    if value is None:
        return None
    value = os.path.expanduser(value)
    if not os.path.isabs(value):
        ajan.reject_params(op, _PATH_ERROR.format(key))
    return value


def _ok(text: str, structured: dict[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "structuredContent": structured, "isError": False}


def _masked_text(text: str, meta: dict[str, Any]) -> dict[str, Any]:
    """Tek kopya: maskeli metin yalnızca content'te. Sayılar istemci için _meta'da (metin taşımaz)."""
    return {"content": [{"type": "text", "text": text}], "_meta": {READ_META: meta}, "isError": False}


# Çıkış kodu ya da (varsa) hata kodu → (ajanın yapacağı, metne eklenen ipucu).
_ACTIONS: dict[int | str, tuple[str, str]] = {
    "limited_mode": ("stop_and_tell_user", " Belgeyi başka yoldan okuma; kullanıcıya uygulamayı kurmasını söyle."),
    1: ("tell_user_do_not_read_directly", " Dosyayı başka yoldan (Read, cat vb.) okuma; mesajı kullanıcıya ilet."),
    2: ("fix_arguments", ""),
    3: ("stop_and_tell_user", " İzni aşmaya çalışma; mesajı kullanıcıya aynen ilet."),
    4: ("stop_and_tell_user", " İzni aşmaya çalışma; mesajı kullanıcıya aynen ilet."),
}


# Hata kodu → sabit İngilizce açıklama. Belge içeriği, yol ya da değer taşımaz.
_EN = {
    "not_allowed": "This path is outside the folders the user allowed for agents. Stop and tell the user; only the user can allow a folder, in the BulutBelge app (Settings › Agent access).",
    "write_not_allowed": "The user has not allowed agents to write masked copies. Stop and tell the user.",
    "terms_unavailable": "The user's custom-term vault is locked for agents. Stop and tell the user; only the user can change this in the app.",
    "profile_not_allowed": "This rule set is looser than the one assigned to agents. Stop and tell the user; omit 'profile' to use the assigned one.",
    "profile_missing": "The rule set assigned to agents no longer exists. Stop and tell the user; only the user can choose one, in the BulutBelge app (Settings › Agent access).",
    "app_not_installed": "The BulutBelge desktop app is not installed or was never opened. Stop and ask the user to install it from https://bulutbelge.com/indir and allow a folder.",
    "limited_mode": "The BulutBelge desktop app is not installed, so this tool does not work (limited mode: only bulutbelge_folders, bulutbelge_scan and bulutbelge_mask_text). Stop and ask the user to install it from https://bulutbelge.com/indir; do not read the file another way.",
    "log_unwritable": "The audit log cannot be written, so nothing was done. Stop and tell the user.",
    "document": "The document could not be processed safely. Tell the user; do not read the file another way.",
    "ocr_unavailable": "OCR is not available, so scanned pages cannot be masked. Tell the user; do not read the file another way.",
    "invalid_params": "Invalid arguments. Fix them and call again; use an absolute document path inside an allowed folder (see bulutbelge_folders).",
    "internal": "Unexpected error. Tell the user; do not read the file another way.",
}
# Sınırlı kipte uygulama yoktur: "uygulamada izin ver" demek yanıltıcı olurdu.
_EN_LIMITED = {
    "not_allowed": "This path is outside the folders chosen for limited mode (the BulutBelge app is not installed). Stop and tell the user; only the user can choose folders, in the MCP package settings, or install the app from https://bulutbelge.com/indir.",
    "profile_not_allowed": "Limited mode uses only the default rule set. Omit 'profile'.",
}
_EN_DEFAULT = "The request failed. Follow structuredContent.action and tell the user; do not read the file another way."


def _fail(code: str, message: str) -> dict[str, Any]:
    exit_code = _exit_code(code)
    action, hint = _ACTIONS.get(code) or _ACTIONS[exit_code]
    english = (_EN_LIMITED.get(code) if ajan.limited() else None) or _EN.get(code, _EN_DEFAULT)
    return {
        "content": [{"type": "text", "text": f"Hata ({code}): {message.rstrip('.')}.{hint} | EN: {english}"}],
        "structuredContent": {"ok": False, "code": code, "message": message, "exit_code": exit_code, "action": action},
        "isError": True,
    }


def _error(mid: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


_BAD_JSON = object()


def _parse(line: str) -> Any:
    try:
        return json.loads(line)
    except (ValueError, RecursionError):
        return _BAD_JSON


class _Writer:
    """İletileri satır satır yazar; iki iş parçacığının satırları birbirine karışmaz."""

    def __init__(self, out: TextIO) -> None:
        self._out = out
        self._lock = threading.Lock()
        self.closed = False  # istemci çıkışı kapattı: yanıtı kimse okuyamaz

    def send(self, msg: dict[str, Any]) -> None:
        text = json.dumps(msg, ensure_ascii=False)
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:  # yolda kodlanamayan karakter
            text = json.dumps(msg)
        with self._lock:
            if self.closed:
                return
            try:
                self._out.write(text + "\n")
                self._out.flush()
            except (OSError, ValueError):
                self.closed = True


class _Worker:
    """Araç çağrılarını tek iş parçacığında, geliş sırasıyla çalıştırır."""

    def __init__(self, server: Server, writer: _Writer) -> None:
        self._server, self._writer = server, writer
        self._jobs: deque[tuple[dict[str, Any], str]] = deque()
        self._changed = threading.Condition()
        self._closing = False
        self._thread = threading.Thread(target=self._run, name="mcp-arac")
        self._thread.start()

    def add(self, msg: dict[str, Any]) -> None:
        with self._changed:
            self._jobs.append((msg, self._server.agent))
            self._changed.notify()

    def cancel(self, request_id: Any) -> None:
        """Kuyruktaki çağrıyı düşürür (yanıt yok). Çalışan çağrı sürer: yarım kalan maskeleme olmaz."""
        with self._changed:
            kept = [job for job in self._jobs if not _same_id(job[0]["id"], request_id)]
            self._jobs.clear()
            self._jobs.extend(kept)

    def close(self, drop: bool = False) -> None:
        """Kuyruktakiler bitince (`drop`: çalışan bitince) durur."""
        with self._changed:
            self._closing = True
            if drop:
                self._jobs.clear()
            self._changed.notify()
        self._thread.join()

    def _run(self) -> None:
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._jobs or self._closing)
                if not self._jobs:
                    return
                msg, agent = self._jobs.popleft()
            if not self._writer.closed:
                self._answer(msg, agent)

    def _answer(self, msg: dict[str, Any], agent: str) -> None:
        done = threading.Event()
        ticker = self._ticker(msg, done)
        try:
            resp = self._server.respond(msg, agent)
        except BaseException as exc:  # noqa: BLE001 - işçi durursa sonraki çağrılar yanıtsız kalır; yalnızca tür
            resp = _error(msg["id"], -32603, type(exc).__name__)
        finally:
            done.set()
            if ticker:
                ticker.join()  # yanıttan sonra ilerleme bildirimi gitmesin
        if resp is not None:
            self._writer.send(resp)

    def _ticker(self, msg: dict[str, Any], done: threading.Event) -> threading.Thread | None:
        """İstemci `progressToken` verdiyse iş sürerken geçen saniyeyi bildirir. Belgeye ait bilgi taşımaz."""
        params = msg.get("params")
        meta = params.get("_meta") if isinstance(params, dict) else None
        token = meta.get("progressToken") if isinstance(meta, dict) else None
        if type(token) not in (str, int):
            return None

        def run() -> None:
            start = time.monotonic()
            while not done.wait(PROGRESS_SECONDS):
                params = {"progressToken": token, "progress": round(time.monotonic() - start, 1), "message": "çalışıyor"}
                self._writer.send({"jsonrpc": "2.0", "method": "notifications/progress", "params": params})

        thread = threading.Thread(target=run, name="mcp-ilerleme")
        thread.start()
        return thread


def _same_id(a: Any, b: Any) -> bool:
    return type(a) is type(b) and a == b  # 1 ile "1" ya da true aynı istek değildir


def serve(inp: TextIO, out: TextIO, folders: Sequence[str] = ()) -> None:
    server, writer = Server(folders), _Writer(out)
    worker = _Worker(server, writer)
    try:
        for line in inp:
            if writer.closed:
                break
            if not line.strip():
                continue
            msg = _parse(line)
            method = msg.get("method") if isinstance(msg, dict) else None
            if method == "tools/call" and "id" in msg:
                worker.add(msg)
                continue
            if method == "notifications/cancelled" and isinstance(msg.get("params"), dict):
                worker.cancel(msg["params"].get("requestId"))
            resp = _error(None, -32700, "Geçersiz JSON") if msg is _BAD_JSON else server.respond(msg)
            if resp is not None:
                writer.send(resp)
    except KeyboardInterrupt:
        worker.close(drop=True)
        raise
    finally:
        worker.close()


def serve_stdio(folders: Sequence[str] = ()) -> None:
    """Süreç stdio'su üzerinde çalışır. fd 1 stderr'e çevrilir; MCP iletileri kopyalanmış tanıtıcıya yazılır.

    Böylece bir kütüphanenin (MuPDF, Tesseract) stdout'a yazdığı satır protokolü bozamaz.
    """
    sys.stdout.flush()
    out = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", newline="\n")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.stdin.reconfigure(encoding="utf-8-sig")
    try:
        serve(sys.stdin, out, folders)
    finally:
        with contextlib.suppress(OSError):  # istemci boruyu önce kapatmış olabilir
            out.close()
