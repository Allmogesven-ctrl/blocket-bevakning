# Blocket-bevakning

Bevakar sökningar på blocket.se och skickar en notis till mobilen via [ntfy](https://ntfy.sh)
när en ny annons dyker upp. Körs med GitHub Actions, som startas var 5:e minut av ett
Google Apps Script. GitHubs eget schema finns kvar som reserv en gång i timmen.

## Så fungerar det
- Bevakningarna sköts i ett **Google-kalkylark**: en rad per bevakning, med kategori, namn, sök-URL och filter.
  Nya bevakningar läggs till direkt i arket eller via ett formulär (även i mobilen).
- Ett Apps Script i arket läser raderna var 5:e minut och startar GitHub-workflowen med dem.
  Workflowen sparar listan i `bevakningar.json`, som reservschemat (en gång i timmen) använder.
- Skriptet hämtar varje sökning från Blockets JSON-API, sorterat på senaste först, med ett anrop per bevakning.
- Annonser vars id inte setts förut ger notis. Sedda id:n sparas i `sedda.json`.
- Varje kategori har ett eget ntfy-ämne: `<NTFY_TOPIC>-<kategori>`, till exempel `…-bildack`.
  Fel och systemmeddelanden går till `<NTFY_TOPIC>`.
- Första gången en bevakning körs registreras befintliga annonser utan notis. Du får i stället
  "Bevakning startad" i kategorins ämne.
- Felnotiser kommer en gång när felet uppstår och en gång när det fungerar igen.
  Rader med fel i arket markeras i kolumnen Status och hoppas över.

## Installation

### 1. ntfy på mobilen
Installera appen **ntfy**. Prenumerera på systemämnet `<NTFY_TOPIC>` och på ett ämne per kategori.
Fliken *Kategorier* i arket visar exakt vilka namn du ska prenumerera på.
På ntfy.sh kan alla som känner till ett ämnesnamn läsa det, så välj ett prefix som är svårt att gissa.

### 2. GitHub
1. Publikt repo (gratis Actions-minuter). Secret `NTFY_TOPIC` = prefixet.
2. Skapa en fine-grained token på https://github.com/settings/personal-access-tokens/new:
   bara det här repot, behörighet **Actions: Read and write**. Välj en utgångstid.

### 3. Kalkylarket
1. Skapa ett tomt Google-kalkylark (https://sheets.new).
2. **Tillägg → Apps Script**. Ersätt innehållet i `Kod.gs` med `apps_script/Kod.gs` och spara.
3. **Projektinställningar → Skriptegenskaper**: `GITHUB_TOKEN` och `NTFY_TOPIC`.
4. Kör funktionen `installera` och godkänn behörigheterna. Flikarna, rullgardinslistan och
   5-minutersutlösaren skapas. Ladda om arket, så dyker menyn **Blocket** upp.
5. Mobilformulär: **Driftsätt → Ny driftsättning → Webbapp**, kör som *Jag*, åtkomst *Endast jag*.
   Öppna länken i mobilen och lägg den på hemskärmen. Efter kodändringar: **Driftsätt → Hantera
   driftsättningar → Redigera → Ny version**.

### Testa lokalt (Python 3.11+)
```sh
python blocket_bevakning.py --torr                     # hämtar och visar, skickar och sparar inget
NTFY_TOPIC=prefix python blocket_bevakning.py --test-notis Bildäck
```

## Bra att veta
- Allt i repot är publikt, även sökningarna (`bevakningar.json`) och `sedda.json`. Ämnesnamnen är hemliga.
- Kalkylarket är källan. Ändringar direkt i `bevakningar.json` skrivs över vid nästa körning.
- Byter du namn på en bevakning räknas den som ny. Befintliga annonser registreras då om utan notis.
- Avbockad "Aktiv" pausar en bevakning. När den aktiveras igen registreras befintliga annonser om.
- En gammal annons som förnyas och som skriptet inte sett tidigare ger en notis som om den
  vore ny. Blocket visar bara "senast ändrad", inte när annonsen först lades upp.
- Ordfiltren gäller bara rubriken. Bara Torget-sökningar (`/recommerce/forsale/search`) stöds.
- GitHub-tokenen har en utgångstid. Förnya den i tid och byt värdet i skriptegenskaperna.
