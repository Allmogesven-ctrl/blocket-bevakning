#!/usr/bin/env python3
"""Bevakar Blocket-sökningar och skickar notis via ntfy när nya annonser dyker upp.

Python 3.11+ utan externa paket.

Användning:
    python blocket_bevakning.py            # vanlig körning (kräver NTFY_TOPIC för notiser)
    python blocket_bevakning.py --torr     # hämta och visa, skicka inget och spara inget
    python blocket_bevakning.py --test-notis   # skicka en testnotis och avsluta
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

MAPP = Path(__file__).resolve().parent
KONFIG = MAPP / "bevakningar.toml"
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


class BevakningsFel(Exception):
    """Något gick fel med en bevakning: Blocket svarade fel eller svaret gick inte att tolka."""


# ---------------------------------------------------------------- konfiguration

def las_konfig() -> list[dict]:
    with KONFIG.open("rb") as f:
        data = tomllib.load(f)
    bevakningar = data.get("bevakning", [])
    if not bevakningar:
        raise ValueError("bevakningar.toml innehåller ingen [[bevakning]].")
    namn_sedda = set()
    for b in bevakningar:
        if not b.get("namn") or not b.get("url"):
            raise ValueError(f"Varje bevakning måste ha 'namn' och 'url': {b}")
        if b["namn"] in namn_sedda:
            raise ValueError(f"Bevakningsnamnet '{b['namn']}' finns flera gånger.")
        namn_sedda.add(b["namn"])
        api_url(b["url"])  # validera URL:en direkt
    return bevakningar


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


# ---------------------------------------------------------------- tillstånd

def las_tillstand() -> dict:
    if not TILLSTAND.exists():
        return {"bevakningar": {}, "fel": {}}
    with TILLSTAND.open(encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("bevakningar", {})
    data.setdefault("fel", {})
    return data


def spara_tillstand(tillstand: dict) -> None:
    text = json.dumps(tillstand, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if TILLSTAND.exists() and TILLSTAND.read_text(encoding="utf-8") == text:
        return
    tmp = TILLSTAND.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(TILLSTAND)


# ---------------------------------------------------------------- Blocket

def hamta(url: str) -> dict:
    """Hämtar JSON från Blocket. Ett nytt försök vid nätverksfel eller 5xx."""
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
            if e.code < 500:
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

def skicka_notis(titel: str, text: str, *, klick: str | None = None, bild: str | None = None,
                 taggar: list[str] | None = None, prioritet: int = 3, torr: bool = False) -> None:
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if torr or not topic:
        orsak = "torrkörning" if torr else "NTFY_TOPIC saknas"
        print(f"  [notis, ej skickad: {orsak}] {titel} | {text}" + (f" | {klick}" if klick else ""))
        return
    meddelande = {"topic": topic, "title": titel, "message": text, "priority": prioritet}
    if klick:
        meddelande["click"] = klick
    if bild:
        meddelande["attach"] = bild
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


def pris_text(pris) -> str:
    return "pris saknas" if pris is None else f"{pris:,.0f} kr".replace(",", " ")


def notifiera_nya(namn: str, nya: list[dict], torr: bool) -> None:
    if len(nya) <= MAX_ENSKILDA_NOTISER:
        for a in nya:
            skicka_notis(
                f"{namn}: {a['rubrik']}",
                f"{pris_text(a['pris'])} · {a['plats']}",
                klick=a["url"], bild=a["bild"], taggar=["blue_car"], torr=torr,
            )
    else:
        rader = [f"• {a['rubrik']} ({pris_text(a['pris'])}, {a['plats']})" for a in nya[:15]]
        if len(nya) > 15:
            rader.append(f"… och {len(nya) - 15} till")
        skicka_notis(f"{namn}: {len(nya)} nya annonser", "\n".join(rader),
                     klick=nya[0]["url"], taggar=["blue_car"], torr=torr)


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
                     "Du får notis när nya dyker upp.",
                     klick=b["url"], taggar=["white_check_mark"], prioritet=2, torr=torr)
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
        notifiera_nya(namn, traffar, torr)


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
    """Felnotis när något går sönder och när det fungerar igen, inte vid varje körning."""
    tidigare = tillstand["fel"].get(nyckel)
    etikett = "konfigurationen" if nyckel == "_konfig" else nyckel
    if fel and fel != tidigare:
        skicka_notis(f"Bevakningsfel: {etikett}", fel, taggar=["warning"], prioritet=4, torr=torr)
        tillstand["fel"][nyckel] = fel
    elif not fel and tidigare:
        skicka_notis(f"Fungerar igen: {etikett}", "Bevakningen hämtar annonser som vanligt.",
                     taggar=["white_check_mark"], prioritet=2, torr=torr)
        del tillstand["fel"][nyckel]


def main() -> int:
    for strom in (sys.stdout, sys.stderr):
        strom.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--torr", action="store_true", help="hämta och visa, men skicka och spara inget")
    p.add_argument("--test-notis", action="store_true", help="skicka en testnotis och avsluta")
    arg = p.parse_args()

    if arg.test_notis:
        if not os.environ.get("NTFY_TOPIC"):
            print("Sätt miljövariabeln NTFY_TOPIC först.", file=sys.stderr)
            return 1
        skicka_notis("Test från Blocket-bevakningen", "Notiserna fungerar.", taggar=["tada"])
        print("Testnotis skickad.")
        return 0

    tillstand = las_tillstand()
    try:
        bevakningar = las_konfig()
    except Exception as e:
        print(f"Fel i konfigurationen: {e}", file=sys.stderr)
        hantera_felstatus(tillstand, "_konfig", f"bevakningar.toml: {e}", arg.torr)
        if not arg.torr:
            spara_tillstand(tillstand)
        return 0
    hantera_felstatus(tillstand, "_konfig", None, arg.torr)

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
        spara_tillstand(tillstand)
    return 0


if __name__ == "__main__":
    sys.exit(main())
