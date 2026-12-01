# Blocket-bevakning

Automatiserad bevakning av nya annonser på blocket.se med notis till mobilen via ntfy.
Personligt bruk.

## Mål
Upptäcka nya annonser som matchar mina kriterier och få en notis till mobilen inom ungefär 10 minuter.

## Beslut
- Kategori: Bildelar och tillbehör (`sub_category=1.90.82`).
- Varje bevakning är en Blocket-sök-URL som jag filtrerar fram på sajten och kopierar.
  Skriptet kan dessutom filtrera själv: min/max-pris, ord som ska uteslutas och ord som krävs.
- Exempelsökning:
  `https://www.blocket.se/recommerce/forsale/search?dealer_segment=1&published=1&q=vinterd%C3%A4ck&sub_category=1.90.82`
- Notiser skickas via ntfy (ntfy.sh). Ämnesnamnet ligger i en GitHub-secret och får aldrig hamna i repot.
- Körs med GitHub Actions på schema. Sedda annons-id:n sparas i en fil i repot.
- Få och glesa anrop till Blocket: ett anrop per bevakning och körning, ingen paginering i onödan.
- Fel ska synas. Om Blocket svarar med fel eller svaret inte går att tolka skickas en felnotis,
  så att en trasig bevakning inte ser ut som "inga nya annonser".
- Python 3.11+ utan externa paket (`tomllib`, `urllib`, `json`).

## Hur Blocket är uppbyggt (undersökt 2026-12-01)
- Blocket kör på samma plattform som FINN.no (Schibsted/Vend, "recommerce").
- **JSON-API (vald källa):**
  `https://www.blocket.se/recommerce/forsale/search/api/search/SEARCH_ID_BAP_COMMON?<samma parametrar som sök-URL:en>`
  ger `application/json` med `docs`, `filters`, `metadata`. Ingen inloggning krävs.
- Sök-sidans HTML innehåller samma data som base64-kodad JSON i
  `<script type="application/json" data-react-query-state>` (reservkälla om API:t ändras).
- Annonsfält i `docs[]`: `id` (sträng), `ad_id` (int), `heading`, `price.amount` (SEK),
  `location`, `timestamp` (ms, publicerings- eller förnyelsetid), `canonical_url`,
  `image.url`, `flags` (t.ex. `private`), `trade_type`.
- `metadata.result_size.match_count` anger totalt antal träffar och `metadata.paging` sidorna (53 per sida).
- Standardsortering är `RELEVANCE`. Använd `sort=PUBLISHED_DESC` så att nya annonser hamnar på sida 1.
- Gamla annons-id:n kan dyka upp med ny `timestamp` (förnyade annonser). Ny = id som inte setts förut.

## Fler beslut (2026-12-01)
- Skriptet skrevs nytt. Inget tidigare utkast fanns.
- Repot ska vara **publikt** (gratis Actions-minuter vid körning var 5:e minut).
- Notis bara för **helt nya** annonser, inte förnyade. Ny = id som inte finns i `sedda.json`.
  Begränsning: Blocket visar bara "senast ändrad", aldrig ursprungligt publiceringsdatum. En förnyad
  annons som skriptet aldrig sett ger därför notis en gång.
- Första körningen av en bevakning registrerar befintliga annonser utan notis och skickar "Bevakning startad".
- Felnotis vid ändrat läge (nytt fel eller fungerar igen), inte vid varje körning. Skriptet
  avslutar med kod 0 även vid bevakningsfel, så att GitHub inte skickar felmejl var 5:e minut.
- Fler än 5 nya annonser i samma körning blir en samlingsnotis.
- Alla nya id:n markeras som sedda, även de som skriptets filter sorterar bort.
- Sedda id:n rensas efter 365 dagar.

## Filer
- `blocket_bevakning.py`: skriptet. `--torr` för torrkörning, `--test-notis` för att testa ntfy.
- `bevakningar.toml`: bevakningarna (`namn`, `url`, valfria `min_pris`, `max_pris`, `uteslut`, `kravord`).
- `sedda.json`: tillstånd (sedda id:n per bevakningsnamn, aktiva fel). Skapas av skriptet och commitas av Actions.
- `.github/workflows/bevakning.yml`: startas av Apps Script och av reservschemat, och commitar `sedda.json` bara vid ändring.
- `apps_script/starta_bevakning.gs`: kopia av Apps Script-koden. Den körs i Google, inte härifrån.

## Öppet
- Fler bevakningar läggs till senare.

## GitHub
- Repo: https://github.com/Allmogesven-ctrl/blocket-bevakning (publikt), skapat 2026-12-01.
- Secret `NTFY_TOPIC` är satt. Blocket svarar utan problem från GitHub Actions (testat 2026-12-01).
- Actions commitar `sedda.json`. Kör `git pull` innan lokala ändringar pushas.
- GitHubs `schedule` var 5:e minut kördes i praktiken bara ungefär varannan timme (2026-12-01).
  Därför startas workflowen var 5:e minut av **Google Apps Script** (`apps_script/starta_bevakning.gs`,
  i användarens Google-konto) via `workflow_dispatch`. Cron i workflowen är kvar som reserv en gång i timmen.
- Apps Script har skriptegenskaperna `GITHUB_TOKEN` (fine-grained token, bara det här repot, Actions: Read and write)
  och `NTFY_TOPIC`. Felnotis skickas efter 3 misslyckade starter i rad.
- Utformningen av notiserna ska stämmas av med användaren innan den ändras. Användaren återkommer om den.
