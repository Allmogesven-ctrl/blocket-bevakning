#!/usr/bin/env python3
"""Bevakar Blocket-sökningar och skickar notis via ntfy när nya annonser dyker upp.

Python 3.11+ utan externa paket.

Bevakningarna kommer från Google-kalkylarket via Apps Script (miljövariabeln BEVAKNINGAR_JSON)
och sparas i bevakningar.json. Utan BEVAKNINGAR_JSON används senast sparade bevakningar.json.

Notiser går till ntfy-ämnet <NTFY_TOPIC>-<kategori>. Fel och systemmeddelanden går till <NTFY_TOPIC>.

Användning:
    python blocket_bevakning.py                    # vanlig körning
    python blocket_bevakning.py --torr             # hämta och visa, skicka och spara inget
    python blocket_bevakning.py --test-notis       # testnotis till systemämnet
    python blocket_bevakning.py --test-notis Möbler    # testnotis till kategorin Möbler
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

MAPP = Path(__file__).resolve().parent
KONFIG = MAPP / "bevakningar.json"
TILLSTAND = MAPP / "sedda.json"

API = "https://www.blocket.se/recommerce/forsale/search/api/search/SEARCH_ID_BAP_COMMON"
SOKVAG = "/recommerce/forsale/search"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
GLOM_EFTER_DAGAR = 365   # sedda id:n rensas efter så här lång tid
MAX_ENSKILDA_NOTISER = 5  # fler nya annonser än så blir en samlingsnotis
PAUS_MELLAN_ANROP = 2.0   # sekunder mellan anrop till Blocket
FEL_I_RAD_FORE_NOTIS = 3  # enstaka fel (t.ex. tillfälliga 403) ger ingen notis


class BevakningsFel(Exception):
    """Något gick fel med en bevakning: Blocket svarade fel eller svaret gick inte att tolka."""


# ---------------------------------------------------------------- konfiguration

def kategori_slug(kategori: str) -> str:
    """'Bildäck' -> 'bildack'. Samma regel som i Apps Script-koden."""
    text = kategori.casefold().translate(str.maketrans("åäöéèüæø", "aaoeeuao"))
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def api_url(sok_url: str) -> str:
    """Översätter en kopierad Blocket-sök-URL till motsvarande JSON-API-anrop."""
    delar = urllib.parse.urlsplit(sok_url.strip())
    if delar.hostname not in ("www.blocket.se", "blocket.se") or delar.path.rstrip("/") != SOKVAG:
        raise ValueError(
            f"URL:en måste vara en sökning under https://www.blocket.se{SOKVAG}: {sok_url}"
        )
    parametrar = [
        (k, v) for k, v in urllib.parse.parse_qsl(delar.query, keep_blank_values=False)
        if k not in ("sort", "page")
    ]
    parametrar.append(("sort", "PUBLISHED_DESC"))
    return API + "?" + urllib.parse.urlencode(parametrar)


def validera_bevakningar(data) -> list[dict]:
    if not isinstance(data, dict) or not isinstance(data.get("bevakningar"), list):
        raise ValueError("förväntade {\"bevakningar\": [...]}")
    lista, namn_sedda = [], set()
    for b in data["bevakningar"]:
        if not isinstance(b, dict):
            raise ValueError(f"ogiltig bevakning: {b!r}")
        namn = str(b.get("namn") or "").strip()
        kategori = str(b.get("kategori") or "").strip()
        url = str(b.get("url") or "").strip()
        if not namn or not url:
            raise ValueError(f"varje bevakning måste ha namn och url: {b}")
        if not kategori_slug(kategori):
            raise ValueError(f"'{namn}' saknar giltig kategori")
        if namn in namn_sedda:
            raise ValueError(f"namnet '{namn}' finns flera gånger")
        namn_sedda.add(namn)
        api_url(url)
        ny = {"namn": namn, "kategori": kategori, "url": url}
        for falt in ("min_pris", "max_pris"):
            varde = b.get(falt)
            if varde is not None:
                if isinstance(varde, bool) or not isinstance(varde, (int, float)):
                    raise ValueError(f"'{namn}': {falt} måste vara ett tal")
                ny[falt] = varde
        for falt in ("uteslut", "kravord"):
            ord_lista = b.get(falt) or []
            if not isinstance(ord_lista, list) or not all(isinstance(o, str) for o in ord_lista):
                raise ValueError(f"'{namn}': {falt} måste vara en lista med ord")
            ord_lista = [o.strip() for o in ord_lista if o.strip()]
            if ord_lista:
                ny[falt] = ord_lista
        lista.append(ny)
    return lista


def las_konfig(torr: bool) -> tuple[list[dict], str | None]:
    """Returnerar (bevakningar, fel). Felet gäller indata från kalkylarket, då används sparad fil."""
    fel = None
    fran_arket = os.environ.get("BEVAKNINGAR_JSON", "").strip()
    if fran_arket:
        try:
            lista = validera_bevakningar(json.loads(fran_arket))
            if not torr:
                skriv_json(KONFIG, {"bevakningar": lista})
            return lista, None
        except ValueError as e:  # json.JSONDecodeError är också ValueError
            fel = f"Bevakningarna från kalkylarket var ogiltiga ({e}). Använder senast sparade."
    with KONFIG.open(encoding="utf-8") as f:
        return validera_bevakningar(json.load(f)), fel


# ---------------------------------------------------------------- tillstånd

def skriv_json(sokvag: Path, data: dict) -> None:
    """Skriver bara om innehållet ändrats, så att git inte ser onödiga ändringar."""
    text = json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if sokvag.exists() and sokvag.read_text(encoding="utf-8") == text:
        return
    tmp = sokvag.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(sokvag)


def las_tillstand() -> dict:
    if not TILLSTAND.exists():
        return {"bevakningar": {}, "fel": {}}
    with TILLSTAND.open(encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("bevakningar", {})
    data.setdefault("fel", {})
    return data


# ---------------------------------------------------------------- Blocket

def hamta(url: str) -> dict:
    """Hämtar JSON från Blocket. Ett nytt försök vid nätverksfel, 403, 429 eller 5xx."""
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Accept-Language": "sv-SE,sv;q=0.9",
    })
    senaste_fel = None
    for forsok in range(2):
        if forsok:
            time.sleep(10)
        try:
            with urllib.request.urlopen(req, timeout=30) as svar:
                typ = svar.headers.get("Content-Type", "")
                kropp = svar.read()
            if "json" not in typ:
                raise BevakningsFel(f"Blocket svarade med {typ or 'okänd typ'} i stället för JSON.")
            try:
                return json.loads(kropp)
            except json.JSONDecodeError as e:
                raise BevakningsFel(f"Svaret från Blocket var inte giltig JSON ({e}).") from e
        except urllib.error.HTTPError as e:
            senaste_fel = BevakningsFel(f"Blocket svarade HTTP {e.code} {e.reason}.")
            print(f"  HTTP {e.code} från Blocket (försök {forsok + 1}): "
                  f"{e.read()[:200]!r}", file=sys.stderr)
            if e.code < 500 and e.code not in (403, 429):
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            senaste_fel = BevakningsFel(f"Kunde inte nå Blocket: {getattr(e, 'reason', e)}.")
    raise senaste_fel


def tolka(data: dict) -> list[dict]:
    """Plockar ut annonserna och kontrollerar att svaret ser ut som väntat."""
    if not isinstance(data, dict) or not isinstance(data.get("docs"), list) \
            or not isinstance(data.get("metadata"), dict):
        raise BevakningsFel("Svaret saknar 'docs' eller 'metadata'. Har Blocket ändrat API:t?")
    traffar = (data["metadata"].get("result_size") or {}).get("match_count")
    annonser = []
    for doc in data["docs"]:
        if not isinstance(doc, dict) or not doc.get("id"):
            continue
        pris = (doc.get("price") or {}).get("amount")
        annonser.append({
            "id": str(doc["id"]),
            "rubrik": str(doc.get("heading") or "(utan rubrik)"),
            "pris": pris if isinstance(pris, (int, float)) else None,
            "plats": doc.get("location") or "",
            "url": doc.get("canonical_url")
                   or f"https://www.blocket.se/recommerce/forsale/item/{doc['id']}",
            "bild": (doc.get("image") or {}).get("url"),
        })
    if data["docs"] and not annonser:
        raise BevakningsFel("Svaret innehöll annonser men ingen gick att tolka.")
    if isinstance(traffar, int) and traffar > 0 and not annonser:
        raise BevakningsFel(f"Blocket rapporterar {traffar} träffar men inga annonser kom med.")
    return annonser


def matchar(annons: dict, b: dict) -> bool:
    """Skriptets egna filter ovanpå Blockets sökning. Gäller bara rubriken."""
    rubrik = annons["rubrik"].casefold()
    min_pris, max_pris = b.get("min_pris"), b.get("max_pris")
    if min_pris is not None or max_pris is not None:
        if annons["pris"] is None:
            return False
        if min_pris is not None and annons["pris"] < min_pris:
            return False
        if max_pris is not None and annons["pris"] > max_pris:
            return False
    if any(ord.casefold() in rubrik for ord in b.get("uteslut", [])):
        return False
    if not all(ord.casefold() in rubrik for ord in b.get("kravord", [])):
        return False
    return True


# ---------------------------------------------------------------- ntfy

def amnesnamn(kategori: str | None) -> str:
    prefix = os.environ.get("NTFY_TOPIC", "").strip()
    if not prefix or not kategori:
        return prefix
    return f"{prefix}-{kategori_slug(kategori)}"


def skicka_notis(titel: str, text: str, *, kategori: str | None = None, klick: str | None = None,
                 bild: str | None = None, taggar: list[str] | None = None, prioritet: int = 3,
                 torr: bool = False) -> None:
    """Skickar till kategorins ämne, eller till systemämnet om kategori saknas."""
    topic = amnesnamn(kategori)
    if torr or not topic:
        orsak = "torrkörning" if torr else "NTFY_TOPIC saknas"
        mal = f"-{kategori_slug(kategori)}" if kategori else "(system)"
        print(f"  [notis till {topic or mal}, ej skickad: {orsak}] {titel} | {text}"
              + (f" | {klick}" if klick else ""))
        return
    meddelande = {"topic": topic, "title": titel, "message": text, "priority": prioritet}
    if klick:
        meddelande["click"] = klick
    if bild and bild_finns(bild):
        meddelande["attach"] = bild
        meddelande["filename"] = "bild.jpg"
    if taggar:
        meddelande["tags"] = taggar
    req = urllib.request.Request(
        NTFY_SERVER.rstrip("/") + "/",
        data=json.dumps(meddelande).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as svar:
        svar.read()


def bild_finns(url: str) -> bool:
    """Kontrollerar att bilden går att hämta innan den bifogas, så att notisen
    hellre saknar bild än visar en misslyckad nedladdning."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=10) as svar:
            return svar.headers.get("Content-Type", "").startswith("image/")
    except Exception as e:
        print(f"  Bilden gick inte att hämta, skickas utan bild: {url} ({e})", file=sys.stderr)
        return False


