/**
 * Blocket-bevakning: kalkylark + formulär + start av GitHub-workflowen.
 *
 * Koden ligger i kalkylarket (Tillägg → Apps Script). Var 5:e minut läses fliken "Bevakningar".
 * Raderna kontrolleras och skickas med när GitHub-workflowen startas.
 *
 * Skriptegenskaper (Projektinställningar → Skriptegenskaper):
 *   GITHUB_TOKEN  Fine-grained token: bara repot blocket-bevakning, behörighet Actions: Read and write.
 *   NTFY_TOPIC    ntfy-prefixet. Kategorier blir <prefix>-<kategori>. Fel går till <prefix>.
 *
 * Kör `installera` en gång. Den skapar flikarna, rullgardinslistan och 5-minutersutlösaren.
 * Formuläret: menyn Blocket → Lägg till bevakning, eller som webbapp (Driftsätt → Ny driftsättning).
 */

const REPO = 'Allmogesven-ctrl/blocket-bevakning';
const WORKFLOW = 'bevakning.yml';
const FEL_INNAN_NOTIS = 3; // misslyckade starter i rad innan felnotis (~15 min)
const FLIK_BEVAKNINGAR = 'Bevakningar';
const FLIK_KATEGORIER = 'Kategorier';
const RUBRIKER = ['Aktiv', 'Kategori', 'Namn', 'Sök-URL', 'Min pris', 'Max pris',
                  'Uteslut (komma)', 'Kravord (komma)', 'Status'];
const KOL_STATUS = 9;

// ------------------------------------------------------------------ meny och formulär

function onOpen() {
  SpreadsheetApp.getUi().createMenu('Blocket')
    .addItem('Lägg till bevakning…', 'visaFormular')
    .addItem('Kontrollera rader nu', 'kontrollera')
    .addItem('Visa länk till mobilformuläret', 'visaWebbLank')
    .addSeparator()
    .addItem('Installera / reparera', 'installera')
    .addToUi();
}

function visaFormular() {
  const html = HtmlService.createHtmlOutput(formularHtml()).setWidth(460).setHeight(640);
  SpreadsheetApp.getUi().showModalDialog(html, 'Ny bevakning');
}

/** Webbappen (mobilformuläret). */
function doGet() {
  return HtmlService.createHtmlOutput(formularHtml())
    .setTitle('Ny Blocket-bevakning')
    .addMetaTag('viewport', 'width=device-width, initial-scale=1');
}

function visaWebbLank() {
  const url = ScriptApp.getService().getUrl();
  SpreadsheetApp.getUi().alert(url
    ? 'Mobilformuläret:\n\n' + url + '\n\nÖppna länken i mobilen och lägg till den på hemskärmen.'
    : 'Webbappen är inte driftsatt än. Välj Driftsätt → Ny driftsättning → Webbapp i Apps Script-redigeraren.');
}

/** Anropas från formuläret: kategorier och befintliga namn. */
function formularData() {
  return { kategorier: lasKategorier(), prefix: prefix() };
}

/** Anropas från formuläret: kontrollerar och lägger till en rad. */
function laggTill(f) {
  const url = String(f.url || '').trim();
  const namn = String(f.namn || '').trim();
  const kategori = String(f.kategori || '').trim();
  if (!arBlocketSok(url)) {
    throw new Error('Länken måste vara en sökning på blocket.se (…/recommerce/forsale/search?…).');
  }
  if (!namn) throw new Error('Ange ett namn.');
  if (!slug(kategori)) throw new Error('Välj eller skriv en kategori (bokstäver eller siffror).');
  const minPris = tal(f.minPris), maxPris = tal(f.maxPris);
  if (minPris === undefined || maxPris === undefined) throw new Error('Pris måste vara ett heltal i kronor.');

  let nyKategori = false;
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const sh = flik(FLIK_BEVAKNINGAR);
    const befintliga = lasData(sh).map((r) => String(r[2]).trim());
    if (befintliga.indexOf(namn) !== -1) throw new Error('Det finns redan en bevakning som heter "' + namn + '".');

    if (lasKategorier().indexOf(kategori) === -1) {
      const kh = flik(FLIK_KATEGORIER);
      kh.getRange(forstaLedigaRad(kh, 1, 1), 1).setValue(kategori);
      nyKategori = true;
      uppdateraAmnen();
    }

    const rad = forstaLedigaRad(sh, 2, 7);
    sh.getRange(rad, 1).insertCheckboxes();
    sh.getRange(rad, 1, 1, RUBRIKER.length).setValues([[
      true, kategori, namn, url,
      minPris === null ? '' : minPris, maxPris === null ? '' : maxPris,
      String(f.uteslut || '').trim(), String(f.kravord || '').trim(), 'Ny',
    ]]);
    SpreadsheetApp.flush();
  } finally {
    lock.releaseLock();
  }

  starta(); // starta direkt, så att "Bevakning startad" kommer inom någon minut
  return { amne: amne(kategori), nyKategori: nyKategori };
}

