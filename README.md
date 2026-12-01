# Blocket-bevakning

Bevakar sökningar på blocket.se och skickar en notis till mobilen via [ntfy](https://ntfy.sh)
när en ny annons dyker upp. Körs med GitHub Actions, som startas var 5:e minut av ett
Google Apps Script. GitHubs eget schema finns kvar som reserv en gång i timmen.

## Så fungerar det
- Varje bevakning i `bevakningar.toml` är en sök-URL från blocket.se.
- Skriptet hämtar sökningen från Blockets JSON-API, sorterat på senaste först, med ett anrop per bevakning.
- Annonser vars id inte setts förut ger notis. Sedda id:n sparas i `sedda.json`.
- Första gången en bevakning körs registreras befintliga annonser utan notis. Du får i stället
  en notis "Bevakning startad".
- Om Blocket svarar med fel eller svaret inte går att tolka får du en felnotis. Felnotisen
  kommer en gång när felet uppstår och en gång när det fungerar igen.
- Fler än 5 nya annonser i samma körning blir en samlingsnotis.

## Installation

### 1. ntfy på mobilen
1. Installera appen **ntfy** (Android/iOS).
2. Välj ett långt slumpmässigt ämnesnamn, till exempel `blocket-k3h9x2p7q8wz`.
   På ntfy.sh kan alla som känner till namnet läsa notiserna, så gör det svårt att gissa.
3. Prenumerera på ämnet i appen.

### 2. Testa lokalt (Python 3.11+)
```sh
python blocket_bevakning.py --torr          # hämtar och visar, skickar och sparar inget
NTFY_TOPIC=ditt-ämne python blocket_bevakning.py --test-notis
```
I PowerShell: `$env:NTFY_TOPIC="ditt-ämne"; python blocket_bevakning.py --test-notis`

### 3. GitHub
1. Skapa ett **publikt** repo och pusha filerna. I publika repon är Actions-minuterna gratis.
2. **Settings → Secrets and variables → Actions → New repository secret**:
   namn `NTFY_TOPIC`, värde = ditt ämnesnamn.
3. **Actions → Blocket-bevakning → Run workflow** för att köra direkt och kontrollera att det fungerar.

### 4. Start var 5:e minut med Google Apps Script
GitHubs schemalagda körningar hoppas ofta över, ibland i flera timmar. Körningar som startas via
API:t går däremot i gång direkt.
1. Skapa en fine-grained token på https://github.com/settings/personal-access-tokens/new:
   bara repot `blocket-bevakning`, behörighet **Actions: Read and write**. Välj en utgångstid.
2. Skapa ett projekt på https://script.google.com och klistra in `apps_script/starta_bevakning.gs`.
3. Lägg till skriptegenskaperna `GITHUB_TOKEN` och `NTFY_TOPIC` under Projektinställningar.
4. Kör funktionen `installera` en gång och godkänn behörigheterna.

Om starten misslyckas tre gånger i rad, till exempel för att tokenen gått ut, kommer en felnotis i ntfy.

## Lägga till en bevakning
1. Filtrera fram sökningen på blocket.se och kopiera URL:en.
2. Lägg till ett block i `bevakningar.toml`:
   ```toml
   [[bevakning]]
   namn = "Sommardäck 17 tum"
   url = "https://www.blocket.se/recommerce/forsale/search?q=sommard%C3%A4ck&sub_category=1.90.82"
   max_pris = 3000
   uteslut = ["slitna"]
   ```
3. Committa och pusha.

## Bra att veta
- Allt i repot är publikt, även sökningarna och `sedda.json`. Bara ntfy-ämnet är hemligt.
- GitHub-tokenen i Apps Script har en utgångstid. Förnya den i tid och byt värdet i skriptegenskaperna.
- En gammal annons som förnyas och som skriptet inte sett tidigare ger en notis som om den
  vore ny. Blocket visar bara "senast ändrad", inte när annonsen först lades upp.
- Bara Torget-sökningar (`/recommerce/forsale/search`) stöds, inte bilar eller bostäder.
