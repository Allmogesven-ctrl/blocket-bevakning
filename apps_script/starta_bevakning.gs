/**
 * Startar GitHub-workflowen för Blocket-bevakningen var 5:e minut.
 * GitHubs egna schemaläggning är opålitlig, men körningar som startas via API:t går i gång direkt.
 *
 * Skriptegenskaper (Projektinställningar → Skriptegenskaper):
 *   GITHUB_TOKEN  Fine-grained token: bara repot blocket-bevakning, behörighet Actions: Read and write.
 *   NTFY_TOPIC    Samma ntfy-ämne som bevakningen. Används för felnotis om starten slutar fungera.
 *
 * Kör funktionen `installera` en gång för att skapa 5-minutersutlösaren.
 */

const REPO = 'Allmogesven-ctrl/blocket-bevakning';
const WORKFLOW = 'bevakning.yml';
const FEL_INNAN_NOTIS = 3; // tillfälliga fel ignoreras, notis efter 3 misslyckanden i rad (~15 min)

function starta() {
  const egenskaper = PropertiesService.getScriptProperties();
  let fel = null;
  try {
    const svar = UrlFetchApp.fetch(
      `https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}/dispatches`,
      {
        method: 'post',
        contentType: 'application/json',
        headers: {
          Authorization: 'Bearer ' + egenskaper.getProperty('GITHUB_TOKEN'),
          Accept: 'application/vnd.github+json',
          'X-GitHub-Api-Version': '2022-11-28',
        },
        payload: JSON.stringify({ ref: 'main' }),
        muteHttpExceptions: true,
      }
    );
    const kod = svar.getResponseCode();
    if (kod < 200 || kod >= 300) {
      fel = `GitHub svarade HTTP ${kod}: ${svar.getContentText().slice(0, 200)}`;
    }
  } catch (e) {
    fel = 'Kunde inte nå GitHub: ' + e.message;
  }
  hanteraFel(egenskaper, fel);
  if (fel) console.error(fel); else console.log('Workflow startad.');
}

/** Felnotis när starten slutat fungera och när den fungerar igen, inte vid varje körning. */
function hanteraFel(egenskaper, fel) {
  const antal = Number(egenskaper.getProperty('FEL_I_RAD') || 0);
  if (fel) {
    egenskaper.setProperty('FEL_I_RAD', String(antal + 1));
    if (antal + 1 === FEL_INNAN_NOTIS) {
      notis('Bevakningsfel: Apps Script-starten', fel + '\n\nKontrollera GITHUB_TOKEN (har den gått ut?).', 4, 'warning');
    }
  } else if (antal > 0) {
    egenskaper.deleteProperty('FEL_I_RAD');
    if (antal >= FEL_INNAN_NOTIS) {
      notis('Fungerar igen: Apps Script-starten', 'Bevakningen startas som vanligt.', 2, 'white_check_mark');
    }
  }
}

function notis(titel, text, prioritet, tagg) {
  const topic = PropertiesService.getScriptProperties().getProperty('NTFY_TOPIC');
  if (!topic) return;
  UrlFetchApp.fetch('https://ntfy.sh/', {
    method: 'post',
    contentType: 'application/json',
    payload: JSON.stringify({ topic, title: titel, message: text, priority: prioritet, tags: [tagg] }),
    muteHttpExceptions: true,
  });
}

/** Kör en gång: tar bort gamla utlösare för `starta` och skapar en ny var 5:e minut. */
function installera() {
  ScriptApp.getProjectTriggers()
    .filter((t) => t.getHandlerFunction() === 'starta')
    .forEach((t) => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('starta').timeBased().everyMinutes(5).create();
  console.log('Utlösare skapad: starta() var 5:e minut.');
}
