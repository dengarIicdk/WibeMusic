// Проверка правок: сцена живёт без волны, настроение заводит волну даже без подходящего исполнителя,
// офлайн/онлайн заметно разные (бейдж, плашка, жанры).
const { app, BrowserWindow } = require('electron');
const path = require('node:path');
const fs = require('node:fs');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const OUT = process.env.E2E_OUT || path.join(__dirname, 'out');
const BASE = process.env.MODE_BASE || 'http://127.0.0.1:8080/';

const CAR_X = "(() => { const c = document.querySelector('.vibe-car'); return c ? Math.round(c.getBoundingClientRect().left) : null; })()";
const CLICK = (prefix) => `(() => {
  const li = [...document.querySelectorAll('li')].find((n) => (n.textContent || '').startsWith('${prefix}'));
  const btn = (li && li.querySelector('button')) || li;
  if (!btn) return false;
  btn.click();
  return true;
})()`;

async function setMode(win, want) {
  await win.loadURL(`${BASE}#/more`);
  await sleep(1300);
  const now = await win.webContents.executeJavaScript("localStorage.getItem('hm-net-mode') || 'online'", true);
  if (now !== want) await win.webContents.executeJavaScript(CLICK('Режим'), true);
  await sleep(400);
  return win.webContents.executeJavaScript("localStorage.getItem('hm-net-mode')", true);
}

app.whenReady().then(async () => {
  const win = new BrowserWindow({ width: 1280, height: 900, show: false, backgroundColor: '#0b0b0b' });
  const errors = [];
  win.webContents.on('console-message', (e) => {
    const msg = String(e.message ?? '');
    if ((e.level === 'error' || e.level === 3) && !/DevTools|Security Warning/.test(msg)) errors.push(msg.slice(0, 160));
  });

  // анимации включены (иначе сцена честно стоит из-за системной настройки Windows)
  await win.loadURL(`${BASE}#/more`);
  await sleep(1200);
  await win.webContents.executeJavaScript("localStorage.setItem('hm-motion','on')", true);
  await win.loadURL(`${BASE}#/more`);
  await sleep(1000);
  console.log('motion:', await win.webContents.executeJavaScript("localStorage.getItem('hm-motion')", true),
    '| data-motion:', await win.webContents.executeJavaScript("document.documentElement.dataset.motion", true));

  // 1. Сцена без волны: playing="0", но машина всё равно едет
  await win.loadURL(`${BASE}#/vibe`);
  await sleep(2500);
  const play = await win.webContents.executeJavaScript(
    "document.querySelector('.vibe-drive') ? document.querySelector('.vibe-drive').dataset.playing : null", true);
  const a = await win.webContents.executeJavaScript(CAR_X, true);
  await sleep(1600);
  const b = await win.webContents.executeJavaScript(CAR_X, true);
  console.log('idle scene: playing =', play, '| car', a, '->', b, Math.abs(b - a) > 10 ? 'ЕДЕТ' : 'СТОИТ');
  fs.writeFileSync(path.join(OUT, 'fix-idle.png'), (await win.webContents.capturePage()).toPNG());

  // 2. Настроение «Утро» (раньше падало с ошибкой) должно завести волну
  const tapped = await win.webContents.executeJavaScript(`(() => {
    const t = [...document.querySelectorAll('.mood-tile')].find((n) => (n.innerText || '').includes('Утро'));
    if (!t) return false;
    t.click();
    return true;
  })()`, true);
  await sleep(9000);
  const afterMood = await win.webContents.executeJavaScript(`JSON.stringify({
    playing: document.querySelector('.vibe-drive').dataset.playing,
    hero: document.querySelector('.vibe-hero').innerText.split('\\n')[0],
    player: !!document.querySelector('[class*=mini]') || document.body.innerText.includes('играет'),
    warn: [...document.querySelectorAll('[class*=text-warn]')].map((n) => n.textContent.trim().slice(0, 70)),
  })`, true);
  console.log('mood tap:', tapped, afterMood);
  fs.writeFileSync(path.join(OUT, 'fix-mood.png'), (await win.webContents.capturePage()).toPNG());

  // 3. Офлайн: бейдж в сайдбаре, плашка на «Моём Вайбе», жанров нет
  console.log('mode ->', await setMode(win, 'offline'));
  await win.loadURL(`${BASE}#/vibe`);
  await sleep(2200);
  const offline = await win.webContents.executeJavaScript(`JSON.stringify({
    badge: document.body.innerText.includes('офлайн'),
    notice: document.body.innerText.includes('Оффлайн: играем только'),
    genres: [...document.querySelectorAll('h2')].some((h) => h.textContent.trim() === 'Жанры'),
    moods: document.querySelectorAll('.mood-tile').length,
  })`, true);
  console.log('offline vibe:', offline);
  fs.writeFileSync(path.join(OUT, 'fix-offline.png'), (await win.webContents.capturePage()).toPNG());

  // 4. Назад в онлайн: жанры и чарт на месте
  console.log('mode ->', await setMode(win, 'online'));
  await win.loadURL(`${BASE}#/vibe`);
  await sleep(2600);
  const online = await win.webContents.executeJavaScript(`JSON.stringify({
    notice: document.body.innerText.includes('Оффлайн: играем только'),
    genres: [...document.querySelectorAll('h2')].some((h) => h.textContent.trim() === 'Жанры'),
    chart: [...document.querySelectorAll('h2')].some((h) => h.textContent.includes('чарт')),
  })`, true);
  console.log('online vibe:', online);
  fs.writeFileSync(path.join(OUT, 'fix-online.png'), (await win.webContents.capturePage()).toPNG());
  console.log('errors:', errors.length ? errors : 'нет');
  app.quit();
});
