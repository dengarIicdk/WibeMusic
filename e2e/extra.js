// Проверка «остальных пунктов»: разбор загрузок, «Ещё» без мёртвой Android-ссылки, офлайн-скачивание.
const { app, BrowserWindow } = require('electron');
const path = require('node:path');
const fs = require('node:fs');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const OUT = process.env.E2E_OUT || path.join(__dirname, 'out');
const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8080/';

async function js(win, code) {
  try { return await win.webContents.executeJavaScript(code, true); }
  catch (e) { console.log('JS FAIL:', String(e.message).slice(0, 100)); return null; }
}

app.whenReady().then(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const win = new BrowserWindow({ width: 1180, height: 960, show: true, backgroundColor: '#0b0b0b' });
  const errors = [];
  win.webContents.on('console-message', (e) => {
    const m = String(e.message ?? '');
    if ((e.level === 'error' || e.level === 3) && !/DevTools|Security Warning/.test(m)) errors.push(m.slice(0, 140));
  });

  // 1. Загрузки → «Проблемы»
  await win.loadURL(`${BASE}#/downloads`);
  await sleep(2500);
  await js(win, `[...document.querySelectorAll('[role=radio],button')].find(b => /Проблемы/.test(b.innerText))?.click(), 'ok'`);
  await sleep(1500);
  await win.capturePage().then((i) => fs.writeFileSync(path.join(OUT, 'downloads-problems.png'), i.toPNG()));
  const problems = await js(win, `({
    tabs: [...document.querySelectorAll('button')].map(b=>b.innerText).filter(t=>/Все|Активные|Проблемы/.test(t)),
    banner: (document.querySelector('[class*="rounded-xl"] p, [class*="rounded-xl"] div')||{}).innerText?.slice(0,180) || '',
    rows: document.querySelectorAll('li').length,
    dropButtons: [...document.querySelectorAll('button')].filter(b=>/Убрать/.test(b.getAttribute('aria-label')||'')).length,
  })`);

  // 2. «Ещё»
  await win.loadURL(`${BASE}#/more`);
  await sleep(2200);
  await win.capturePage().then((i) => fs.writeFileSync(path.join(OUT, 'more.png'), i.toPNG()));
  const more = await js(win, `({ items: [...document.querySelectorAll('a,button')].map(n=>n.innerText).filter(t=>t && t.length<90).slice(0,26),
    hasAndroid: document.body.innerText.includes('Android'), hasAdmin: document.body.innerText.includes('Админка'),
    hasSemantic: document.body.innerText.includes('Умный поиск') })`);

  // 3. Офлайн: кнопки скачивания в каталоге выключены
  await js(win, "localStorage.setItem('hm-net-mode','offline'); 'ok'");
  await win.loadURL(`${BASE}#/search?q=%D0%9A%D0%B8%D0%BD%D0%BE`);
  await sleep(3500);
  await win.capturePage().then((i) => fs.writeFileSync(path.join(OUT, 'offline-downloads.png'), i.toPNG()));
  const offline = await js(win, `({
    dlLabels: [...document.querySelectorAll('button')].map(b=>b.getAttribute('aria-label')).filter(Boolean).filter(l=>/скачать|Офлайн/i.test(l)).slice(0,6),
    disabled: [...document.querySelectorAll('button[aria-label*="Офлайн"]')].every(b=>b.disabled),
  })`);
  await js(win, "localStorage.setItem('hm-net-mode','online'); 'ok'");

  console.log(JSON.stringify({ problems, more, offline, errors }, null, 1));
  await sleep(150);
  app.quit();
});