// ------------------------------------------------------------------ start av workflowen

/** Körs var 5:e minut av utlösaren. */
function starta() {
  const egenskaper = PropertiesService.getScriptProperties();
  let fel = null;
  try {
    const { giltiga, radfel } = sammanstall();
    rapporteraRadfel(egenskaper, radfel);
    const svar = UrlFetchApp.fetch(
      'https://api.github.com/repos/' + REPO + '/actions/workflows/' + WORKFLOW + '/dispatches',
      {
        method: 'post',
        contentType: 'application/json',
        headers: {
          Authorization: 'Bearer ' + egenskaper.getProperty('GITHUB_TOKEN'),
          Accept: 'application/vnd.github+json',
          'X-GitHub-Api-Version': '2022-11-28',
        },
        payload: JSON.stringify({
          ref: 'main',
          inputs: { bevakningar: JSON.stringify({ bevakningar: giltiga }) },
        }),
        muteHttpExceptions: true,
      }
    );
    const kod = svar.getResponseCode();
    if (kod < 200 || kod >= 300) {
      fel = 'GitHub svarade HTTP ' + kod + ': ' + svar.getContentText().slice(0, 200);
    }
  } catch (e) {
    fel = 'Fel i Apps Script: ' + e.message;
  }
  hanteraFel(egenskaper, fel);
  if (fel) console.error(fel); else console.log('Workflow startad.');
}

/** Menyval: kontrollera raderna och uppdatera statuskolumnen utan att starta något. */
function kontrollera() {
  const { giltiga, radfel } = sammanstall();
  SpreadsheetApp.getUi().alert(giltiga.length + ' aktiva bevakningar är OK.' +
    (radfel.length ? '\n\nFel:\n' + radfel.join('\n') : ''));
}

/** Läser raderna, skriver status per rad och returnerar de aktiva, giltiga bevakningarna. */
function sammanstall() {
  uppdateraAmnen();
  const sh = flik(FLIK_BEVAKNINGAR);
  const rader = lasData(sh);
  const giltiga = [], statusar = [], radfel = [], namnSedda = {};
  rader.forEach((r, i) => {
    if (r.slice(1, 8).every((v) => v === '' || v === null)) { statusar.push(['']); return; }
    const aktiv = r[0] === true;
    const kategori = String(r[1]).trim(), namn = String(r[2]).trim(), url = String(r[3]).trim();
    const minPris = tal(r[4]), maxPris = tal(r[5]);
    const problem = [];
    if (!namn) problem.push('namn saknas');
    else if (namnSedda[namn]) problem.push('namnet finns redan');
    if (!slug(kategori)) problem.push('kategori saknas');
    if (!arBlocketSok(url)) problem.push('inte en Blocket-sök-URL');
    if (minPris === undefined) problem.push('min pris är inte ett tal');
    if (maxPris === undefined) problem.push('max pris är inte ett tal');
    if (namn) namnSedda[namn] = true;

    if (problem.length) {
      statusar.push(['Fel: ' + problem.join(', ')]);
      if (aktiv) radfel.push('Rad ' + (i + 2) + ' (' + (namn || 'utan namn') + '): ' + problem.join(', '));
      return;
    }
    if (!aktiv) { statusar.push(['Pausad']); return; }
    const b = { namn: namn, kategori: kategori, url: url };
    if (minPris !== null) b.min_pris = minPris;
    if (maxPris !== null) b.max_pris = maxPris;
    const uteslut = ordLista(r[6]), kravord = ordLista(r[7]);
    if (uteslut.length) b.uteslut = uteslut;
    if (kravord.length) b.kravord = kravord;
    giltiga.push(b);
    statusar.push(['OK → ' + amne(kategori)]);
  });
  if (statusar.length) {
    const omrade = sh.getRange(2, KOL_STATUS, statusar.length, 1);
    if (JSON.stringify(omrade.getValues()) !== JSON.stringify(statusar)) omrade.setValues(statusar);
  }
  return { giltiga, radfel };
}