def pris_text(pris) -> str:
    return "pris saknas" if pris is None else f"{pris:,.0f} kr".replace(",", " ")


def notifiera_nya(b: dict, nya: list[dict], torr: bool) -> None:
    namn, kategori = b["namn"], b["kategori"]
    if len(nya) <= MAX_ENSKILDA_NOTISER:
        for i, a in enumerate(nya):
            if i:
                time.sleep(2)  # så att telefonen inte laddar ner flera bilder samtidigt
            skicka_notis(
                f"{namn}: {a['rubrik']}",
                f"{pris_text(a['pris'])} · {a['plats']}",
                kategori=kategori, klick=a["url"], bild=a["bild"], taggar=["mag"], torr=torr,
            )
    else:
        rader = [f"• {a['rubrik']} ({pris_text(a['pris'])}, {a['plats']})" for a in nya[:15]]
        if len(nya) > 15:
            rader.append(f"… och {len(nya) - 15} till")
        skicka_notis(f"{namn}: {len(nya)} nya annonser", "\n".join(rader),
                     kategori=kategori, klick=nya[0]["url"], taggar=["mag"], torr=torr)


# ---------------------------------------------------------------- huvudflöde

def kor_bevakning(b: dict, tillstand: dict, torr: bool) -> None:
    namn = b["namn"]
    annonser = tolka(hamta(api_url(b["url"])))
    idag = dt.date.today().isoformat()

    post = tillstand["bevakningar"].get(namn)
    if post is None:
        # Första körningen: registrera det som redan finns utan att notifiera.
        tillstand["bevakningar"][namn] = {"sedda": {a["id"]: idag for a in annonser}}
        print(f"{namn}: ny bevakning, {len(annonser)} befintliga annonser registrerade.")
        skicka_notis(f"Bevakning startad: {namn}",
                     f"{len(annonser)} befintliga annonser registrerade. "
                     f"Nya annonser kommer i kategorin {b['kategori']}.",
                     kategori=b["kategori"], klick=b["url"], taggar=["white_check_mark"],
                     prioritet=2, torr=torr)
        return

    sedda = post["sedda"]
    nya = [a for a in annonser if a["id"] not in sedda]
    for a in nya:
        sedda[a["id"]] = idag  # även filtrerade, så att de inte dyker upp senare
    traffar = [a for a in nya if matchar(a, b)]
    print(f"{namn}: {len(annonser)} hämtade, {len(nya)} nya, {len(traffar)} matchar filtret.")
    for a in traffar:
        print(f"  + {a['rubrik']} | {pris_text(a['pris'])} | {a['plats']} | {a['url']}")
    if traffar:
        notifiera_nya(b, traffar, torr)


