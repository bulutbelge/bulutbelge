"""İngilizce belgelerde kişi adı (ABD ve Birleşik Krallık; TAKIP MB.17).

Üç yol:
1. Etiket: "Name:", "Patient:", "Bill to:", "Account holder:" ... sonrasındaki 1-4 büyük harfli sözcük (yüksek güven).
2. Hitap: "Mr", "Mrs", "Dr" ... ya da "Dear" sonrası ad; kapanıştan ("Yours sincerely,") sonraki satır (yüksek).
3. Sözlük: yaygın bir ön ad + büyük harfle başlayan soyadı ("Sarah Jones", "JOHN SMITH") (orta).

Etiket ya da yapı sözcükleri (Street, Bank, Ltd, Date ...) ada katılmaz; ad orada biter. Sözlük yalnızca yaygın
ön adları içerir (kişisel veri değildir).
"""

from __future__ import annotations

import re
from collections.abc import Iterator

HIGH = "yuksek"
MEDIUM = "orta"

# Yaygın ön adlar (ABD ve Birleşik Krallık nüfus istatistiklerinde sık görülenler; küçük harf).
_ON_ADLAR = frozenset("""
aaron abigail adam adrian aidan alan albert alex alexander alexandra alfie alice alison amanda amber amelia amy
andrea andrew angela anna anne anthony archie arthur ashley audrey austin ava barbara benjamin beth betty beverly
billy bobby brandon brenda brian brittany bruce bryan caleb cameron carl carol caroline carolyn catherine charles
charlie charlotte cheryl chloe christina christine christopher cindy claire connor craig crystal cynthia daisy dale
daniel danielle david dean deborah debra denise dennis diana diane donald donna dorothy douglas dylan edward
elaine eleanor elizabeth ella ellie emily emma eric erica ethan evelyn evie fiona florence frances frank freddie
freya gabriel gail gary gavin george georgia gerald gloria grace graham gregory hannah harold harper harriet harry
harvey heather helen henry holly howard ian imogen isaac isabella isla isobel jack jacob jacqueline james jamie jane
janet janice jason jayden jean jeffrey jennifer jeremy jerry jesse jessica joan joanne joe john jonathan jordan
joseph joshua joyce judith judy julia julie justin karen katherine kathleen kathryn katie keith kelly kenneth kevin
kimberly kyle laura lauren lawrence leah leo lewis liam lily linda lisa logan lola louis louise lucas lucy luke
madison margaret maria marie mark martha martin mary mason matthew megan melissa mia michael michelle mohammed
molly muhammad nancy natalie nathan neil nicholas nicola nicole noah oliver olivia oscar owen pamela patricia
patrick paul paula peter philip phoebe poppy rachel ralph raymond rebecca richard robert robin roger ronald rose
rosie roy russell ruby ruth ryan samantha samuel sandra sara sarah scott sean sharon shirley simon sophia sophie
stephanie stephen steven stuart susan teresa terry theo theodore thomas timothy tina toby tracy tyler valerie
vanessa victoria vincent virginia walter wayne william willow zachary zoe
""".split())

# Ada katılmayan sözcükler: etiketler, adres ve şirket sözcükleri, belge sözcükleri (küçük harf).
_DUR = frozenset("""
account acct address apartment apt ave avenue bank bill birth blvd born building card cell close code company corp
corporation court cres crescent date department dept dob drive driver email employee fax flat floor gardens group hill
holder hospital id inc insurance invoice lane licence license limited llc llp ln ltd mobile name national nhs no
number order park passport payment phone place plc policy postcode road rd reference ref road school security sort
square st street suite tax tel telephone the total trust unit university vat way zip and or of for to from
""".split())

_SOZ = r"[A-Z][A-Za-z'’\-]+"
_AD = r"(?:" + _SOZ + r"|[A-Z]\.)(?:[ \t]+(?:" + _SOZ + r"|[A-Z]\.)){0,3}"

