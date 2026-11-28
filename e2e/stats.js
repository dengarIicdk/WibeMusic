// «Итоги» (/#/stats) и системное управление: медиаклавиши в трее не проверить из браузера,
// но проверяемо главное — страница считает цифры и показывает их.
const { app, BrowserWindow } = require('electron');
const path = require('node:path');
const fs = require('node:fs');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const OUT = process.env.E2E_OUT || path.join(__dirname, 'out');
const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8080/';

async function js(win, code) {
  try { return await win.webContents.executeJavaScript(code, true); }
  catch (e) { console.log('JS FAIL:', code.slice(0, 60), '->', String(e.message).slice(0, 100)); return null; }
}

app.whenReady().then(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const win = new BrowserWindow({ width: 1280, height: 1000, show: true, backgroundColor: '#0b0b0b' });
  const errors = [];
  win.webContents.on('console-message', (e) => {
    const m = String(e.message ?? '');
    if ((e.level === 'error' || e.level === 3) && !/DevTools|Security Warning/.test(m)) errors.push(m.slice(0, 150));
  });
  await win.loadURL(`${BASE}#/stats`);
  await sleep(4000);
  await win.capturePage().then((img) => fs.writeFileSync(path.join(OUT, 'stats-month.png'), img.toPNG()));

  const month = await js(win, `({
    cards: [...document.querySelectorAll('.grid > div')].map(n => n.innerText.split('\\n').join(' = ')).slice(0, 4),
    repeat: document.querySelector('[aria-label="Топ треков"]') ? 'yes' : 'no',
    artists: [...document.querySelectorAll('[aria-label="Топ исполнителей"] li')].slice(0, 5).map(n => n.innerText.split('\\n').join(' ')),
    contexts: [...document.querySelectorAll('[aria-label="Откуда запускали"] span')].map(n => n.innerText),
    note: (document.querySelector('p') || {}).innerText || '',
    periods: [...document.querySelectorAll('[role=tab]')].map(n => n.innerText),
  })`);

  // неделя
  await js(win, `[...document.querySelectorAll('[role=tab]')].find(b => b.innerText === 'Неделя')?.click(), 'ok'`);
  await sleep(1800);
  await win.capturePage().then((img) => fs.writeFileSync(path.join(OUT, 'stats-week.png'), img.toPNG()));
  const week = await js(win, `[...document.querySelectorAll('.grid > div')].map(n => n.innerText.split('\\n').join(' = ')).slice(0, 4)`);

  // системное управление: хуки страницы на месте
  await win.loadURL(`${BASE}#/home`);
  await sleep(2500);
  const hooks = await js(win, `({ state: window.__wibeState ? window.__wibeState() : null,
                                  control: typeof window.__wibeControl })`);

  console.log(JSON.stringify({ month, week, hooks, errors }, null, 1));
  await sleep(200);
  app.quit();
});