def rensa_gamla(tillstand: dict, aktiva_namn: set[str]) -> None:
    for namn in list(tillstand["bevakningar"]):
        if namn not in aktiva_namn:
            del tillstand["bevakningar"][namn]
    for namn in list(tillstand["fel"]):
        if namn not in aktiva_namn and namn != "_konfig":
            del tillstand["fel"][namn]
    grans = (dt.date.today() - dt.timedelta(days=GLOM_EFTER_DAGAR)).isoformat()
    for post in tillstand["bevakningar"].values():
        post["sedda"] = {i: d for i, d in post["sedda"].items() if d >= grans}


def hantera_felstatus(tillstand: dict, nyckel: str, fel: str | None, torr: bool) -> None:
    """Felnotis till systemämnet när något har varit trasigt flera körningar i rad,
    och när det fungerar igen. Fel i bevakningslistan notifieras direkt."""
    post = tillstand["fel"].get(nyckel)
    if isinstance(post, str):  # äldre format: felet var redan notifierat
        post = {"meddelande": post, "i_rad": FEL_I_RAD_FORE_NOTIS, "notifierat": True}
    etikett = "bevakningslistan" if nyckel == "_konfig" else nyckel
    grans = 1 if nyckel == "_konfig" else FEL_I_RAD_FORE_NOTIS
    if fel:
        post = post or {"meddelande": fel, "i_rad": 0, "notifierat": False}
        post["i_rad"] += 1
        if post["i_rad"] >= grans and (not post["notifierat"] or fel != post["meddelande"]):
            skicka_notis(f"Bevakningsfel: {etikett}", fel, taggar=["warning"], prioritet=4, torr=torr)
            post["notifierat"] = True
        post["meddelande"] = fel
        tillstand["fel"][nyckel] = post
    elif post:
        if post["notifierat"]:
            skicka_notis(f"Fungerar igen: {etikett}", "Bevakningen fungerar som vanligt.",
                         taggar=["white_check_mark"], prioritet=2, torr=torr)
        del tillstand["fel"][nyckel]