/** Skriver ntfy-ämnet bredvid varje kategori i fliken Kategorier. */
function uppdateraAmnen() {
  const kh = flik(FLIK_KATEGORIER);
  const sist = kh.getLastRow();
  if (sist < 2) return;
  const namn = kh.getRange(2, 1, sist - 1, 1).getValues();
  const amnen = namn.map((r) => [String(r[0]).trim() ? amne(String(r[0]).trim()) : '']);
  const omrade = kh.getRange(2, 2, amnen.length, 1);
  if (JSON.stringify(omrade.getValues()) !== JSON.stringify(amnen)) omrade.setValues(amnen);
}

// ------------------------------------------------------------------ felnotiser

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

/** Felnotis när aktiva rader i arket har fel. Samma fel ger bara en notis. */
function rapporteraRadfel(egenskaper, radfel) {
  const nu = radfel.join('\n');
  const tidigare = egenskaper.getProperty('RADFEL') || '';
  if (nu === tidigare) return;
  if (nu) {
    egenskaper.setProperty('RADFEL', nu);
    notis('Fel i kalkylarket', nu + '\n\nRaderna hoppas över tills de är rättade.', 4, 'warning');
  } else {
    egenskaper.deleteProperty('RADFEL');
  }
}

function notis(titel, text, prioritet, tagg) {
  const topic = prefix();
  if (!topic) return;
  UrlFetchApp.fetch('https://ntfy.sh/', {
    method: 'post',
    contentType: 'application/json',
    payload: JSON.stringify({ topic: topic, title: titel, message: text, priority: prioritet, tags: [tagg] }),
    muteHttpExceptions: true,
  });
}

// ------------------------------------------------------------------ installation

