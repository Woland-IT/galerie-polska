#!/usr/bin/env python3
"""Aktualizuje data/exhibitions.json i data/exhibitions.csv: wystawy
w galeriach sztuki w największych polskich miastach.

Źródła (tylko publiczne strony, bez kluczy API, sama biblioteka standardowa):
  * artinfo.pl – trwające i nadchodzące wydarzenia w galeriach,
  * bywa.my – wystawy w Warszawie (tylko galerie, nie muzea),
  * kultour.pl – kalendarz wystaw, odfiltrowany do galerii,
  * strony galerii: Zachęta, CSW Zamek Ujazdowski, BWA Wrocław,
    BWA Katowice, Galeria Miejska Arsenał, Galeria Miejska we Wrocławiu,
    Kordegarda, Galeria Test, Galeria XX1, 13 Muz.

Jeśli któreś źródło zawiedzie, zostają jego poprzednie (aktualne lub przyszłe)
wystawy. Duplikaty między źródłami są scalane.
"""
from __future__ import annotations

import csv
import html
import json
from difflib import SequenceMatcher
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
JSON_PATH = os.path.join(DATA, "exhibitions.json")
CSV_PATH = os.path.join(DATA, "exhibitions.csv")
GALLERIES_PATH = os.path.join(DATA, "galleries.json")

TZ = ZoneInfo("Europe/Warsaw")
DELAY = 1.0
UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36 galerie-polska "
    "(+https://github.com/Woland-IT/galerie-polska)"
)
HORIZON_DAYS = 365

GZM = [
    "Katowice", "Chorzów", "Bytom", "Sosnowiec", "Gliwice", "Zabrze",
    "Ruda Śląska", "Siemianowice Śląskie", "Świętochłowice", "Mysłowice",
    "Piekary Śląskie", "Dąbrowa Górnicza", "Będzin", "Tychy", "Czeladź",
]

CITIES = [
    {"id": "warszawa", "name": "Warszawa", "localities": ["Warszawa"]},
    {"id": "krakow", "name": "Kraków", "localities": ["Kraków"]},
    {"id": "wroclaw", "name": "Wrocław", "localities": ["Wrocław"]},
    {"id": "lodz", "name": "Łódź", "localities": ["Łódź"]},
    {"id": "poznan", "name": "Poznań", "localities": ["Poznań"]},
    {"id": "trojmiasto", "name": "Trójmiasto",
     "localities": ["Gdańsk", "Gdynia", "Sopot"]},
    {"id": "katowice", "name": "Katowice i okolice", "localities": GZM},
    {"id": "szczecin", "name": "Szczecin", "localities": ["Szczecin"]},
]

MONTHS_GEN = {
    "stycznia": 1, "lutego": 2, "marca": 3, "kwietnia": 4, "maja": 5,
    "czerwca": 6, "lipca": 7, "sierpnia": 8, "wrzesnia": 9, "września": 9,
    "pazdziernika": 10, "października": 10, "listopada": 11, "grudnia": 12,
}
MONTHS_NOM = {
    "styczen": 1, "styczeń": 1, "luty": 2, "marzec": 3, "kwiecien": 4,
    "kwiecień": 4, "maj": 5, "czerwiec": 6, "lipiec": 7, "sierpien": 8,
    "sierpień": 8, "wrzesien": 9, "wrzesień": 9, "pazdziernik": 10,
    "październik": 10, "listopad": 11, "grudzien": 12, "grudzień": 12,
}

SOURCE_RANK = {
    "Zachęta": 5,
    "CSW Zamek Ujazdowski": 5,
    "BWA Wrocław": 5,
    "BWA Katowice": 5,
    "Galeria Miejska Arsenał": 5,
    "Galeria Miejska we Wrocławiu": 5,
    "Kordegarda": 5,
    "Galeria Test": 5,
    "Galeria XX1": 5,
    "13 Muz": 5,
    "artinfo.pl": 3,
    "kultour.pl": 3,
    "bywa.my": 2,
}

MUSEUM_BLOCK = (
    "muzeum narodowe", "muzeum sztuki nowoczesnej", "muzeum sztuki w lodzi",
    "muzeum slaskie", "muzeum historyczne", "muzeum warszawy",
    "muzeum etnograficzne", "muzeum niepodleglosci", "muzeum karykatury",
    "muzeum plakatu", "muzeum archidiecezji", "muzeum azji",
    "muzeum historiii", "muzeum historii polski", "muzeum historii fotografii",
    "muzeum ii wojny", "muzeum drugiej wojny", "muzeum powstania",
    "muzeum gabinet", "zamek krolewski", "lazienki krolewskie",
    "wilanow", "polin", "zydowski instytut historyczny",
    "zamek ksiazat pomorskich", "muzeum wspolczesne", "mocak",
    "cricoteka", "ecs ", "europejskie centrum solidarnosci",
    "muzeum marynarki", "muzeum miasta gdyni", "muzeum gdanska",
    "muzeum narodowe w gdansku", "nomus",
    "desa unicum", "agra-art", "agra art", "dom aukcyjny",
    "sopocki dom aukcyjny", "polswiss", "desa ",
)

# miejsca, które mimo słowa „galeria” są muzeami / aukcjami
VENUE_BLOCK = (
    "muzeum", "museum", "zamek krolewski", "lazienki", "polin",
    "desa", "agra-art", "dom aukcyjny",
)


def log(*a: Any) -> None:
    print(*a, file=sys.stderr, flush=True)


def today() -> date:
    return datetime.now(TZ).date()


