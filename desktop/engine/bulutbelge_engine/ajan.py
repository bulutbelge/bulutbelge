"""Ajan işlemleri: komut satırı (cli.py) ve yerel MCP sunucusu (mcp.py) aynı iç işlevleri kullanır.

Her işlev aynı izin denetimini (izinli klasör, yazma izni, kasa koşulu), aynı kural takımı üst sınırını
(K1) ve aynı işlem günlüğünü uygular. Çağıran (ajan adı) `journal.CALLER` ile verilir; çağıran tarafından
ayarlanmalıdır. Ajana hiçbir zaman orijinal değer dönmez: `scan` yalnızca sayılar, `read` maskeli metin,
`mask` yalnızca özet döndürür. Hatalar EngineError olarak yükselir (reddedilenler günlüğe yazılmış olarak).

Ayar klasörü (`BULUTBELGE_DATA_DIR`) çağırmadan önce ayarlanmış olmalıdır.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Callable, Iterator
from functools import wraps
from pathlib import Path
from typing import Any, NoReturn

from bulutbelge_core.documents import SUPPORTED_EXTS, kind_of
from bulutbelge_core.dosya_adi import mask_log_text, scrub_name, suggest_masked_name
from bulutbelge_core.ocr import ocr_available
from bulutbelge_core.ozel_nitelikli import scan_special, special_warnings
from bulutbelge_core.paste import mask_paste
from bulutbelge_core.pdf import count_types
from bulutbelge_core.rules import BLACKOUT, DATA_TYPES, LABEL, Rules

from . import __version__, commands, journal, settings
from .protocol import EngineError

# Ajan adı işlem günlüğüne ve CSV dışa aktarımına girer: güvenli karakter kümesi (F15).
AGENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
AGENT_NAME_MAX = 60


def valid_agent_name(name: str) -> bool:
    return bool(AGENT_NAME.fullmatch(name))


def clean_agent_name(raw: Any, default: str = "ajan") -> str:
    """Dışarıdan gelen adı (ör. MCP istemcisinin `clientInfo.name`) aynı kurala uydurur.

    İzin verilmeyen karakterler tireye çevrilir, baştaki işaretler atılır, uzunluk sınırlanır.
    Geriye bir şey kalmazsa `default`.
    """
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", str(raw or "")).lstrip("._-")[:AGENT_NAME_MAX].rstrip("-")
    return text if valid_agent_name(text) else default


# Masaüstü uygulaması kurulu değil (ya da hiç açılmamış): ayar klasörü yok. Ajan komutu (CLI, MCP ve MCPB
# paketi içinden çalışan motor) uygulamanın ayarlarıyla çalışır; klasörü kendisi kurmaz, izin uydurmaz. MCP sunucusu
# uygulama yokken sınırlı kiptedir (settings.select_mode); komutlar bu hatayı vermeyi sürdürür.
APP_NOT_INSTALLED = "app_not_installed"
APP_NOT_INSTALLED_MESSAGE = (
    "BulutBelge masaüstü uygulaması bu bilgisayarda kurulu değil ya da hiç açılmamış (uygulamanın ayar klasörü "
    "yok). Ajan erişimi uygulamanın ayarlarıyla (izinli klasörler, kural takımları, işlem günlüğü) çalışır: "
    "uygulamayı https://bulutbelge.com/indir adresinden kurun, bir kez açın ve Ayarlar › Ajan erişimi "
    "bölümünden klasör izni verin."
)


# Sınırlı kipte çalışan araçlar; listede olmayan her araç reddedilir.
LIMITED_TOOLS = ("bulutbelge_folders", "bulutbelge_scan", "bulutbelge_mask_text")
LIMITED_MESSAGE = (
    "BulutBelge masaüstü uygulaması kurulu değil; bu araç sınırlı kipte çalışmaz. Çalışan araçlar: "
    f"{', '.join(LIMITED_TOOLS)}. Tam kullanım için uygulamayı https://bulutbelge.com/indir adresinden kurun, bir kez "
    "açın ve Ayarlar › Ajan erişimi bölümünden klasör izni verin."
)
# Sınırlı kipteki her başarılı yanıtta geçer.
LIMITED_NOTE = (
    "Sınırlı kip: BulutBelge uygulaması kurulu değil; varsayılan kural takımı uygulanır, özel ifadeler yoktur. Tam "
    "kullanım: https://bulutbelge.com/indir EN: Limited mode: the BulutBelge app is not installed; default rule set only, "
    "no custom terms."
)


def limited() -> bool:
    return settings.LIMITED.get() is not None


def refuse_limited(op: str) -> NoReturn:
    """Sınırlı kipte çalışmayan araç: argümanlarına bakılmadan reddedilir, ret günlüğe girer."""
    journal.refuse(op, "limited_mode", LIMITED_MESSAGE)


def _no_folder_message() -> str:
    limited_mode = settings.LIMITED.get()
    if limited_mode is None:
        return "Ajan için izinli klasör yok. BulutBelge › Ayarlar › Ajan erişimi bölümünden ekleyin."
    invalid = f" ({limited_mode.invalid} klasör geçersiz sayıldı)" if limited_mode.invalid else ""
    return (
        f"Sınırlı kipte taranabilecek klasör seçilmemiş{invalid}. Kullanıcı MCP paketinin ayarından klasör seçer (elle "
        "eklenen sunucuda --klasor) ya da BulutBelge uygulamasını https://bulutbelge.com/indir adresinden kurar."
    )


def require_app() -> None:
    """Ayar klasörü yoksa (uygulama kurulu değil) dur. Klasör oluşturulmaz; işlem günlüğüne yazılamaz."""
    if limited():
        return
    raw = os.environ.get("BULUTBELGE_DATA_DIR")
    if not raw or not Path(raw).is_dir():
        raise EngineError(APP_NOT_INSTALLED, APP_NOT_INSTALLED_MESSAGE)


def label(type_key: str) -> str:
    return DATA_TYPES[type_key].label if type_key in DATA_TYPES else type_key


def _name_rules() -> Rules:
    """Dosya adı kuralları: varsayılan türler, ama kısmi yöntem yok (son 4 hane, yıl vb. ajana görünmesin)."""
    rules = Rules.default()
    for rule in rules.types.values():
        if rule.method not in (BLACKOUT, LABEL):
            rule.method = LABEL
    return rules


_NAME_RULES = _name_rules()


def mask_name(name: str) -> str:
    """Dosya ya da klasör adının ajana gösterilebilecek hâli; kişisel veri görülmezse ad aynen döner.

    Günlükteki ad temizliğinden (`mask_log_text`) sıkıdır: ayrışık Unicode (macOS) birleştirilir, alt çizgiye
    yapışık değerler de aranır, değerin hiçbir parçası açık kalmaz.
    """
    plain = unicodedata.normalize("NFC", name)
    masked = mask_log_text(plain, _NAME_RULES, filename=True)
    spaced = masked.replace("_", " ")
    again = mask_log_text(spaced, _NAME_RULES, filename=True)
    if again != spaced:
        masked = again
    return name if masked == plain else masked or "belge"


def _name_has_other_data(source: str) -> bool:
    """Kişi adı çıkarıldıktan sonra dosya adında hâlâ kişisel veri (kimlik no, telefon, e-posta…) görülüyor mu."""
    rest = scrub_name(Path(source).name)
    return any(mask_name(part) != part for part in (rest, Path(rest).stem))


def _copy_target(source: str) -> str:
    """Hedef verilmediğinde kopyanın yolu: kaynağın yanında, adında kaynağın adındaki kişisel veri olmadan."""
    from bulutbelge_core.pdf import default_target, unique_path

    src = Path(source)
    if _name_has_other_data(source):
        return str(unique_path(src.with_name(f"belge_maskeli{src.suffix}")))
    # "Ayşe Yılmaz dilekçe" -> "kisi dilekçe_maskeli"
    return suggest_masked_name(source) or default_target(source)


def reject_params(op: str, message: str) -> NoReturn:
    """Geçersiz argüman (yol yok, göreli yol, bilinmeyen argüman): günlüğe "hata" olarak girer, işlem yapılmaz."""
    require_app()
    journal.fail(op, "invalid_params", message)


def folders() -> dict[str, Any]:
    """İzinli klasörler, yazma izni ve ajanın çalışmaya hazır olup olmadığı; günlüğe "okuma" olarak girer."""
    require_app()

    def do_folders() -> dict[str, Any]:
        cfg = settings.load_agent()
        try:
            profile = settings.agent_profile(None, cfg)[0]["name"]
        except EngineError:
            profile = None  # atanan takım silinmiş
        reason = None
        if not any(os.path.isdir(f) for f in cfg["folders"]):
            reason = "no_folders"
        elif _terms_blocked(cfg):
            reason = "terms_unavailable"
        elif profile is None:
            reason = "profile_missing"
        extra: dict[str, Any] = {}
        if limited():
            reason = "limited_mode"  # tam erişim yok; çalışan araçlar ayrıca sayılır
            extra = {
                "kip": "sinirli",
                "gecersiz_klasor": settings.LIMITED.get().invalid,
                "calisan_araclar": [t for t in LIMITED_TOOLS if cfg["folders"] or t != "bulutbelge_scan"],
            }
        return {
            **extra,
            "folders": cfg["folders"],
            "allow_write": cfg["allow_write"],
            "kural_takimi": profile,
            "hazir": reason is None,
            "neden": reason,
            "ocr": ocr_available(),
            "surum": __version__,
            "uzantilar": sorted(e.lstrip(".") for e in SUPPORTED_EXTS),
        }

    return journal.run(
        "okuma",
        do_folders,
        source="(izinli klasörler)",
        profile=None,
        hash_source=False,
        counts_of=lambda r: {"klasor": len(r["folders"])},
    )


_NOT_READY = {
    "no_folders": "izinli klasör yok ya da bulunamıyor; kullanıcı BulutBelge › Ayarlar › Ajan erişimi bölümünden ekler",
    "terms_unavailable": "özel ifade kasası var; kullanıcı Ayarlar › Ajan erişimi bölümünden kasasız çalışmaya izin verir",
    "profile_missing": "ajan için atanan kural takımı bulunamadı; kullanıcı Ayarlar › Ajan erişimi bölümünden seçer",
    "limited_mode": "uygulama kurulu değil; belge okunamaz ve maskeli kopya yazılamaz, ama aşağıdaki araçlar çalışır",
}


def format_folders(info: dict[str, Any]) -> str:
    """folders yanıtının insan okunur hâli (CLI ve MCP aynı metni verir)."""
    lines = ["İzinli klasörler:", *([f"  {f}" for f in info["folders"]] or ["  (yok)"])]
    lines += [
        f"Maskeli kopya yazma izni: {'var' if info['allow_write'] else 'yok'}",
        f"Kural takımı: {info['kural_takimi'] or '(bulunamadı)'}",
        "Hazır: evet" if info["hazir"] else f"Hazır: hayır ({info['neden']}): {_NOT_READY[info['neden']]}",
        f"OCR: {'var' if info['ocr'] else 'yok'}",
        f"Sürüm: {info['surum']}",
        f"Desteklenen uzantılar: {', '.join(info['uzantilar'])}",
    ]
    if info.get("kip"):
        lines.append(f"Çalışan araçlar: {', '.join(info['calisan_araclar'])}")
        if info["gecersiz_klasor"]:
            lines.append(
                f"Geçersiz sayılan klasör: {info['gecersiz_klasor']} (tam yol ve var olan bir klasör olmalı; sürücü kökü, "
                "kullanıcı klasörünün tamamı ve ayar klasörü olamaz)"
            )
        if not info["folders"]:
            lines.append(_no_folder_message())
        lines.append(LIMITED_NOTE)
    return "\n".join(lines) + "\n"


# Adında kişisel veri görülen belge ajana adıyla değil başvuruyla (`ref`) verilir. Tablo yalnızca bellekte; tuz
# süreç başına rastgele: başvurudan yola dönülemez, başka süreçte geçmez. Başvuru yalnızca adı gizler, izin vermez.
REF_PREFIX = "bbref-"
_REF_SALT = secrets.token_bytes(16)
_REFS: OrderedDict[str, str] = OrderedDict()
_REFS_MAX = 5000


def is_ref(path: Any) -> bool:
    return isinstance(path, str) and path.startswith(REF_PREFIX)


def _new_ref(path: str) -> str:
    ref = REF_PREFIX + hashlib.sha256(_REF_SALT + os.fsencode(path)).hexdigest()[:16]
    _REFS[ref] = path
    _REFS.move_to_end(ref)
    while len(_REFS) > _REFS_MAX:
        _REFS.popitem(last=False)
    return ref


def _hider(path: str) -> Callable[[Any], Any]:
    """Yanıttaki bütün metinlerde yolu ve kişisel veri taşıyan klasör/dosya adlarını maskeli hâliyle değiştirir."""
    swaps, hidden = {}, []
    for part in Path(path).parts:
        shown = part if part == Path(path).anchor else mask_name(part)
        hidden.append(shown)
        if shown != part:
            stem = Path(part).stem
            for form in ("NFC", "NFD"):
                swaps[unicodedata.normalize(form, part)] = shown
                swaps[unicodedata.normalize(form, stem)] = Path(shown).stem
            swaps[part], swaps[stem] = shown, Path(shown).stem
    swaps[path] = str(Path(*hidden))
    order = sorted(swaps, key=len, reverse=True)

    def hide(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: hide(v) for k, v in value.items()}
        if isinstance(value, list):
            return [hide(v) for v in value]
        if isinstance(value, str):
            for real in order:
                value = value.replace(real, swaps[real])
        return value

    return hide


def _accepts_ref(op: str) -> Callable[[Callable[..., dict[str, Any]]], Callable[..., dict[str, Any]]]:
    """`path` yerine başvuru gelirse yolu bulur, işlevi aynen çalıştırır (izin denetimi ve günlük orada), gerçek adı
    sonuçtan ve hata iletisinden çıkarır."""

    def decorate(fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
        @wraps(fn)
        def wrapper(path: str, *args: Any, **kw: Any) -> dict[str, Any]:
            if not is_ref(path):
                return fn(path, *args, **kw)
            real = _REFS.get(path)
            if real is None:
                reject_params(op, "Başvuru bilinmiyor ya da sunucu yeniden başladı; bulutbelge_list'i yeniden çağır")
            hide = _hider(real)
            try:
                result = fn(real, *args, **kw)
            except EngineError as exc:
                raise EngineError(exc.code, hide(exc.message)) from None
            info = result.get("summary", result)
            target = info.get("hedef")
            result = hide(result)
            info = result.get("summary", result)
            info["ref"] = path
            if target:
                info["hedef_ref"] = _new_ref(target)
            return result

        return wrapper

    return decorate


LIST_LIMIT, LIST_LIMIT_MAX = 200, 500
_LIST_DEPTH = 4
LIST_NOTE = (
    "Adında kişisel veri görülen belgeler ref ile açılır (path yerine ref verilir). Ad maskeleme %100 değildir. "
    f"En çok {_LIST_DEPTH} klasör düzeyi listelenir."
)


def _walk_documents(root: str) -> Iterator[str]:
    """Klasördeki desteklenen belgeler, sıralı. Gizli dosyalar, Office geçici dosyaları ve sembolik bağlar atlanır."""
    for current, dirs, files in os.walk(root, followlinks=False):
        depth = len(Path(current).relative_to(root).parts)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".")) if depth < _LIST_DEPTH - 1 else []
        for name in sorted(files):
            path = os.path.join(current, name)
            if not name.startswith((".", "~$")) and Path(name).suffix.lower() in SUPPORTED_EXTS and not os.path.islink(path):
                yield path


def _list_entry(root: str, path: str) -> dict[str, Any] | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    parts = Path(path).relative_to(root).parts
    shown = [mask_name(p) for p in parts]
    entry: dict[str, Any] = {"ad": "/".join(shown)}
    if shown == list(parts):
        entry["path"] = path
    else:
        entry |= {"ref": _new_ref(path), "ad_maskeli": True}
    return entry | {"tur": kind_of(path), "boyut": st.st_size, "degisme": time.strftime("%Y-%m-%d", time.localtime(st.st_mtime))}


def list_documents(folder: str | None = None, limit: int = LIST_LIMIT) -> dict[str, Any]:
    """İzinli klasörlerdeki (ya da birinin altındaki) belgeler; adında kişisel veri görülenin yolu verilmez."""
    require_app()
    cfg = settings.load_agent()
    folders_ = cfg["folders"]
    source = str(Path(folder).absolute()) if folder else "(izinli klasörler)"
    if not folders_:
        journal.refuse("okuma", "not_allowed", "Ajan için izinli klasör yok. BulutBelge › Ayarlar › Ajan erişimi bölümünden ekleyin.", source=source)
    if folder and not (settings.agent_allows(source, folders_) or _is_allowed_root(source, folders_)):
        journal.refuse("okuma", "not_allowed", "Klasör izinli klasörlerin dışında", source=source)
    if _terms_blocked(cfg):
        journal.refuse("okuma", "terms_unavailable", _TERMS_MESSAGE, source=source)
    if folder and not os.path.isdir(source):
        journal.fail("okuma", "invalid_params", "Klasör bulunamadı", source=source)

    def do_list() -> dict[str, Any]:
        found, seen = [], set()
        for root in [source] if folder else folders_:
            entries: list[dict[str, Any]] = []
            cut = False
            for path in _walk_documents(root):
                if path in seen or not settings.agent_allows(path, folders_):
                    continue
                if len(seen) >= limit:
                    cut = True
                    break
                entry = _list_entry(root, path)
                if entry:
                    seen.add(path)
                    entries.append(entry)
            # Gerçek ada göre sıra, gizlenen adın alfabedeki yerini ele verirdi: görünen ada göre sırala.
            entries.sort(key=lambda b: (b["ad"], b.get("ref", "")))
            found.append({"klasor": root, "belgeler": entries, "kesildi": cut})
        return {"klasorler": found, "not": LIST_NOTE}

    return journal.run(
        "okuma",
        do_list,
        source=source,
        profile=None,
        hash_source=False,
        counts_of=lambda r: {"belge": sum(len(k["belgeler"]) for k in r["klasorler"])},
    )


def format_list(result: dict[str, Any]) -> str:
    """Liste yanıtının okunur hâli: açık adlı belgenin yolu klasör + ad, öbürlerinin yerine ref verilir."""
    lines = [f"Not: {result['not']}"]
    for group in result["klasorler"]:
        lines.append(f"Klasör: {group['klasor']}")
        lines += [
            f"  {b['ad']}" + (f" → path: {b['ref']}" if "ref" in b else "") + f" ({b['boyut']} bayt, {b['degisme']})" for b in group["belgeler"]
        ] or ["  (desteklenen belge yok)" if not group["kesildi"] else "  (sınır doldu)"]
        if group["kesildi"]:
            lines.append("  Liste kesildi: folder ile bir alt klasör seç ya da limit değerini artır.")
    return "\n".join(" ".join(line.splitlines()) for line in lines)


_TERMS_MESSAGE = (
    "Özel ifade kasası var ama ajan komutu kasayı açamaz. Özel ifadeler olmadan çalışmasına "
    "Ayarlar › Ajan erişimi bölümünden izin verin."
)


def _is_allowed_root(path: str, folders_: list[str]) -> bool:
    """Yol, izinli klasörlerden birinin kendisi mi (`agent_allows` yalnızca içindekilere izin verir)."""
    try:
        return Path(path).resolve() in {Path(f).resolve() for f in folders_}
    except (OSError, ValueError):
        return False


def _terms_blocked(agent_cfg: dict[str, Any]) -> bool:
    """Özel ifade kasası var ve kullanıcı kasasız çalışmaya izin vermemiş."""
    return settings.VAULT.path.exists() and not agent_cfg["allow_without_terms"]


def _profile(op: str, source: str, wanted: str | None, agent_cfg: dict[str, Any]) -> dict[str, Any]:
    """Ajanın kural takımı. Atanan takım üst sınırdır: daha gevşek bir takım seçilemez (K1)."""
    try:
        profile, looser = settings.agent_profile(wanted, agent_cfg)
    except EngineError as exc:
        stop = journal.refuse if exc.code in journal.REFUSALS else journal.fail
        stop(op, exc.code, exc.message, source=source)
    if looser:
        journal.refuse(
            op,
            "profile_not_allowed",
            f"'{profile['name']}' kural takımı, ajan için atanan takımdan gevşek ({'; '.join(looser)}). "
            "Ajan yalnızca atanan takımı ya da ondan sıkı bir takımı kullanabilir; atanan takımı "
            "BulutBelge › Ayarlar › Ajan erişimi bölümünde kullanıcı değiştirir.",
            source=source,
            profile=profile["name"],
        )
    return profile


def _prepare(op: str, path: str, wanted: str | None) -> tuple[dict[str, Any], str, dict[str, Any], dict[str, Any]]:
    """İzin denetimi: (ajan ayarı, kaynak yolu, kural takımı, motor kuralları). Reddedilen istek günlüğe girer."""
    if not isinstance(path, str) or not path.strip():
        reject_params(op, "Dosya yolu gerekli")
    require_app()
    agent_cfg = settings.load_agent()
    source = str(Path(path).absolute())
    profile = _profile(op, source, wanted, agent_cfg)
    folders_ = agent_cfg["folders"]

    def refuse(code: str, message: str) -> None:
        journal.refuse(op, code, message, source=source, profile=profile["name"])

    if not folders_:
        refuse("not_allowed", _no_folder_message())
    root = _is_allowed_root(source, folders_)
    if not root and not settings.agent_allows(source, folders_):
        refuse("not_allowed", "Dosya izinli klasörlerin dışında")
    if _terms_blocked(agent_cfg):
        # Özel ifadeler şifreli kasada; ajan kasayı açamaz. Kullanıcı açıkça izin vermedikçe
        # özel ifadeleri (kişi, müşteri adları) uygulamadan okuma yapılmaz.
        refuse("terms_unavailable", _TERMS_MESSAGE)
    if root or os.path.isdir(source):
        # İzin denetiminden sonra: izin dışındaki bir klasörün var olduğu söylenmez.
        message = "Bu bir klasör; bir belge yolu verin" + ("" if limited() else " (MCP'de klasördeki belgeler: bulutbelge_list)")
        journal.fail(op, "invalid_params", message, source=source, profile=profile["name"])
    rules = {**profile, "terms": [], "profile_name": profile["name"]}
    return agent_cfg, source, profile, rules


def summary(op: str, source: str, profile: dict[str, Any], result: dict[str, Any], target: str | None) -> dict[str, Any]:
    counts = result.get("counts") or {}
    return {
        "islem": op,
        "kaynak": source,
        "hedef": target,
        "kural_takimi": profile["name"],
        "maskelenen": int(result.get("masked") or sum(counts.values())),
        "turler": {label(k): n for k, n in counts.items()},
        "uyarilar": list(result.get("warnings") or []),
        "not": result.get("changed"),
    }


def format_summary(summary: dict[str, Any]) -> str:
    """read/mask özetinin insan okunur hâli (CLI ve MCP aynı metni verir)."""
    lines = ["--- BulutBelge özeti ---", f"İşlem: {summary['islem']}", f"Kaynak: {summary['kaynak']}"]
    if summary["hedef"]:
        lines.append(f"Maskeli kopya: {summary['hedef']}")
    if summary.get("hedef_ref"):
        lines.append(f"Maskeli kopyayı okumak için path: {summary['hedef_ref']}")
    lines += [f"Kural takımı: {summary['kural_takimi']}", f"Maskelenen: {summary['maskelenen']}"]
    lines += [f"  - {name}: {n}" for name, n in summary["turler"].items()]
    if summary["not"]:
        lines.append(f"Not: {summary['not']}")
    lines += [f"Uyarı: {w}" for w in summary["uyarilar"]]
    return "\n".join(lines) + "\n"


def format_scan(summary: dict[str, Any]) -> str:
    """scan özetinin insan okunur hâli: yalnızca sayılar."""
    lines = [
        "--- BulutBelge tarama özeti ---",
        f"Kaynak: {summary['kaynak']}",
        f"Kural takımı: {summary['kural_takimi']}",
        f"Sayfa: {summary['sayfa']}",
        f"Bulunan: {summary['bulunan']}",
    ]
    lines += [f"  - {name}: {n}" for name, n in summary["turler"].items()]
    lines += [f"Uyarı: {w}" for w in summary["uyarilar"]]
    lines.append("Belge değiştirilmedi, değerler gösterilmez." + ("" if limited() else " Maskeli metin için: bulutbelge read"))
    if limited():
        lines.append(LIMITED_NOTE)
    return "\n".join(lines) + "\n"


@_accepts_ref("okuma")
def scan(path: str, profile: str | None = None) -> dict[str, Any]:
    """Belgeyi değiştirmeden tarar; değer döndürmez: tür bazında bulgu sayıları, sayfa sayısı, uyarılar.

    Günlüğe "okuma" olarak girer (masaüstündeki tarama gibi).
    """
    _cfg, source, prof, rules = _prepare("okuma", path, profile)
    result = journal.run(
        "okuma",
        lambda: commands._doc_scan({"path": source, "rules": rules}),
        source=source,
        profile=prof["name"],
        counts_of=lambda r: journal.count_findings(r["findings"]),
    )
    counts = journal.count_findings(result["findings"])
    # Yalnızca sayılar dışarı çıkar: bulguların değeri, önizlemesi ve belge metni burada bırakılır.
    return {
        "islem": "tarama",
        "kaynak": source,
        "kural_takimi": prof["name"],
        "bulunan": sum(counts.values()),
        "turler": {label(k): n for k, n in counts.items()},
        "sayfa": int(result.get("pages") or 1),
        "uyarilar": _scan_warnings(source, result),
    }


def _scan_warnings(source: str, result: dict[str, Any]) -> list[str]:
    """Dosya adı uyarısı masaüstünün `suggested_target` alanını anlatır; ajan o alanı görmez."""
    warnings = [
        "Dosya adı kişi adı taşıyor olabilir; maskeli kopya adsız bir adla yazılır."
        if str(w).startswith("Dosya adı kişi adı taşıyor")
        else str(w)
        for w in result.get("warnings") or []
    ]
    if _name_has_other_data(source):
        warnings.append("Dosya adı kişisel veri taşıyor olabilir; maskeli kopya “belge_maskeli” adıyla yazılır.")
    return warnings


# Maskeli okuma sonuçları (en çok 3 belge, yalnızca bellekte): uzun belgenin sonraki parçası yeniden
# maskelenmez. Orijinal değer tutulmaz. İzin denetimi ve günlük önbellekten önce, her çağrıda çalışır.
_MASKED: OrderedDict[tuple[Any, ...], dict[str, Any]] = OrderedDict()
_MASKED_MAX = 3


def _masked_key(source: str, rules: dict[str, Any]) -> tuple[Any, ...] | None:
    """Önbellek anahtarı: dosyanın kimliği, kurallar ve istisna listesi. Alınamazsa None (önbelleksiz)."""
    try:
        st = os.stat(source)
        allow_file = settings.data_dir() / settings.ALLOW_FILE
        allow = hashlib.sha256(allow_file.read_bytes()).hexdigest() if allow_file.exists() else ""
    except OSError:
        return None
    rules_hash = hashlib.sha256(json.dumps(rules, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    return (source, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, rules_hash, allow)


def _read_masked(source: str, rules: dict[str, Any]) -> dict[str, Any]:
    from bulutbelge_core.readout import read_masked

    @commands._user_errors
    def do_read(params: dict[str, Any]) -> dict[str, Any]:
        r = read_masked(source, commands._rules(params))
        return {"text": r.text, "format": r.format, "masked": r.masked, "counts": r.counts, "warnings": r.warnings}

    key = _masked_key(source, rules)
    if key is not None and key in _MASKED:
        _MASKED.move_to_end(key)
        return _MASKED[key]
    result = do_read({"rules": rules})
    # Okuma sürerken dosya ya da istisnalar değiştiyse sonuç hangi hâle ait bilinmez: saklanmaz.
    if key is not None and _masked_key(source, rules) == key:
        _MASKED[key] = result
        while len(_MASKED) > _MASKED_MAX:
            _MASKED.popitem(last=False)
    return result


def _part(text: str, offset: int, max_chars: int | None) -> dict[str, Any]:
    """Metnin istenen parçası; kesim, parçanın son %20'sindeki en son satır sonuna çekilir."""
    total = len(text)
    if offset >= total > 0:
        raise EngineError("invalid_params", f"Başlangıç metnin sonunu aşıyor (toplam {total} karakter)")
    end = total if max_chars is None else min(offset + max_chars, total)
    if end < total:
        newline = text.rfind("\n", offset + (end - offset) * 4 // 5, end)
        if newline >= 0:
            end = newline + 1
    return {"offset": offset, "son": end, "toplam": total, "sonraki_offset": end if end < total else None}


@_accepts_ref("okuma")
def read(path: str, profile: str | None = None, offset: int = 0, max_chars: int | None = None) -> dict[str, Any]:
    """Belgenin maskeli metni ve özeti. Belge geçici kopyada maskelenir, metin o kopyadan çıkarılır.

    `offset`/`max_chars`: maskeli metnin yalnızca bir parçası (karakter); varsayılan metnin tümü. Özet
    her zaman belgenin tümünü anlatır.
    """
    _cfg, source, prof, rules = _prepare("okuma", path, profile)
    if offset < 0 or (max_chars is not None and max_chars < 1):
        journal.fail(
            "okuma", "invalid_params", "Başlangıç 0 ya da büyük, parça uzunluğu en az 1 olmalı", source=source, profile=prof["name"]
        )

    def do_part() -> dict[str, Any]:
        r = _read_masked(source, rules)
        return {**r, "parca": _part(r["text"], offset, max_chars)}

    result = journal.run(
        "okuma",
        do_part,
        source=source,
        profile=prof["name"],
        counts_of=lambda r: r["counts"],
    )
    part = result["parca"]
    return {
        "text": result["text"][part["offset"] : part["son"]],
        "summary": summary("okuma", source, prof, result, None),
        "parca": part,
    }


def format_read(result: dict[str, Any], profile: str | None = None) -> str:
    """MCP okuma yanıtı: önce başlık (yanıt kesilse de uyarı ve devam bilgisi kalır), sonra maskeli parça."""
    s, part = result["summary"], result["parca"]
    kinds = ", ".join(f"{name}: {n}" for name, n in s["turler"].items())
    lines = [
        f"--- BulutBelge maskeli metin: karakter {part['offset']}–{part['son']} / {part['toplam']} ---",
        f"Kaynak: {s['kaynak']} | Kural takımı: {s['kural_takimi']} | Maskelenen: {s['maskelenen']}" + (f" ({kinds})" if kinds else ""),
    ]
    if s["not"]:
        lines.append(f"Not: {s['not']}")
    lines += [f"Uyarı: {w}" for w in s["uyarilar"]]
    if part["sonraki_offset"] is None:
        lines.append("Belgenin sonu.")
    else:
        same = "aynı path ve profile" if profile else "aynı path"
        lines.append(f"Devamı: bulutbelge_read, {same}, offset={part['sonraki_offset']}")
    # Dosya ya da takım adındaki satır sonu sahte başlık satırı üretemesin.
    lines = [" ".join(line.splitlines()) for line in lines]
    return "\n".join([*lines, "--- metin ---", result["text"]])


MASK_TEXT_MAX = 50_000
_PASTED = "(yapıştırılan metin)"
# Her yanıtın başında aynı metin (karar: docs/kararlar/2026-12-22-mcp-metin-maskeleme.md).
MASK_TEXT_NOTE = (
    "Bu metni ajan zaten gördü; maskeleme onu ajandan ya da yapay zekâ hizmetinden gizlemez. Maskeli hâli paylaşmak "
    "içindir. Gizli kalması gereken metni sohbete yapıştırmayın, belgeyi BulutBelge ile okutun."
)
MASK_TEXT_NOTE_EN = (
    "The agent has already seen this text; masking does not hide it from the agent or the AI service. The masked version "
    "is for sharing. Do not paste text that must stay private into the chat; have the document read through BulutBelge."
)


def mask_text(text: Any, profile: str | None = None) -> dict[str, Any]:
    """Kullanıcının sohbete yapıştırdığı metnin maskeli hâli ve özeti; yalnızca bellekte.

    Dosya olmadığı için izinli klasör aranmaz; kural takımı üst sınırı, kasa koşulu ve kaçak denetimi `read`
    ile aynıdır. Metin de özeti (hash) de günlüğe yazılmaz: kısa bir metnin özeti denenerek bulunabilir.
    """
    require_app()
    if not isinstance(text, str) or not text.strip() or len(text) > MASK_TEXT_MAX:
        message = f"'text' boş olmayan, en çok {MASK_TEXT_MAX} karakterlik bir metin olmalı"
        journal.fail("okuma", "invalid_params", message, source=_PASTED)
    agent_cfg = settings.load_agent()
    prof = _profile("okuma", _PASTED, profile, agent_cfg)
    if _terms_blocked(agent_cfg):
        journal.refuse("okuma", "terms_unavailable", _TERMS_MESSAGE, source=_PASTED, profile=prof["name"])

    @commands._user_errors
    def do_mask(params: dict[str, Any]) -> dict[str, Any]:
        out, findings = mask_paste(text, commands._rules(params))
        counts: dict[str, int] = {}
        count_types(counts, (f.finding.type for f in findings))
        return {"text": out, "masked": len(findings), "counts": counts, "warnings": special_warnings(scan_special(out))}

    result = journal.run(
        "okuma",
        lambda: do_mask({"rules": {**prof, "terms": [], "profile_name": prof["name"]}}),
        source=_PASTED,
        profile=prof["name"],
        hash_source=False,
        counts_of=lambda r: r["counts"],
    )
    return {"text": result["text"], "summary": summary("okuma", _PASTED, prof, result, None)}


def format_mask_text(result: dict[str, Any]) -> str:
    """Metin maskeleme yanıtı: önce sabit uyarı, sonra özet, en sonda maskeli metin."""
    s = result["summary"]
    kinds = ", ".join(f"{name}: {n}" for name, n in s["turler"].items())
    lines = [
        f"Not: {MASK_TEXT_NOTE} EN: {MASK_TEXT_NOTE_EN}",
        *([LIMITED_NOTE] if limited() else []),
        f"Kural takımı: {s['kural_takimi']} | Maskelenen: {s['maskelenen']}" + (f" ({kinds})" if kinds else ""),
        *[f"Uyarı: {w}" for w in s["uyarilar"]],
    ]
    lines = [" ".join(line.splitlines()) for line in lines]
    return "\n".join([*lines, "--- maskeli metin ---", result["text"]])


SEARCH_QUERY_MIN, SEARCH_QUERY_MAX = 2, 200
SEARCH_RESULTS_MAX = 50
_SEARCH_CONTEXT = 80
# Her yanıtta aynı metin: eşleşme olmaması, ifadenin özgün belgede olmadığı anlamına gelmez.
SEARCH_NOTE = (
    "Arama yalnızca maskeli metinde yapılır; maskelenmiş değerler bulunmaz. Sonuç, ifadenin özgün belgede olup "
    "olmadığını göstermez."
)
# Eşleşme yoksa ajan "hayır, geçmiyor" diye yanıtlamasın. Yalnızca eşleşme sayısına bağlıdır: maskelenmiş değerle
# hiç geçmeyen değer yine aynı yanıtı verir.
SEARCH_NOTE_EMPTY = (
    "Eşleşme yok, ama bu “belgede yok” demek DEĞİLDİR: kişi adı, kimlik no, telefon gibi maskelenmiş değerler aranamaz. "
    "Kullanıcı böyle bir değeri sorduysa evet ya da hayır deme; maskeli olduğu için bilinemediğini söyle. "
    "EN: No match does NOT mean the document lacks it: masked values cannot be searched. If the user asked about such "
    "a value, answer neither yes nor no; say it cannot be determined because it is masked."
)


def _fold(text: str) -> str:
    """Aramada büyük/küçük harf farkı kalkar (Türkçe İ/ı dahil), satır sonu boşluk sayılır; uzunluk değişmez."""
    text = re.sub(r"\s", " ", text)
    folded = text.replace("İ", "i").replace("ı", "i").lower()
    return folded if len(folded) == len(text) else text


@_accepts_ref("okuma")
def search(path: str, query: str, max_results: int = 20, profile: str | None = None) -> dict[str, Any]:
    """Maskeli metinde düz alt dizgi araması; en çok `max_results` alıntı, eşleşmelerin tümünün sayısı.

    Sonuç yalnızca (maskeli metin, sorgu) işlevidir: özgün metne bakılmaz, "maskelenmiş olarak var" ile
    "hiç yok" ayırt edilemez. Sorgu hata iletisine, günlüğe ve yanıta yazılmaz. İzin denetimi ve günlük
    kaydı `read` ile aynıdır.
    """
    if not isinstance(query, str) or not SEARCH_QUERY_MIN <= len(query) <= SEARCH_QUERY_MAX or not query.strip():
        reject_params("okuma", f"'query' {SEARCH_QUERY_MIN}–{SEARCH_QUERY_MAX} karakterlik bir metin olmalı")
    if not 1 <= max_results <= SEARCH_RESULTS_MAX:
        reject_params("okuma", f"'max_results' 1–{SEARCH_RESULTS_MAX} olmalı")
    result = read(path, profile)
    text = re.sub(r"\s", " ", result["text"])
    haystack, needle = _fold(text), _fold(query)
    hits, at = [], haystack.find(needle)
    while at >= 0:
        hits.append(at)
        at = haystack.find(needle, at + len(needle))
    return {
        "eslesme": len(hits),
        "sonuclar": [
            {"offset": i, "alinti": text[max(0, i - _SEARCH_CONTEXT) : i + len(needle) + _SEARCH_CONTEXT].strip()}
            for i in hits[:max_results]
        ],
        "kesildi": len(hits) > max_results,
        "not": SEARCH_NOTE if hits else SEARCH_NOTE_EMPTY,
        "summary": result["summary"],
    }


def format_search(result: dict[str, Any]) -> str:
    """Arama yanıtının okunur hâli. Sorgu yinelenmez."""
    s = result["summary"]
    lines = [
        "--- BulutBelge maskeli metinde arama ---",
        f"Kaynak: {s['kaynak']} | Kural takımı: {s['kural_takimi']}",
        f"Not: {result['not']}",
        *[f"Uyarı: {w}" for w in s["uyarilar"]],
        f"Eşleşme: {result['eslesme']}" + (f" (ilk {len(result['sonuclar'])} tanesi)" if result["kesildi"] else ""),
        *[f"  offset {r['offset']}: {r['alinti']}" for r in result["sonuclar"]],
    ]
    if result["sonuclar"]:
        lines.append("Çevresini okumak için: bulutbelge_read, aynı path ve buradaki offset")
    return "\n".join(" ".join(line.splitlines()) for line in lines)


@_accepts_ref("maskeleme")
def mask(path: str, target: str | None = None, profile: str | None = None, agent: str | None = None) -> dict[str, Any]:
    """Maskeli kopyayı yeni dosyaya yazar (yazma izni gerekir); yalnızca özet döner."""
    cfg, source, prof, rules = _prepare("maskeleme", path, profile)
    folders_ = cfg["folders"]
    if not cfg["allow_write"]:
        journal.refuse(
            "maskeleme",
            "write_not_allowed",
            "Ajanın maskeli kopya yazmasına izin verilmemiş (Ayarlar › Ajan erişimi)",
            source=source,
            profile=prof["name"],
        )
    dest = str(Path(target).absolute()) if target else _copy_target(source)
    if not settings.agent_allows(dest, folders_):
        journal.refuse("maskeleme", "not_allowed", "Hedef izinli klasörlerin dışında", source=source, profile=prof["name"])
    result = journal.run(
        "maskeleme",
        lambda: commands._doc_mask_checked({"source": source, "target": dest, "rules": rules}),
        source=source,
        profile=prof["name"],
        counts_of=lambda r: r.get("counts") or {},
        target_of=lambda r: r["target"],
    )
    if not settings.agent_allows(result["target"], folders_):
        # Çekirdek yolu değiştirdiyse (uzantı, var olan dosya) yine izinli klasörde olmalı.
        Path(result["target"]).unlink(missing_ok=True)
        raise EngineError("not_allowed", "Kopya izinli klasörün dışına düştü; silindi")
    _record_recent(source, prof, result, agent)
    return {"summary": summary("maskeleme", source, prof, result, result["target"])}


def _record_recent(source: str, profile: dict[str, Any], result: dict[str, Any], agent: str | None) -> None:
    """Ajanın yazdığı maskeli kopyayı arayüzdeki "Son yapılanlar" listesine ekler ("Ajan" etiketiyle).

    Yardımcı kayıttır: eklenemezse işlem başarısız sayılmaz (denetim kaydı işlem günlüğündedir).
    """
    try:
        counts = result.get("counts") or {}
        settings.history_add(
            {
                "entry": {
                    "path": source,
                    "target": result["target"],
                    "count": int(result.get("masked") or sum(counts.values())),
                    "at": int(time.time() * 1000),
                    "profileName": profile["name"],
                    "byType": [{"type": k, "label": label(k), "count": n} for k, n in counts.items()],
                    "agent": agent or "ajan",
                }
            }
        )
    except Exception:  # noqa: BLE001 - yardımcı kayıt
        pass
