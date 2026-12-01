# Blocket-bevakning

Bevakar sökningar på blocket.se och skickar en notis till mobilen via [ntfy](https://ntfy.sh)
när en ny annons dyker upp. Körs med GitHub Actions ungefär var 5:e minut.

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
- GitHub kan försena schemalagda körningar, ibland med 10–20 minuter vid hög belastning.
- GitHub stänger av schemalagda körningar i publika repon efter 60 dagar utan aktivitet i repot.
  Då får du ett mejl, och du slår på dem igen under fliken Actions.
- En gammal annons som förnyas och som skriptet inte sett tidigare ger en notis som om den
  vore ny. Blocket visar bara "senast ändrad", inte när annonsen först lades upp.
- Bara Torget-sökningar (`/recommerce/forsale/search`) stöds, inte bilar eller bostäder.
