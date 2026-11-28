// Проверка связки «оболочка → страница»: те же вызовы, которые делает трей и медиаклавиша
// (window.__wibeControl) реально ставят паузу и переключают трек.
const { app, BrowserWindow } = require('electron');
const path = require('node:path');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8080/';

async function js(win, code) {
  try { return await win.webContents.executeJavaScript(code, true); }
  catch (e) { console.log('JS FAIL:', String(e.message).slice(0, 100)); return null; }
}

const state = (win) => js(win, 'JSON.parse(window.__wibeState())');

app.whenReady().then(async () => {
  const win = new BrowserWindow({ width: 1100, height: 800, show: false, backgroundColor: '#0b0b0b' });
  await win.loadURL(`${BASE}#/home`);
  await sleep(3000);

  await js(win, "window.__wibeControl('toggle'), 'ok'"); // пауза/играть на текущем треке (или ничего)
  await sleep(800);
  const a = await state(win);

  // запускаем волну, чтобы был трек, и дёргаем «следующий» как из трея
  await js(win, `fetch('/api/wave/start', {method:'POST', headers:{'content-type':'application/json'}, body:'{}'}).then(r=>r.status), 'ok'`);
  await sleep(300);
  await js(win, `document.querySelector('a[href="#/vibe"], a[href*="vibe"]')?.click(), 'ok'`);
  await sleep(2500);
  const before = await state(win);
  await js(win, "window.__wibeControl('toggle'), 'ok'");
  await sleep(900);
  const paused = await state(win);
  await js(win, "window.__wibeControl('next'), 'ok'");
  await sleep(2500);
  const afterNext = await state(win);

  console.log(JSON.stringify({ a, before, paused, afterNext,
    togglesPause: before.playing === true && paused.playing === false,
    nextChangesTrack: before.title !== afterNext.title }, null, 1));
  await sleep(150);
  app.quit();
});