_ETIKETLER = (
    r"full[ \t]+name|name|first[ \t]+name|last[ \t]+name|surname|family[ \t]+name|given[ \t]+names?|forenames?"
    r"|middle[ \t]+name|patient(?:[ \t]+name)?|employee(?:[ \t]+name)?|customer(?:[ \t]+name)?|client(?:[ \t]+name)?"
    r"|applicant(?:[ \t]+name)?|tenant|landlord|account[ \t]+holder|account[ \t]+name|card[ \t]*holder"
    r"|policy[ \t]*holder|insured|beneficiary|bill[ \t]+to|ship[ \t]+to|sold[ \t]+to|invoice[ \t]+to|attn\.?"
    r"|attention|contact(?:[ \t]+name)?|prepared[ \t]+by|signed|signature|witness|guardian|parent|spouse"
    r"|next[ \t]+of[ \t]+kin|emergency[ \t]+contact|recipient|sender|payee|payer|student(?:[ \t]+name)?"
    r"|tax[ \t]*payer|claimant|member(?:[ \t]+name)?|holder|driver|owner|buyer|seller|borrower|lender"
)
# Etiket büyük/küçük harf duyarsız; ad büyük harfle başlamalı (bu yüzden (?i) yalnızca etiket grubunda).
_ETIKETLI = re.compile(
    r"(?<![\w])(?i:" + _ETIKETLER + r")[ \t]*(?:\(s\))?[ \t]*[:\-][ \t]*(?:\n[ \t]*)?(" + _AD + r")"
)
_HITAP = re.compile(r"(?<![\w])(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof|Sir|Dame|Lady|Lord)\.?[ \t]+(" + _AD + r")")
_SEVGILI = re.compile(r"(?<![\w])(?i:dear)[ \t]+(" + _AD + r")")
_KAPANIS = re.compile(
    r"(?i:yours[ \t]+(?:sincerely|faithfully|truly)|sincerely|kind[ \t]+regards|best[ \t]+regards|regards"
    r"|best[ \t]+wishes|respectfully)[ \t]*,?[ \t]*\n[ \t]*(" + _AD + r")[ \t]*(?=\n|$)"
)
_SOZLUK = re.compile(r"(?<![\w])(" + _SOZ + r")((?:[ \t]+(?:" + _SOZ + r"|[A-Z]\.)){1,2})")


def _kirp(text: str, s: int, e: int) -> tuple[int, int] | None:
    """Adı ilk durak sözcüğünde keser; geriye ad kalmazsa None."""
    son = s
    for m in re.finditer(r"\S+", text[s:e]):
        soz = m.group().strip(".,").lower()
        if soz in _DUR:
            break
        son = s + m.end()
    if son == s:
        return None
    while son > s and text[son - 1] in ",;":
        son -= 1
    return s, son


# "Bank name:", "Company name:" gibi etiketlerden sonra gelen ad kişi değildir.
_KURUM_ONU = frozenset("bank company business trading brand branch product file street school hospital employer user "
                       "site project event venue store shop practice surgery".split())
_ONCEKI_SOZ = re.compile(r"([A-Za-z]+)[ \t]*$")


def find_english_names(text: str) -> Iterator[tuple[int, int, str, str]]:
    """(başlangıç, bitiş, güven, kaynak)"""
    for rx, kaynak in ((_ETIKETLI, "etiket"), (_HITAP, "hitap"), (_SEVGILI, "hitap"), (_KAPANIS, "kapanış")):
        for m in rx.finditer(text):
            if rx is _ETIKETLI:
                onceki = _ONCEKI_SOZ.search(text, max(0, m.start() - 30), m.start())
                if onceki and onceki.group(1).lower() in _KURUM_ONU:
                    continue
            r = _kirp(text, m.start(1), m.end(1))
            if r:
                yield r[0], r[1], HIGH, kaynak
    for m in _SOZLUK.finditer(text):
        if m.group(1).lower() not in _ON_ADLAR:
            continue
        r = _kirp(text, m.start(1), m.end(2))
        # Yalnızca ön ad kaldıysa ("Grace Hospital" → "Grace") ad sayılmaz.
        if r and r[1] > m.end(1):
            yield r[0], r[1], MEDIUM, "ön ad sözlüğü"