function installera() {
  const ss = kalkylark();
  PropertiesService.getScriptProperties().setProperty('SHEET_ID', ss.getId());

  // Döp om det tomma standardbladet i stället för att lämna det kvar.
  if (!ss.getSheetByName(FLIK_BEVAKNINGAR) && ss.getSheets().length === 1 && ss.getSheets()[0].getLastRow() === 0) {
    ss.getSheets()[0].setName(FLIK_BEVAKNINGAR);
  }
  const sh = ss.getSheetByName(FLIK_BEVAKNINGAR) || ss.insertSheet(FLIK_BEVAKNINGAR);
  const kh = ss.getSheetByName(FLIK_KATEGORIER) || ss.insertSheet(FLIK_KATEGORIER);

  kh.getRange(1, 1, 1, 2).setValues([['Kategori', 'ntfy-ämne (prenumerera på detta i appen)']]).setFontWeight('bold');
  kh.setFrozenRows(1);
  kh.setColumnWidth(1, 160);
  kh.setColumnWidth(2, 380);
  if (kh.getLastRow() < 2) kh.getRange(2, 1).setValue('Bildäck');

  sh.getRange(1, 1, 1, RUBRIKER.length).setValues([RUBRIKER]).setFontWeight('bold');
  sh.setFrozenRows(1);
  [60, 120, 180, 380, 80, 80, 140, 140, 320].forEach((w, i) => sh.setColumnWidth(i + 1, w));
  sh.getRange('A2:A500').insertCheckboxes();
  sh.getRange('B2:B500').setDataValidation(
    SpreadsheetApp.newDataValidation()
      .requireValueInRange(kh.getRange('A2:A'), true)
      .setAllowInvalid(false)
      .setHelpText('Välj en kategori. Nya kategorier läggs till i fliken Kategorier.')
      .build());
  sh.getRange('E2:F500').setNumberFormat('0');
  sh.getRange('I2:I500').setFontColor('#666666');

  if (lasData(sh).every((r) => r.slice(1, 8).every((v) => v === ''))) {
    sh.getRange(2, 1, 1, 8).setValues([[true, 'Bildäck', 'Vinterdäck',
      'https://www.blocket.se/recommerce/forsale/search?dealer_segment=1&published=1&q=vinterd%C3%A4ck&sub_category=1.90.82',
      '', '', '', '']]);
  }

  ScriptApp.getProjectTriggers()
    .filter((t) => t.getHandlerFunction() === 'starta')
    .forEach((t) => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('starta').timeBased().everyMinutes(5).create();

  const { giltiga, radfel } = sammanstall();
  const text = 'Installerat. Utlösare: starta() var 5:e minut. ' + giltiga.length + ' aktiva bevakningar.' +
    (prefix() ? '' : '\n\nOBS: skriptegenskapen NTFY_TOPIC saknas.') +
    (PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN') ? '' : '\nOBS: skriptegenskapen GITHUB_TOKEN saknas.') +
    (radfel.length ? '\n\nFel:\n' + radfel.join('\n') : '');
  console.log(text);
  try { SpreadsheetApp.getUi().alert(text); } catch (e) { /* körs från redigeraren utan UI */ }
}

// ------------------------------------------------------------------ hjälpfunktioner

function kalkylark() {
  const id = PropertiesService.getScriptProperties().getProperty('SHEET_ID');
  return id ? SpreadsheetApp.openById(id) : SpreadsheetApp.getActiveSpreadsheet();
}

function flik(namn) {
  const sh = kalkylark().getSheetByName(namn);
  if (!sh) throw new Error('Fliken "' + namn + '" saknas. Kör Blocket → Installera / reparera.');
  return sh;
}

function lasData(sh) {
  const sist = sh.getLastRow();
  return sist < 2 ? [] : sh.getRange(2, 1, sist - 1, RUBRIKER.length).getValues();
}

function lasKategorier() {
  const kh = flik(FLIK_KATEGORIER);
  const sist = kh.getLastRow();
  if (sist < 2) return [];
  return kh.getRange(2, 1, sist - 1, 1).getValues().map((r) => String(r[0]).trim()).filter(String);
}

/** Första raden (från rad 2) där kolumnerna forstaKol..sistaKol är tomma. */
function forstaLedigaRad(sh, forstaKol, sistaKol) {
  const sist = sh.getLastRow();
  if (sist >= 2) {
    const varden = sh.getRange(2, forstaKol, sist - 1, sistaKol - forstaKol + 1).getValues();
    for (let i = 0; i < varden.length; i++) {
      if (varden[i].every((v) => v === '' || v === null)) return i + 2;
    }
  }
  return Math.max(sist, 1) + 1;
}

function prefix() {
  return (PropertiesService.getScriptProperties().getProperty('NTFY_TOPIC') || '').trim();
}

/** Samma regel som kategori_slug() i blocket_bevakning.py. */
function slug(text) {
  return String(text).toLowerCase()
    .replace(/[åä]/g, 'a').replace(/[öø]/g, 'o').replace(/[éè]/g, 'e').replace(/ü/g, 'u').replace(/æ/g, 'a')
    .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
}

function amne(kategori) {
  return prefix() + '-' + slug(kategori);
}

function arBlocketSok(url) {
  return /^https?:\/\/(www\.)?blocket\.se\/recommerce\/forsale\/search\/?(\?.*)?$/i.test(String(url).trim());
}

/** '' -> null, giltigt tal -> tal, annat -> undefined. */
function tal(v) {
  if (v === '' || v === null || v === undefined) return null;
  if (typeof v === 'number') return isFinite(v) ? Math.round(v) : undefined;
  const s = String(v).replace(/\s/g, '').replace(/kr$/i, '');
  if (s === '') return null;
  return /^\d+$/.test(s) ? Number(s) : undefined;
}

function ordLista(v) {
  return String(v || '').split(',').map((o) => o.trim()).filter(String);
}

// ------------------------------------------------------------------ formulärets HTML

function formularHtml() {
  return '<!doctype html><html><head><base target="_top"><meta charset="utf-8">' +
  '<meta name="viewport" content="width=device-width, initial-scale=1">' +
  '<style>' +
  ':root{--bg:#fff;--fg:#1d1d1f;--mut:#6b6b70;--line:#d6d6db;--acc:#0a66c2;--ok:#1a7f37;--err:#c62828;--box:#f5f5f7}' +
  '@media (prefers-color-scheme:dark){:root{--bg:#18181a;--fg:#ececf0;--mut:#9a9aa2;--line:#3a3a40;--acc:#5aa2ff;--ok:#4cc16b;--err:#ff6b6b;--box:#232327}}' +
  'body{margin:0;padding:16px;background:var(--bg);color:var(--fg);font:16px/1.4 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}' +
  'main{max-width:440px;margin:0 auto}h1{font-size:20px;margin:0 0 12px}' +
  'label{display:block;font-weight:600;margin:14px 0 4px;font-size:14px}' +
  '.hint{color:var(--mut);font-size:13px;font-weight:400}' +
  'input,select{width:100%;box-sizing:border-box;padding:10px;font:inherit;color:var(--fg);background:var(--bg);border:1px solid var(--line);border-radius:8px}' +
  '.rad{display:flex;gap:10px}.rad>div{flex:1}' +
  'button{margin-top:20px;width:100%;padding:12px;font:inherit;font-weight:600;color:#fff;background:var(--acc);border:0;border-radius:8px}' +
  'button:disabled{opacity:.6}' +
  '#svar{margin-top:16px;padding:12px;border-radius:8px;background:var(--box);display:none;word-break:break-word}' +
  '#svar.ok{border-left:4px solid var(--ok)}#svar.fel{border-left:4px solid var(--err)}' +
  'code{font-size:14px;user-select:all}' +
  '</style></head><body><main>' +
  '<h1>Ny Blocket-bevakning</h1>' +
  '<form id="f" autocomplete="off">' +
  '<label for="url">Sök-URL <span class="hint">– filtrera på blocket.se och kopiera adressen</span></label>' +
  '<input id="url" type="url" required placeholder="https://www.blocket.se/recommerce/forsale/search?…">' +
  '<label for="namn">Namn <span class="hint">– visas i notisen</span></label>' +
  '<input id="namn" required>' +
  '<label for="kategori">Kategori <span class="hint">– ett eget ntfy-ämne</span></label>' +
  '<select id="kategori"><option>Laddar…</option></select>' +
  '<input id="nyKategori" placeholder="Namn på ny kategori" style="display:none;margin-top:8px">' +
  '<div class="rad"><div><label for="minPris">Min pris</label><input id="minPris" inputmode="numeric" pattern="[0-9 ]*"></div>' +
  '<div><label for="maxPris">Max pris</label><input id="maxPris" inputmode="numeric" pattern="[0-9 ]*"></div></div>' +
  '<label for="uteslut">Uteslut ord <span class="hint">– kommaseparerat, gäller rubriken</span></label>' +
  '<input id="uteslut" placeholder="t.ex. dubb, slitna">' +
  '<label for="kravord">Kräv ord <span class="hint">– alla måste finnas i rubriken</span></label>' +
  '<input id="kravord" placeholder="t.ex. 205/55">' +
  '<button id="knapp" type="submit">Lägg till</button>' +
  '</form><div id="svar"></div></main>' +
  '<script>' +
  'var NY="__ny__";' +
  'function $(id){return document.getElementById(id);}' +
  'function visa(text,ok){var s=$("svar");s.className=ok?"ok":"fel";s.innerHTML=text;s.style.display="block";}' +
  'function esc(t){return String(t).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;"}[c];});}' +
  'function fyllKategorier(lista,vald){var s=$("kategori");s.innerHTML="";' +
  ' lista.forEach(function(k){var o=document.createElement("option");o.value=k;o.textContent=k;s.appendChild(o);});' +
  ' var o=document.createElement("option");o.value=NY;o.textContent="+ Ny kategori…";s.appendChild(o);' +
  ' if(vald)s.value=vald;' +
  ' $("nyKategori").style.display=s.value===NY?"block":"none";}' +
  'google.script.run.withSuccessHandler(function(d){fyllKategorier(d.kategorier);})' +
  ' .withFailureHandler(function(e){visa("Kunde inte läsa kategorierna: "+esc(e.message),false);}).formularData();' +
  '$("kategori").addEventListener("change",function(){var ny=this.value===NY;$("nyKategori").style.display=ny?"block":"none";if(ny)$("nyKategori").focus();});' +
  '$("url").addEventListener("input",function(){' +
  ' if($("namn").value)return;' +
  ' try{var q=new URL(this.value.trim()).searchParams.get("q");if(q){$("namn").value=q.charAt(0).toUpperCase()+q.slice(1);}}catch(e){}});' +
  '$("f").addEventListener("submit",function(ev){ev.preventDefault();' +
  ' var kat=$("kategori").value===NY?$("nyKategori").value.trim():$("kategori").value;' +
  ' var data={url:$("url").value,namn:$("namn").value,kategori:kat,minPris:$("minPris").value,maxPris:$("maxPris").value,uteslut:$("uteslut").value,kravord:$("kravord").value};' +
  ' $("knapp").disabled=true;$("knapp").textContent="Sparar…";' +
  ' google.script.run.withSuccessHandler(function(r){' +
  '   var t="<b>Tillagd: "+esc(data.namn)+"</b><br>Notiser kommer i ntfy-ämnet<br><code>"+esc(r.amne)+"</code>";' +
  '   if(r.nyKategori)t+="<br><br>Ny kategori – prenumerera på ämnet ovan i ntfy-appen.";' +
  '   t+="<br><br>Du får notisen \\"Bevakning startad\\" inom några minuter.";' +
  '   visa(t,true);$("f").reset();' +
  '   google.script.run.withSuccessHandler(function(d){fyllKategorier(d.kategorier,kat);}).formularData();' +
  '   $("knapp").disabled=false;$("knapp").textContent="Lägg till";})' +
  '  .withFailureHandler(function(e){visa(esc(e.message),false);$("knapp").disabled=false;$("knapp").textContent="Lägg till";})' +
  '  .laggTill(data);});' +
  '</script></body></html>';
}