def main() -> int:
    for strom in (sys.stdout, sys.stderr):
        strom.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--torr", action="store_true", help="hämta och visa, men skicka och spara inget")
    p.add_argument("--test-notis", nargs="?", const="", metavar="KATEGORI",
                   help="skicka en testnotis (till kategorin om den anges) och avsluta")
    arg = p.parse_args()

    if arg.test_notis is not None:
        if not os.environ.get("NTFY_TOPIC"):
            print("Sätt miljövariabeln NTFY_TOPIC först.", file=sys.stderr)
            return 1
        kategori = arg.test_notis or None
        skicka_notis("Test från Blocket-bevakningen", "Notiserna fungerar.",
                     kategori=kategori, taggar=["tada"])
        print(f"Testnotis skickad till {amnesnamn(kategori)}.")
        return 0

    tillstand = las_tillstand()
    try:
        bevakningar, konfig_fel = las_konfig(arg.torr)
    except Exception as e:
        print(f"Fel i bevakningslistan: {e}", file=sys.stderr)
        hantera_felstatus(tillstand, "_konfig", f"{KONFIG.name}: {e}", arg.torr)
        if not arg.torr:
            skriv_json(TILLSTAND, tillstand)
        return 0
    if konfig_fel:
        print(konfig_fel, file=sys.stderr)
    hantera_felstatus(tillstand, "_konfig", konfig_fel, arg.torr)

    for i, b in enumerate(bevakningar):
        if i:
            time.sleep(PAUS_MELLAN_ANROP)
        try:
            kor_bevakning(b, tillstand, arg.torr)
            fel = None
        except BevakningsFel as e:
            fel = str(e)
        except Exception as e:  # oväntat fel ska också synas som felnotis
            fel = f"Oväntat fel: {type(e).__name__}: {e}"
        if fel:
            print(f"{b['namn']}: FEL: {fel}", file=sys.stderr)
        hantera_felstatus(tillstand, b["namn"], fel, arg.torr)

    rensa_gamla(tillstand, {b["namn"] for b in bevakningar})
    if not arg.torr:
        skriv_json(TILLSTAND, tillstand)
    return 0


if __name__ == "__main__":
    sys.exit(main())