def fold(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("ł", "l")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def strip_tags(text: str) -> str:
    text = re.sub(r"<script[\s\S]*?</script>", " ", text, flags=re.I)
    text = re.sub(r"<style[\s\S]*?</style>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def abs_url(url: str, base: str) -> str:
    url = (url or "").strip()
    if not url or url.startswith("#"):
        return ""
    return urllib.parse.urljoin(base, url)


_last = [0.0]


def fetch(url: str, tries: int = 3, timeout: int = 40, headers: dict[str, str] | None = None) -> str:
    wait = DELAY - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    h = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.8",
        "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.8",
    }
    if headers:
        h.update(headers)
    err: Exception | None = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                _last[0] = time.time()
                raw = resp.read()
                charset = resp.headers.get_content_charset() or "utf-8"
                return raw.decode(charset, errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            err = exc
            _last[0] = time.time()
            code = getattr(exc, "code", None)
            log(f"Ostrzeżenie: {url} próba {i + 1}/{tries} nieudana ({exc})")
            if code in {401, 403, 404, 410}:
                raise
            if i + 1 < tries:
                time.sleep(2.5 * (i + 1))
    assert err is not None
    raise err


def fetch_json(url: str, tries: int = 3, timeout: int = 40) -> Any:
    raw = fetch(url, tries=tries, timeout=timeout, headers={"Accept": "application/json"})
    return json.loads(raw)


def _parse_ymd(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_one_date(text: str | None, default_year: int | None = None) -> date | None:
    if not text:
        return None
    raw = html.unescape(str(text)).strip()
    if not raw:
        return None
    low = fold(raw)
    if low in {"jutro"}:
        return today() + timedelta(days=1)
    if low in {"dzis", "dzisiaj"}:
        return today()
    if re.fullmatch(r"\d{8}", raw):
        return _parse_ymd(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if m:
        return _parse_ymd(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b", raw)
    if m:
        return _parse_ymd(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    m = re.search(
        r"(\d{1,2})\s+([A-Za-zżźćńółęąśŻŹĆŃÓŁĘĄŚ]+)\s+(\d{4})",
        raw,
    )
    if m:
        mon = MONTHS_GEN.get(m.group(2).lower()) or MONTHS_NOM.get(m.group(2).lower())
        if mon:
            return _parse_ymd(int(m.group(3)), mon, int(m.group(1)))
    m = re.search(
        r"(\d{1,2})\s+([A-Za-zżźćńółęąśŻŹĆŃÓŁĘĄŚ]+)\b",
        raw,
    )
    if m and default_year:
        mon = MONTHS_GEN.get(m.group(2).lower()) or MONTHS_NOM.get(m.group(2).lower())
        if mon:
            return _parse_ymd(default_year, mon, int(m.group(1)))
    m = re.search(r"\b(\d{1,2})[./](\d{1,2})\b", raw)
    if m and default_year:
        return _parse_ymd(default_year, int(m.group(2)), int(m.group(1)))
    return None


def parse_range(text: str | None) -> tuple[date | None, date | None]:
    if not text:
        return None, None
    raw = html.unescape(str(text))
    raw = raw.replace("&#8212;", "–").replace("&ndash;", "–").replace("&mdash;", "–")
    raw = raw.replace("—", "–").replace("−", "–")
    raw = re.sub(r"\s+", " ", raw).strip()
    isos = re.findall(r"\d{4}-\d{2}-\d{2}", raw)
    if len(isos) >= 2:
        return parse_one_date(isos[0]), parse_one_date(isos[1])
    if len(isos) == 1:
        return parse_one_date(isos[0]), parse_one_date(raw.replace(isos[0], " ", 1))
    raw = re.sub(r"\b(\d{1,2})-(\d{1,2})-(\d{4})\b", r"\1.\2.\3", raw)
    slashy = re.sub(r"\s*/\s*", ".", raw)
    parts = re.split(r"\s*[–\-]\s*", slashy, maxsplit=1)
    if len(parts) == 2:
        end = parse_one_date(parts[1])
        year = end.year if end else None
        start = parse_one_date(parts[0], default_year=year)
        return start, end
    one = parse_one_date(slashy)
    return one, None


def city_id_for(locality: str | None) -> str | None:
    if not locality:
        return None
    key = fold(locality)
    for city in CITIES:
        for loc in city["localities"]:
            if fold(loc) == key:
                return city["id"]
    return None


def city_from_text(*parts: str) -> tuple[str | None, str]:
    blob = " ".join(p for p in parts if p)
    candidates: list[tuple[int, str, str]] = []
    for city in CITIES:
        for loc in city["localities"]:
            name = fold(loc)
            if not name:
                continue
            if re.search(rf"\b{re.escape(name)}\b", fold(blob)):
                candidates.append((len(name), city["id"], loc))
    if not candidates:
        return None, ""
    candidates.sort(reverse=True)
    return candidates[0][1], candidates[0][2]


def venue_city_name(city_id: str, explicit: str = "") -> str:
    if explicit:
        return explicit
    for city in CITIES:
        if city["id"] == city_id:
            return city["localities"][0]
    return ""


def make_exhibition(
    *,
    title: str,
    venue: str,
    city_id: str,
    city: str = "",
    date_start: date | None,
    date_end: date | None,
    typ: str = "czasowa",
    free: bool | None = None,
    url: str = "",
    source: str,
) -> dict[str, Any] | None:
    title = re.sub(r"\s+", " ", (title or "").strip())
    venue = re.sub(r"\s+", " ", (venue or "").strip())
    if not title:
        return None
    typ = "stala" if typ == "stala" else "czasowa"
    start, end = date_start, date_end
    if start and end and end < start:
        start, end = end, start
    return {
        "title": title,
        "venue": venue,
        "city": city or venue_city_name(city_id),
        "city_id": city_id,
        "date_start": start.isoformat() if start else "",
        "date_end": end.isoformat() if end else "",
        "type": typ,
        "free": free,
        "url": url,
        "source": source,
    }


def in_window(item: dict[str, Any], start: date, end: date) -> bool:
    ds = parse_one_date(item.get("date_start"))
    de = parse_one_date(item.get("date_end"))
    typ = item.get("type") or "czasowa"
    if typ == "stala":
        if de and de < start:
            return False
        return True
    if de and de < start:
        return False
    if ds and ds > end:
        return False
    if not ds and not de:
        return False
    if ds and not de and (start - ds).days > 60:
        return False
    return True


# ---------------------------------------------------------------------------
# Katalog galerii i filtrowanie muzeów
# ---------------------------------------------------------------------------

_GALLERIES: list[dict[str, Any]] | None = None


def load_galleries() -> list[dict[str, Any]]:
    global _GALLERIES
    if _GALLERIES is not None:
        return _GALLERIES
    with open(GALLERIES_PATH, encoding="utf-8") as fh:
        payload = json.load(fh)
    _GALLERIES = payload.get("galleries") or []
    return _GALLERIES


def match_gallery(venue: str, city_id: str | None = None) -> dict[str, Any] | None:
    key = fold(venue)
    compact_v = key.replace(" ", "")
    if not key:
        return None
    best: tuple[int, dict[str, Any]] | None = None
    for g in load_galleries():
        if city_id and g.get("city_id") != city_id:
            # w Trójmieście / GZM miasto rekordu może być inne niż locality
            if not (city_id == g.get("city_id")):
                continue
        names = [g.get("name") or "", *(g.get("aliases") or [])]
        for name in names:
            nk = fold(name)
            nc = nk.replace(" ", "")
            if not nk:
                continue
            score = 0
            if key == nk or compact_v == nc:
                score = 100
            elif nk in key or key in nk:
                # krótkie, ogólne aliasy (np. „Galeria NCK”) nie mogą
                # przejmować innych galerii NCK
                tokens = nk.split()
                if len(tokens) < 3 and nk != key and not (len(nk) >= 12 and nk in key):
                    continue
                score = 80 + min(len(nk), 20)
            elif len(nc) >= 10 and (nc in compact_v or compact_v in nc):
                score = 80 + min(len(nk), 20)
            if score and (best is None or score > best[0]):
                best = (score, g)
    return best[1] if best else None


def is_blocked_venue(venue: str, title: str = "") -> bool:
    blob = fold(venue + " " + title)
    if any(b in blob for b in MUSEUM_BLOCK):
        return True
    # „Muzeum” w nazwie miejsca, chyba że to znana galeria z katalogu
    if "muzeum" in fold(venue) and not match_gallery(venue):
        return True
    if any(b in fold(venue) for b in ("desa unicum", "agra-art", "dom aukcyjny")):
        return True
    return False


def is_gallery_venue(venue: str, city_id: str | None = None) -> bool:
    if not venue or is_blocked_venue(venue):
        return False
    if match_gallery(venue, city_id) or match_gallery(venue, None):
        return True
    key = fold(venue)
    hints = (
        "galeria", "gallery", "bwa ", "bwa-", "bunkier", "arsenal", "arsenał",
        "zacheta", "zachęta", "kordegarda", "piktogram", "raster", "leto",
        "foksal", "trafo", "laznia", "łaźnia", "entropia", "rondo sztuki",
        "szyb wilson", "engram", "13 muz", "ggm", "pgs ",
        "csw ", "centrum sztuki",
    )
    if any(h in key or h in fold(venue) for h in hints):
        # dom kultury / biblioteka z „galerią” w sali – ostrożnie, ale
        # samo „Galeria X” jest OK
        if any(x in key for x in ("biblioteka", "dom kultury", "osrodek kultury", "kino ")):
            return False
        return True
    return False


def normalize_venue(venue: str, city_id: str | None = None) -> str:
    # tylko galeria z tego samego miasta — inaczej „Galeria Studio BWA”
    # we Wrocławiu wpadałaby do warszawskiej Galerii Studio
    g = match_gallery(venue, city_id) if city_id else match_gallery(venue, None)
    if g:
        official = g["name"]
        if fold(official) in fold(venue) and len(venue) > len(official) + 6:
            return venue
        return official
    return venue


# ---------------------------------------------------------------------------
# Źródło: bywa.my (Warszawa, tylko galerie)
# ---------------------------------------------------------------------------

def parse_bywa_dane(page_html: str) -> dict[str, Any]:
    marker = "const DANE = "
    pos = page_html.find(marker)
    if pos < 0:
        raise RuntimeError("bywa.my: nie znaleziono obiektu DANE")
    data, _end = json.JSONDecoder().raw_decode(page_html, pos + len(marker))
    if not isinstance(data, dict) or "wystawy" not in data:
        raise RuntimeError("bywa.my: nieoczekiwany kształt danych")
    return data


def source_bywamy(start: date, end: date) -> list[dict[str, Any]]:
    page = fetch("https://bywa.my/")
    data = parse_bywa_dane(page)
    wystawy = data.get("wystawy") or []
    log(f"bywa.my: wygenerowano {data.get('wygenerowano')}, {len(wystawy)} wystaw ogółem")
    events: list[dict[str, Any]] = []
    skipped = 0
    for item in wystawy:
        title = (item.get("tytul") or "").strip()
        venue = (item.get("miejsce") or "").strip()
        if not title:
            continue
        if not is_gallery_venue(venue, "warszawa"):
            skipped += 1
            continue
        try:
            od = date.fromisoformat(item["od"]) if item.get("od") else None
        except ValueError:
            od = None
        try:
            do = date.fromisoformat(item["do"]) if item.get("do") else None
        except ValueError:
            do = None
        rec = make_exhibition(
            title=title,
            venue=normalize_venue(venue, "warszawa"),
            city_id="warszawa",
            city="Warszawa",
            date_start=od,
            date_end=do,
            typ="czasowa",
            free=bool(item.get("wolny")) if "wolny" in item else None,
            url=(item.get("url") or "").strip(),
            source="bywa.my",
        )
        if rec and in_window(rec, start, end):
            events.append(rec)
    log(f"bywa.my: {len(events)} wystaw w galeriach (pominięto {skipped})")
    if not events:
        raise RuntimeError("bywa.my: brak wystaw galerii w wybranym okresie")
    return events


# ---------------------------------------------------------------------------
# Źródło: kultour.pl (tylko galerie)
# ---------------------------------------------------------------------------

def source_kultour(start: date, end: date) -> list[dict[str, Any]]:
    page = fetch("https://kultour.pl/kalendarz/")
    cards = re.findall(r"<article\b([^>]*)>(.*?)</article>", page, re.S | re.I)
    events: list[dict[str, Any]] = []
    skipped = 0
    for attrs, body in cards:
        meta = dict(re.findall(r'([\w:-]+)="([^"]*)"', attrs))
        if (meta.get("data-rodzaj") or "").lower() != "wystawa":
            continue
        title_m = re.search(r"<h3>(.*?)</h3>", body, re.S)
        title = strip_tags(title_m.group(1) if title_m else "")
        place_m = re.search(r'class="event-place">(.*?)</p>', body, re.S)
        place_txt = strip_tags(place_m.group(1) if place_m else "")
        venue = place_txt
        city_name = (meta.get("data-miasto") or "").strip()
        if "·" in place_txt:
            left, right = place_txt.rsplit("·", 1)
            venue = left.strip().rstrip(",").strip()
            city_name = city_name or right.strip()
        city_id, loc = city_from_text(city_name, place_txt, venue)
        if not city_id:
            skipped += 1
            continue
        if not is_gallery_venue(venue, city_id):
            skipped += 1
            continue
        if not city_name:
            city_name = loc
        start_d = parse_one_date(meta.get("data-start"))
        end_d = parse_one_date(meta.get("data-end"))
        link_m = re.search(
            r'href="(https?://[^"]+)"[^>]*>Strona organizatora',
            body,
        )
        wstep = (meta.get("data-wstep") or "").strip().lower()
        free: bool | None = None
        if wstep in {"wolny", "darmowy", "bezplatny", "bezpłatny", "free", "1", "true"}:
            free = True
        elif wstep in {"platny", "płatny", "0", "false"}:
            free = False
        rec = make_exhibition(
            title=title,
            venue=normalize_venue(venue, city_id),
            city_id=city_id,
            city=loc or city_name,
            date_start=start_d,
            date_end=end_d,
            typ="czasowa",
            free=free,
            url=link_m.group(1) if link_m else "https://kultour.pl/kalendarz/",
            source="kultour.pl",
        )
        if rec and in_window(rec, start, end):
            events.append(rec)
    log(f"kultour.pl: {len(events)} wystaw w galeriach (pominięto {skipped})")
    if not events:
        raise RuntimeError("kultour.pl: brak wystaw galerii w wybranych miastach")
    return events


# ---------------------------------------------------------------------------
# Źródło: artinfo.pl
# ---------------------------------------------------------------------------

def _artinfo_list_urls() -> list[str]:
    urls: list[str] = []
    for kind in ("trwajace", "nadchodzace"):
        base = f"https://artinfo.pl/wydarzenia/{kind}"
        for page_no in range(1, 9):
            url = base if page_no == 1 else f"{base}?page={page_no}"
            urls.append(url)
    return urls


def _artinfo_list_cards(page: str) -> list[tuple[str, str, str, str]]:
    """Zwraca (href, venue, title, date_hint)."""
    cards = re.split(r'class="col-12 col-sm-6 col-lg-4 mb-3 mb-md-4"', page)
    out: list[tuple[str, str, str, str]] = []
    for body in cards[1:]:
        href_m = re.search(r'href="(/wydarzenia/[^"]+)"', body)
        ven_m = re.search(
            r'class="latest-events__gallery[^"]*"[^>]*>\s*<a[^>]*>(.*?)</a>',
            body,
            re.S,
        )
        title_m = re.search(
            r'class="latest-events__title[^"]*"[^>]*>\s*<a[^>]*>(.*?)</a>',
            body,
            re.S,
        )
        date_m = re.search(r'class="d-block latest-events__date[^"]*"[^>]*>(.*?)</span>\s*</span>', body, re.S)
        if not date_m:
            date_m = re.search(r'latest-events__date[^"]*"[^>]*>(.*?)</span>', body, re.S)
        href = href_m.group(1) if href_m else ""
        if not href or href.startswith("/wydarzenia/trwajace") or href.startswith("/wydarzenia/nadchodzace"):
            continue
        venue = strip_tags(ven_m.group(1) if ven_m else "")
        title = strip_tags(title_m.group(1) if title_m else "")
        date_hint = strip_tags(date_m.group(1) if date_m else "")
        if title and href:
            out.append((href, venue, title, date_hint))
    return out


def _artinfo_parse_detail(page: str, fallback_title: str, fallback_venue: str) -> dict[str, Any]:
    city_m = re.search(r'class="article-city[^"]*"[^>]*>(.*?)</span>', page, re.S)
    ven_m = re.search(r'class="article__gallery-name"[^>]*>(.*?)</div>', page, re.S)
    addr_m = re.search(r'class="article__gallery-address"[^>]*>(.*?)</div>', page, re.S)
    date_m = re.search(r'class="article__gallery-date-range"[^>]*>(.*?)</div>', page, re.S)
    title_m = re.search(r'class="article-title"[^>]*>(.*?)</h1>', page, re.S)
    title = strip_tags(title_m.group(1) if title_m else "") or fallback_title
    venue = strip_tags(ven_m.group(1) if ven_m else "") or fallback_venue
    city = strip_tags(city_m.group(1) if city_m else "")
    addr = strip_tags(addr_m.group(1) if addr_m else "")
    rng = strip_tags(date_m.group(1) if date_m else "")
    start_d, end_d = parse_range(rng)
    return {
        "title": title,
        "venue": venue,
        "city": city,
        "address": addr,
        "date_start": start_d,
        "date_end": end_d,
    }


def source_artinfo(start: date, end: date) -> list[dict[str, Any]]:
    seen: set[str] = set()
    listings: list[tuple[str, str, str, str]] = []
    for url in _artinfo_list_urls():
        try:
            page = fetch(url, timeout=45)
        except Exception as exc:  # noqa: BLE001
            log(f"artinfo.pl: pominięto {url} ({exc})")
            continue
        cards = _artinfo_list_cards(page)
        new = 0
        for href, venue, title, hint in cards:
            if href in seen:
                continue
            seen.add(href)
            listings.append((href, venue, title, hint))
            new += 1
        log(f"artinfo.pl: {url} nowych {new}")
        if new == 0 and "page=" in url:
            # dalsze strony tego rodzaju są puste
            # (nadchodzące i trwające i tak są osobno w liście URL)
            continue
    events: list[dict[str, Any]] = []
    skipped = 0
    for href, venue, title, hint in listings:
        # szybki odsiew oczywistych muzeów przed wejściem w szczegół
        if venue and is_blocked_venue(venue, title):
            skipped += 1
            continue
        url = abs_url(href, "https://artinfo.pl/")
        try:
            detail_html = fetch(url, timeout=40)
            det = _artinfo_parse_detail(detail_html, title, venue)
        except Exception as exc:  # noqa: BLE001
            log(f"artinfo.pl: szczegół {url} ({exc})")
            skipped += 1
            continue
        city_id, loc = city_from_text(det.get("city") or "", det.get("address") or "", det.get("venue") or "")
        if not city_id:
            skipped += 1
            continue
        ven = det.get("venue") or venue
        if not is_gallery_venue(ven, city_id):
            skipped += 1
            continue
        ds, de = det.get("date_start"), det.get("date_end")
        if not ds and not de and hint:
            # „Koniec: 03.12.2026” / „Start: …”
            hint_txt = re.sub(r"^(Koniec|Start|Początek)\s*:\s*", "", hint, flags=re.I)
            d = parse_one_date(hint_txt)
            if "koniec" in hint.lower():
                de = d
            else:
                ds = d
        rec = make_exhibition(
            title=det.get("title") or title,
            venue=normalize_venue(ven, city_id),
            city_id=city_id,
            city=loc or det.get("city") or "",
            date_start=ds,
            date_end=de,
            typ="czasowa",
            url=url,
            source="artinfo.pl",
        )
        if rec and in_window(rec, start, end):
            events.append(rec)
    log(f"artinfo.pl: {len(events)} wystaw w galeriach (pominięto {skipped})")
    if not events:
        raise RuntimeError("artinfo.pl: brak wystaw galerii w wybranych miastach")
    return events


# ---------------------------------------------------------------------------
# Strony galerii
# ---------------------------------------------------------------------------

def source_zacheta(start: date, end: date) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    urls = [
        "https://zacheta.art.pl/pl/wystawy",
        "https://zacheta.art.pl/pl/wystawy/nadchodzace",
        "https://zacheta.art.pl/pl/wystawy/upcoming",
    ]
    seen: set[str] = set()
    fetched_any = False
    for url in urls:
        try:
            page = fetch(url)
        except Exception as exc:  # noqa: BLE001
            log(f"Zachęta: pominięto {url} ({exc})")
            continue
        fetched_any = True
        items = re.findall(
            r'<li class="list-item is-exhibition[^"]*">(.*?)</li>',
            page,
            re.S,
        )
        for body in items:
            href_m = re.search(r'href="([^"]+)"', body)
            title_m = re.search(r'class="list-item-maintitle">(.*?)</div>', body, re.S)
            date_m = re.search(r'class="list-item-date">(.*?)</div>', body, re.S)
            venue_m = re.search(r'class="list-item-venue">(.*?)</div>', body, re.S)
            title = strip_tags(title_m.group(1) if title_m else "")
            href = abs_url(href_m.group(1) if href_m else "", url)
            if not title or href in seen:
                continue
            seen.add(href)
            ds, de = parse_range(strip_tags(date_m.group(1) if date_m else ""))
            venue = strip_tags(venue_m.group(1) if venue_m else "")
            if venue.endswith(" Zachęta") and "Narodowa Galeria" in venue:
                venue = venue[: -len(" Zachęta")].strip()
            if not venue or venue.lower() == "zachęta":
                venue = "Zachęta – Narodowa Galeria Sztuki"
            rec = make_exhibition(
                title=title,
                venue=normalize_venue(venue, "warszawa"),
                city_id="warszawa",
                city="Warszawa",
                date_start=ds,
                date_end=de,
                typ="czasowa",
                url=href or url,
                source="Zachęta",
            )
            if rec and in_window(rec, start, end):
                events.append(rec)
    log(f"Zachęta: {len(events)} wystaw w oknie")
    if not fetched_any:
        raise RuntimeError("Zachęta: nie udało się pobrać strony")
    if not events:
        raise RuntimeError("Zachęta: brak wystaw w wybranym okresie")
    return events


def source_csw(start: date, end: date) -> list[dict[str, Any]]:
    url = "https://u-jazdowski.pl/program/wystawy"
    page = fetch(url)
    blocks = re.findall(
        r'<div class="item-box event-box[^"]*">(.*?)(?=<div class="item-box event-box|$)',
        page,
        re.S,
    )
    events: list[dict[str, Any]] = []
    for body in blocks:
        href_m = re.search(r'href="([^"]+)"', body)
        title_m = re.search(r'class="title fs-30[^"]*">(.*?)</(?:div|h2|h3|p)>', body, re.S)
        if not title_m:
            title_m = re.search(r'class="title[^"]*">(.*?)</(?:div|h2|h3|p)>', body, re.S)
        date_m = re.search(r'class="event-box-meta-top[^"]*">(.*?)</div>', body, re.S)
        title = strip_tags(title_m.group(1) if title_m else "")
        href = abs_url(href_m.group(1) if href_m else "", url)
        ds, de = parse_range(strip_tags(date_m.group(1) if date_m else ""))
        rec = make_exhibition(
            title=title,
            venue="CSW Zamek Ujazdowski",
            city_id="warszawa",
            city="Warszawa",
            date_start=ds,
            date_end=de,
            typ="czasowa",
            url=href or url,
            source="CSW Zamek Ujazdowski",
        )
        if rec and in_window(rec, start, end):
            events.append(rec)
    log(f"CSW Zamek Ujazdowski: {len(events)} wystaw w oknie")
    if not events:
        raise RuntimeError("CSW: brak wystaw w wybranym okresie")
    return events


def source_bwa_wroclaw(start: date, end: date) -> list[dict[str, Any]]:
    url = "https://bwa.wroc.pl/rodzaj-wydarzenia/wystawa/"
    page = fetch(url)
    cards = re.findall(r'<li class="c-card">(.*?)</li>', page, re.S)
    events: list[dict[str, Any]] = []
    for body in cards:
        href_m = re.search(r'href="([^"]+)"', body)
        title_m = re.search(r'class="c-card__title">(.*?)</h2>', body, re.S)
        date_m = re.search(r'class="c-card__dates">(.*?)</p>', body, re.S)
        place_m = re.search(r'class="c-card__place">(.*?)</p>', body, re.S)
        if not place_m:
            place_m = re.search(r'class="c-card__[^"]*venue[^"]*">(.*?)</(?:p|div|span)>', body, re.S)
        title = strip_tags(title_m.group(1) if title_m else "")
        href = abs_url(href_m.group(1) if href_m else "", url)
        ds, de = parse_range(strip_tags(date_m.group(1) if date_m else ""))
        place = strip_tags(place_m.group(1) if place_m else "")
        venue = normalize_venue(place, "wroclaw") if place else "BWA Wrocław"
        if venue == place and place:
            venue = f"BWA Wrocław – {place}" if "bwa" not in fold(place) else place
        rec = make_exhibition(
            title=title,
            venue=venue,
            city_id="wroclaw",
            city="Wrocław",
            date_start=ds,
            date_end=de,
            typ="czasowa",
            url=href or url,
            source="BWA Wrocław",
        )
        if rec and in_window(rec, start, end):
            events.append(rec)
    log(f"BWA Wrocław: {len(events)} wystaw w oknie")
    if not events:
        raise RuntimeError("BWA Wrocław: brak wystaw w wybranym okresie")
    return events


def source_bwa_katowice(start: date, end: date) -> list[dict[str, Any]]:
    url = "https://bwa.katowice.pl/wystawy/"
    page = fetch(url)
    tiles = re.findall(r'<div class="m-tile\b[^"]*"(.*?)</div>\s*</div>', page, re.S)
    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    for body in tiles:
        href_m = re.search(r'href="([^"]+)"', body)
        title_m = re.search(r'class="m-tile__title">(.*?)</h3>', body, re.S)
        date_m = re.search(r'class="m-tile__date">(.*?)</span>', body, re.S)
        title = strip_tags(title_m.group(1) if title_m else "")
        href = abs_url(href_m.group(1) if href_m else "", url)
        if not title or href in seen:
            continue
        seen.add(href)
        ds, de = parse_range(strip_tags(date_m.group(1) if date_m else ""))
        rec = make_exhibition(
            title=title,
            venue="Galeria Sztuki Współczesnej BWA Katowice",
            city_id="katowice",
            city="Katowice",
            date_start=ds,
            date_end=de,
            typ="czasowa",
            url=href or url,
            source="BWA Katowice",
        )
        if rec and in_window(rec, start, end):
            events.append(rec)
    log(f"BWA Katowice: {len(events)} wystaw w oknie")
    if not events:
        raise RuntimeError("BWA Katowice: brak wystaw w wybranym okresie")
    return events


def source_arsenal(start: date, end: date) -> list[dict[str, Any]]:
    url = "https://arsenal.art.pl/wystawy/"
    page = fetch(url)
    cards = re.findall(r'<a class="gm-exhibition" href="([^"]+)">(.*?)</a>', page, re.S)
    # też paginacja
    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    pages = [page]
    next_m = re.search(r'href="(https://arsenal\.art\.pl/wystawy/page/\d+/)"', page)
    if next_m:
        try:
            pages.append(fetch(next_m.group(1)))
        except Exception as exc:  # noqa: BLE001
            log(f"Arsenał: pominięto kolejną stronę ({exc})")
    for pg in pages:
        cards = re.findall(r'<a class="gm-exhibition" href="([^"]+)"\s*>(.*?)</a>', pg, re.S)
        for href, body in cards:
            href = abs_url(href, url)
            if href in seen:
                continue
            seen.add(href)
            title_m = re.search(r'class="gm-exhibition__title">(.*?)</h3>', body, re.S)
            title = strip_tags(title_m.group(1) if title_m else "")
            date_m = re.search(r'class="gm-exhibition__dates">(.*?)</p>', body, re.S)
            ds, de = parse_range(strip_tags(date_m.group(1) if date_m else ""))
            rec = make_exhibition(
                title=title,
                venue="Galeria Miejska Arsenał",
                city_id="poznan",
                city="Poznań",
                date_start=ds,
                date_end=de,
                typ="czasowa",
                url=href,
                source="Galeria Miejska Arsenał",
            )
            if rec and in_window(rec, start, end):
                events.append(rec)
    log(f"Galeria Miejska Arsenał: {len(events)} wystaw w oknie")
    if not events:
        raise RuntimeError("Arsenał: brak wystaw w wybranym okresie")
    return events


def source_galeria_miejska_wroclaw(start: date, end: date) -> list[dict[str, Any]]:
    url = "https://galeriamiejska.pl/category/aktualne/"
    try:
        page = fetch(url)
    except Exception:
        page = fetch("https://galeriamiejska.pl/category/aktualne-wydarzenia/")
    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    # typowe wpisy WP: <article> z tytułem i datą w treści
    articles = re.findall(r"<article\b[^>]*>(.*?)</article>", page, re.S | re.I)
    if not articles:
        articles = re.findall(r'<h2 class="[^"]*entry-title[^"]*">(.*?)</h2>', page, re.S)
        # fallback: linki do wpisów + pobliski tekst
        blocks = re.findall(
            r'<h2[^>]*>\s*<a href="(https://galeriamiejska.pl/[^"]+)"[^>]*>(.*?)</a>\s*</h2>(.{0,600})',
            page,
            re.S,
        )
        for href, title_h, rest in blocks:
            title = strip_tags(title_h)
            if not title or href in seen:
                continue
            seen.add(href)
            ds, de = parse_range(strip_tags(rest))
            rec = make_exhibition(
                title=title,
                venue="Galeria Miejska we Wrocławiu",
                city_id="wroclaw",
                city="Wrocław",
                date_start=ds,
                date_end=de,
                typ="czasowa",
                url=href,
                source="Galeria Miejska we Wrocławiu",
            )
            if rec and in_window(rec, start, end):
                events.append(rec)
        log(f"Galeria Miejska we Wrocławiu: {len(events)} wystaw w oknie")
        if not events:
            raise RuntimeError("Galeria Miejska we Wrocławiu: brak wystaw z datami")
        return events
    for body in articles:
        href_m = re.search(r'href="(https://galeriamiejska.pl/[^"]+)"', body)
        title_m = re.search(r'<h[12][^>]*>(.*?)</h[12]>', body, re.S)
        title = strip_tags(title_m.group(1) if title_m else "")
        href = href_m.group(1) if href_m else ""
        if not title or not href or href in seen:
            continue
        seen.add(href)
        ds, de = parse_range(strip_tags(body))
        rec = make_exhibition(
            title=title,
            venue="Galeria Miejska we Wrocławiu",
            city_id="wroclaw",
            city="Wrocław",
            date_start=ds,
            date_end=de,
            typ="czasowa",
            url=href,
            source="Galeria Miejska we Wrocławiu",
        )
        if rec and in_window(rec, start, end):
            events.append(rec)
    log(f"Galeria Miejska we Wrocławiu: {len(events)} wystaw w oknie")
    if not events:
        raise RuntimeError("Galeria Miejska we Wrocławiu: brak wystaw w wybranym okresie")
    return events


def _wp_posts_as_exhibitions(
    api: str,
    *,
    venue: str,
    city_id: str,
    city: str,
    source: str,
    start: date,
    end: date,
    base: str = "",
) -> list[dict[str, Any]]:
    url = api if "per_page" in api else (api + ("&" if "?" in api else "?") + "per_page=20")
    data = fetch_json(url)
    if not isinstance(data, list):
        raise RuntimeError(f"{source}: nieoczekiwany kształt WP API")
    events: list[dict[str, Any]] = []
    for post in data:
        title = strip_tags(str((post.get("title") or {}).get("rendered") or post.get("title") or ""))
        href = (post.get("link") or "").strip()
        content = strip_tags(str((post.get("content") or {}).get("rendered") or post.get("excerpt", {}).get("rendered") or ""))
        ds, de = parse_range(content[:500])
        rec = make_exhibition(
            title=title,
            venue=venue,
            city_id=city_id,
            city=city,
            date_start=ds,
            date_end=de,
            typ="czasowa",
            url=href or base,
            source=source,
        )
        if rec and in_window(rec, start, end):
            events.append(rec)
    return events


def source_test(start: date, end: date) -> list[dict[str, Any]]:
    url = "https://www.galeriatest.pl/wystawy/"
    page = fetch(url)
    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    blocks = re.findall(
        r'<a href="(https://www\.galeriatest\.pl/wystawy/[^"]+)"[^>]*>(.*?)</a>',
        page,
        re.S,
    )
    for href, body in blocks:
        if href.rstrip("/") == url.rstrip("/") or href in seen:
            continue
        title = strip_tags(body)
        if not title or title.lower() in {"wystawy", "czytaj dalej", "więcej"}:
            continue
        seen.add(href)
        # data często jest obok karty – spróbuj znaleźć sąsiedni fragment
        idx = page.find(href)
        nearby = strip_tags(page[max(0, idx - 200): idx + 800])
        ds, de = parse_range(nearby)
        rec = make_exhibition(
            title=title,
            venue="Galeria Test",
            city_id="warszawa",
            city="Warszawa",
            date_start=ds,
            date_end=de,
            typ="czasowa",
            url=href,
            source="Galeria Test",
        )
        if rec and in_window(rec, start, end):
            events.append(rec)
    log(f"Galeria Test: {len(events)} wystaw w oknie")
    if not events:
        raise RuntimeError("Galeria Test: brak wystaw z datami")
    return events


def source_xx1(start: date, end: date) -> list[dict[str, Any]]:
    url = "https://www.galeriaxx1.pl/"
    page = fetch(url)
    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    # aktualne wystawy zwykle na stronie głównej
    blocks = re.findall(
        r'<a href="(https://www\.galeriaxx1\.pl/wystawy/[^"]+)"[^>]*>(.*?)</a>',
        page,
        re.S,
    )
    for href, body in blocks:
        if re.search(r"/wystawy/\d{4}", href) or href.rstrip("/").endswith("/wystawy"):
            continue
        title = strip_tags(body)
        if not title or len(title) < 4 or href in seen:
            continue
        seen.add(href)
        idx = page.find(href)
        nearby = strip_tags(page[max(0, idx - 200): idx + 900])
        ds, de = parse_range(nearby)
        rec = make_exhibition(
            title=title,
            venue="Galeria XX1",
            city_id="warszawa",
            city="Warszawa",
            date_start=ds,
            date_end=de,
            typ="czasowa",
            url=href,
            source="Galeria XX1",
        )
        if rec and in_window(rec, start, end):
            events.append(rec)
    log(f"Galeria XX1: {len(events)} wystaw w oknie")
    if not events:
        raise RuntimeError("Galeria XX1: brak wystaw z datami")
    return events


def source_kordegarda(start: date, end: date) -> list[dict[str, Any]]:
    url = "https://nck.pl/kordegarda/wystawy"
    page = fetch(url)
    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    blocks = re.findall(
        r'href="(/kordegarda/wystawy/[^"]+)"[^>]*>(.*?)</a>',
        page,
        re.S,
    )
    for href, body in blocks:
        href = abs_url(href, "https://nck.pl")
        if href.rstrip("/") == url.rstrip("/") or "wydarzenia" in href or href in seen:
            continue
        title = strip_tags(body)
        if not title or len(title) < 4:
            continue
        seen.add(href)
        idx = page.find(href)
        nearby = strip_tags(page[max(0, idx - 250): idx + 900])
        ds, de = parse_range(nearby)
        rec = make_exhibition(
            title=title,
            venue="Kordegarda. Galeria NCK",
            city_id="warszawa",
            city="Warszawa",
            date_start=ds,
            date_end=de,
            typ="czasowa",
            url=href,
            source="Kordegarda",
        )
        if rec and in_window(rec, start, end):
            events.append(rec)
    log(f"Kordegarda: {len(events)} wystaw w oknie")
    if not events:
        raise RuntimeError("Kordegarda: brak wystaw z datami")
    return events


def source_13muz(start: date, end: date) -> list[dict[str, Any]]:
    url = "https://13muz.eu/wp-json/tribe/events/v1/events?per_page=50&start_date=" + start.isoformat()
    data = fetch_json(url)
    raw = data.get("events") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        raise RuntimeError("13 Muz: nieoczekiwany kształt API")
    events: list[dict[str, Any]] = []
    for ev in raw:
        title = html.unescape(str(ev.get("title") or "")).strip()
        href = (ev.get("url") or "").strip()
        # tylko wystawy / wydarzenia galerii
        blob = fold(title + " " + strip_tags(str(ev.get("description") or ev.get("excerpt") or "")))
        cats = ev.get("categories") or []
        cat_txt = fold(" ".join(
            (c.get("name") if isinstance(c, dict) else str(c)) for c in cats
        ))
        if not any(w in blob or w in cat_txt or w in fold(title) for w in ("wystaw", "galeria", "wernisaz", "wernisaż")):
            continue
        ds = parse_one_date((ev.get("start_date") or "")[:10])
        de = parse_one_date((ev.get("end_date") or "")[:10])
        rec = make_exhibition(
            title=re.sub(r"^\d{2}\.\d{2}\.\s*/\s*", "", title).strip(),
            venue="Miejska Galeria Sztuki 13 Muz",
            city_id="szczecin",
            city="Szczecin",
            date_start=ds,
            date_end=de,
            typ="czasowa",
            url=href or "https://13muz.eu/wystawy/",
            source="13 Muz",
        )
        if rec and in_window(rec, start, end):
            events.append(rec)
    log(f"13 Muz: {len(events)} wystaw w oknie")
    if not events:
        raise RuntimeError("13 Muz: brak wystaw w API")
    return events


# ---------------------------------------------------------------------------
# Scalanie i zapis
# ---------------------------------------------------------------------------

TITLE_STOP = {
    "wystawa", "wystawy", "wystawe", "czasowa", "czasowe", "czasowy",
    "galeria", "muzeum", "pokaz", "zapowiedz", "kolekcja", "odslona",
}


def similar(left: str, right: str) -> bool:
    a, b = fold(left), fold(right)
    if not a or not b:
        return False
    if a == b:
        return True
    if a in b or b in a:
        return abs(len(a) - len(b)) <= 24 or min(len(a), len(b)) >= 16
    if SequenceMatcher(None, a, b).ratio() >= 0.8:
        return True
    wa, wb = set(a.split()), set(b.split())
    if not wa or not wb:
        return False
    inter = len(wa & wb)
    return inter >= 3 and inter / min(len(wa), len(wb)) >= 0.7


def distinctive_tokens(title: str) -> set[str]:
    return {t for t in fold(title).split() if len(t) >= 4 and t not in TITLE_STOP}


def same_dates(a: dict[str, Any], b: dict[str, Any]) -> bool:
    ds_a, de_a = a.get("date_start") or "", a.get("date_end") or ""
    ds_b, de_b = b.get("date_start") or "", b.get("date_end") or ""
    if not ds_a or not ds_b:
        return False
    return ds_a == ds_b and de_a == de_b


def compact(value: str) -> str:
    return fold(value).replace(" ", "")


def venue_close(left: str, right: str) -> bool:
    va, vb = fold(left), fold(right)
    if not va or not vb or va in vb or vb in va or similar(left, right):
        return True
    ca, cb = compact(left), compact(right)
    if not ca or not cb:
        return True
    if ca == cb or (len(ca) >= 8 and ca in cb) or (len(cb) >= 8 and cb in ca):
        return True
    return False


def dates_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    a_s = parse_one_date(a.get("date_start"))
    a_e = parse_one_date(a.get("date_end")) or a_s
    b_s = parse_one_date(b.get("date_start"))
    b_e = parse_one_date(b.get("date_end")) or b_s
    if not (a_s and b_s and a_e and b_e):
        return True
    return not (a_e < b_s or b_e < a_s)


def is_duplicate(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a.get("city_id") != b.get("city_id"):
        return False
    title_a, title_b = a.get("title") or "", b.get("title") or ""
    if similar(title_a, title_b):
        title_ok = True
    elif same_dates(a, b) and len(distinctive_tokens(title_a) & distinctive_tokens(title_b)) >= 2:
        title_ok = True
    else:
        title_ok = False
    if not title_ok:
        return False
    return venue_close(a.get("venue") or "", b.get("venue") or "") and dates_overlap(a, b)


def url_quality(url: str, venue: str = "") -> int:
    url = (url or "").strip()
    if not url:
        return 0
    parsed = urllib.parse.urlparse(url)
    host = (parsed.netloc or "").lower().removeprefix("www.")
    path = (parsed.path or "").lower()
    full = host + path
    score = 1
    if any(s in full for s in ("/news/", "/kalendarz", "artinfo.pl/", "bywa.my/", "kultour.pl/")):
        score -= 2
    if path.rstrip("/") in ("", "/wystawy", "/wystawy/home", "/pl/pl-wystawy"):
        score -= 1
    if any(s in path for s in ("/wystaw", "/program/", "/wydarzenie/", "/wydarzenia/")):
        score += 2
    ven, ho = compact(venue), compact(host.split(".")[0] if host else "")
    if ho and len(ho) >= 5 and ven and (ho in ven or ven[:8] in ho or ven in compact(host)):
        score += 3
    return score


def better(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    ra = SOURCE_RANK.get(a.get("source") or "", 1)
    rb = SOURCE_RANK.get(b.get("source") or "", 1)
    winner, loser = (a, b) if ra >= rb else (b, a)
    out = dict(winner)
    for key in ("venue", "date_start", "date_end"):
        if not out.get(key) and loser.get(key):
            out[key] = loser[key]
    if len(loser.get("venue") or "") > len(out.get("venue") or "") + 8:
        out["venue"] = loser["venue"]
    qa, qb = url_quality(out.get("url") or "", out.get("venue") or ""), url_quality(loser.get("url") or "", out.get("venue") or "")
    if not out.get("url") or qb > qa:
        if loser.get("url"):
            out["url"] = loser["url"]
    if out.get("free") is None and loser.get("free") is not None:
        out["free"] = loser["free"]
    if len(loser.get("title") or "") > len(out.get("title") or "") + 8:
        if rb >= ra:
            out["title"] = loser["title"]
    return out


def merge_events(groups: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for group in groups:
        for item in group:
            found = None
            for i, existing in enumerate(merged):
                if is_duplicate(existing, item):
                    found = i
                    break
            if found is None:
                merged.append(item)
            else:
                merged[found] = better(merged[found], item)

    def sort_key(e: dict[str, Any]) -> tuple:
        ds = e.get("date_start") or "9999-99-99"
        de = e.get("date_end") or "9999-99-99"
        return (ds, de, e.get("city_id") or "", fold(e.get("title") or ""))

    merged.sort(key=sort_key)
    return merged


def previous_by_source(payload: Any) -> dict[str, list[dict[str, Any]]]:
    if not isinstance(payload, dict):
        return {}
    out: dict[str, list[dict[str, Any]]] = {}
    for ev in payload.get("events") or []:
        if not isinstance(ev, dict):
            continue
        src = ev.get("source") or ""
        out.setdefault(src, []).append(ev)
    return out


def keep_future(events: list[dict[str, Any]], start: date, end: date) -> list[dict[str, Any]]:
    return [e for e in events if in_window(e, start, end)]


def fetch_or_previous(
    name: str,
    loader,
    previous: list[dict[str, Any]],
    start: date,
    end: date,
    stale: list[str],
) -> list[dict[str, Any]]:
    try:
        events = loader()
        log(f"OK  {name}: {len(events)}")
        return events
    except Exception as exc:  # noqa: BLE001
        kept = keep_future(previous, start, end)
        log(f"BŁĄD {name}: {exc}. Zostawiam {len(kept)} wcześniejszych rekordów.")
        if kept:
            stale.append(name)
        return kept


def write_csv(events: list[dict[str, Any]]) -> None:
    os.makedirs(DATA, exist_ok=True)
    fields = ["title", "venue", "city", "city_id", "date_start", "date_end", "type", "free", "url", "source"]
    with open(CSV_PATH, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for e in events:
            row = {k: e.get(k, "") for k in fields}
            if row["free"] is True:
                row["free"] = "1"
            elif row["free"] is False:
                row["free"] = "0"
            else:
                row["free"] = ""
            w.writerow(row)


def main() -> int:
    os.makedirs(DATA, exist_ok=True)
    load_galleries()
    start = today()
    end = start + timedelta(days=HORIZON_DAYS)
    previous = previous_by_source(
        json.loads(open(JSON_PATH, encoding="utf-8").read()) if os.path.exists(JSON_PATH) else {}
    )
    stale: list[str] = []

    sources = [
        ("artinfo.pl", lambda: source_artinfo(start, end)),
        ("bywa.my", lambda: source_bywamy(start, end)),
        ("kultour.pl", lambda: source_kultour(start, end)),
        ("Zachęta", lambda: source_zacheta(start, end)),
        ("CSW Zamek Ujazdowski", lambda: source_csw(start, end)),
        ("BWA Wrocław", lambda: source_bwa_wroclaw(start, end)),
        ("BWA Katowice", lambda: source_bwa_katowice(start, end)),
        ("Galeria Miejska Arsenał", lambda: source_arsenal(start, end)),
        ("Galeria Miejska we Wrocławiu", lambda: source_galeria_miejska_wroclaw(start, end)),
        ("Kordegarda", lambda: source_kordegarda(start, end)),
        ("Galeria Test", lambda: source_test(start, end)),
        ("Galeria XX1", lambda: source_xx1(start, end)),
        ("13 Muz", lambda: source_13muz(start, end)),
    ]

    groups: list[list[dict[str, Any]]] = []
    ok: list[str] = []
    failed: list[str] = []
    for name, loader in sources:
        evs = fetch_or_previous(name, loader, previous.get(name) or [], start, end, stale)
        if evs and name not in stale:
            ok.append(name)
        elif name in stale:
            failed.append(name)
        elif not evs:
            failed.append(name)
        groups.append(evs)

    events = merge_events(groups)
    now = datetime.now(TZ).isoformat(timespec="seconds")
    farthest = end
    for e in events:
        de = parse_one_date(e.get("date_end"))
        ds = parse_one_date(e.get("date_start"))
        if de and de > farthest:
            farthest = de
        elif ds and ds > farthest:
            farthest = ds

    payload = {
        "updated_at": now,
        "date_from": start.isoformat(),
        "date_to": farthest.isoformat(),
        "cities": [{"id": c["id"], "name": c["name"]} for c in CITIES],
        "events": events,
        "sources_ok": ok,
        "sources_failed": failed,
        "stale_sources": stale,
    }
    with open(JSON_PATH, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    write_csv(events)

    counts: dict[str, int] = {c["id"]: 0 for c in CITIES}
    now_c = upc = 0
    for e in events:
        counts[e["city_id"]] = counts.get(e["city_id"], 0) + 1
        ds = parse_one_date(e.get("date_start"))
        de = parse_one_date(e.get("date_end"))
        if ds and ds > start:
            upc += 1
        elif de is None or de >= start:
            now_c += 1
    log(
        f"Zapisano {len(events)} wystaw w galeriach "
        f"(trwają {now_c}, wkrótce {upc}) do {farthest.isoformat()}."
    )
    for c in CITIES:
        log(f"  {c['name']}: {counts[c['id']]}")
    if failed:
        log("Źródła, które tym razem nie dały nowych danych:", ", ".join(failed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
