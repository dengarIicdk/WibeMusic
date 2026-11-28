// Проверка этого захода: «Дорога вайба» (машина едет, пока играет волна), режим онлайн/офлайн, меню «Ещё».
const { app, BrowserWindow } = require('electron');
const path = require('node:path');
const fs = require('node:fs');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const OUT = process.env.E2E_OUT || path.join(__dirname, 'out');
const BASE = process.env.MODE_BASE || 'http://127.0.0.1:8080/';

const CAR_X = "(() => { const c = document.querySelector('.vibe-car'); return c ? Math.round(c.getBoundingClientRect().left) : null; })()";
const CLICK_MODE = `(() => {
  const li = [...document.querySelectorAll('li')].find((n) => (n.textContent || '').startsWith('Режим'));
  const btn = (li && li.querySelector('button')) || li;
  if (!btn) return false;
  btn.click();
  return true;
})()`;

app.whenReady().then(async () => {
  const win = new BrowserWindow({ width: 1280, height: 900, show: false, backgroundColor: '#0b0b0b' });
  const errors = [];
  win.webContents.on('console-message', (e) => {
    const msg = String(e.message ?? '');
    if ((e.level === 'error' || e.level === 3) && !/DevTools|Security Warning/.test(msg)) errors.push(msg.slice(0, 160));
  });

  // 0. «Ещё»: лишних пунктов нет, режим переключается в офлайн, анимации включаются вручную
  await win.loadURL(`${BASE}#/more`);
  await sleep(1500);
  const ensureOffline = `(async () => {
    if (localStorage.getItem('hm-net-mode') === 'offline') return 'уже офлайн';
    const li = [...document.querySelectorAll('li')].find((n) => (n.textContent || '').startsWith('Режим'));
    ((li && li.querySelector('button')) || li)?.click();
    return 'переключил';
  })()`;
  console.log('offline:', await win.webContents.executeJavaScript(ensureOffline, true));
  const motionOn = `(() => {
    if (localStorage.getItem('hm-motion') === 'on') return 'уже вкл';
    const li = [...document.querySelectorAll('li')].find((n) => (n.textContent || '').startsWith('Анимации'));
    ((li && li.querySelector('button')) || li)?.click();
    return 'включил';
  })()`;
  console.log('animations:', await win.webContents.executeJavaScript(motionOn, true));
  const menu = await win.webContents.executeJavaScript(
    "JSON.stringify([...document.querySelectorAll('li')].map((n) => (n.innerText || '').split('\\n')[0]))", true);
  const items = JSON.parse(menu);
  console.log('assistant:', items.some((t) => /Ассистент/.test(t)));
  console.log('people:', items.some((t) => /Пользователи и приглашения/.test(t)));
  console.log('items:', items.filter(Boolean).join(' | '));
  console.log('mode now:', await win.webContents.executeJavaScript("localStorage.getItem('hm-net-mode')", true));
  fs.writeFileSync(path.join(OUT, 'more-mode.png'), (await win.webContents.capturePage()).toPNG());

  // 1. «Мой Вайб»: офлайн-волна из библиотеки, сцена оживает, машина едет
  await win.loadURL(`${BASE}#/vibe`);
  await sleep(2400);
  fs.writeFileSync(path.join(OUT, 'drive-paused.png'), (await win.webContents.capturePage()).toPNG());
  await win.webContents.executeJavaScript("document.querySelector('.vibe-hero button').click()", true);
  await sleep(3000);
  const scene = await win.webContents.executeJavaScript(`JSON.stringify({
    drive: !!document.querySelector('.vibe-drive'),
    playing: document.querySelector('.vibe-drive').dataset.playing,
    dashes: document.querySelectorAll('.vibe-dash').length,
    hero: document.querySelector('.vibe-hero').innerText.split('\\n')[0],
  })`, true);
  const x1 = await win.webContents.executeJavaScript(CAR_X, true);
  await sleep(1500);
  const x2 = await win.webContents.executeJavaScript(CAR_X, true);
  console.log('scene', scene);
  console.log('car moves:', x1, '->', x2, Math.abs(x2 - x1) > 20 ? 'OK' : 'НЕТ ДВИЖЕНИЯ');
  fs.writeFileSync(path.join(OUT, 'drive-playing.png'), (await win.webContents.capturePage()).toPNG());

  // 2. Поиск в офлайне: подсказка и ни одного артиста из каталога
  await win.loadURL(`${BASE}#/search?q=lofi`);
  await sleep(2600);
  const off = await win.webContents.executeJavaScript(`JSON.stringify({
    hint: document.body.innerText.includes('Оффлайн: ищем только'),
    artists: document.querySelectorAll('a[href*="/artist/"]').length,
  })`, true);
  console.log('offline search', off);
  fs.writeFileSync(path.join(OUT, 'offline-search.png'), (await win.webContents.capturePage()).toPNG());

  // 3. Назад в онлайн, чтобы приложение осталось в обычном режиме
  await win.loadURL(`${BASE}#/more`);
  await sleep(1200);
  console.log('back:', await win.webContents.executeJavaScript(CLICK_MODE, true),
    '->', await win.webContents.executeJavaScript("localStorage.getItem('hm-net-mode')", true));
  console.log('motion:', await win.webContents.executeJavaScript("document.documentElement.dataset.motion", true));
  console.log('errors:', errors.length ? errors : 'нет');
  app.quit();
});
