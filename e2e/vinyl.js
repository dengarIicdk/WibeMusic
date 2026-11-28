// «Винил вайба»: снимает плеер (большая пластинка с тонармом) и мини-плеер с пластинкой 44 px.
// Запуск: electron.exe vinyl.js  (нужен работающий Hub на 127.0.0.1:8080)
const { app, BrowserWindow } = require('electron');
const path = require('node:path');
const fs = require('node:fs');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const OUT = process.env.E2E_OUT || path.join(__dirname, 'out');
// без ?embedded=1: в обычном браузерном режиме мини-плеер ведёт на /player (большая пластинка)
const BASE = process.env.VINYL_BASE || 'http://127.0.0.1:8080/';

app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');

const shot = async (win, name) => {
  const img = await win.webContents.capturePage();
  fs.writeFileSync(path.join(OUT, name), img.toPNG());
  console.log('saved', name, img.getSize());
};

app.whenReady().then(async () => {
  const win = new BrowserWindow({ width: 900, height: 980, show: false, backgroundColor: '#0b0b0b' });
  const errors = [];
  win.webContents.on('console-message', (e) => {
    const msg = String(e.message ?? '');
    if ((e.level === 'error' || e.level === 3) && !/DevTools|Security Warning/.test(msg)) errors.push(msg.slice(0, 160));
  });

  await win.loadURL(`${BASE}#/library`);
  await sleep(2500);
  // первая строка библиотеки: запускаем прослушивание
  const clicked = await win.webContents.executeJavaScript(
    `(() => {
       const row = document.querySelector('main button, main a[href*="/album"], main a[href*="/artist"]');
       if (!row) return 'no row';
       row.click();
       return row.textContent.replace(/\\s+/g, ' ').slice(0, 60);
     })()`,
    true,
  );
  console.log('clicked:', clicked);
  await sleep(6000);

  await win.loadURL(`${BASE}#/player`);
  await sleep(3000);
  const state = await win.webContents.executeJavaScript(
    `JSON.stringify({
       vinyl: document.querySelectorAll('.vinyl').length,
       playing: !!document.querySelector('.vinyl-playing'),
       arm: !!document.querySelector('.vinyl-arm'),
       title: document.body.innerText.replace(/\\s+/g, ' ').slice(0, 90),
     })`,
    true,
  );
  console.log('player:', state);
  console.log('where:', await win.webContents.executeJavaScript(`location.href`, true));
  await sleep(2500);
  await shot(win, 'vinyl-player.png');

  // мини-плеер: узкое окно, страница поиска (там мини-плеер над таб-баром)
  await win.setContentSize(420, 860);
  await win.loadURL(`${BASE}#/search`);
  await sleep(1500);
  const mini = await win.webContents.executeJavaScript(
    `JSON.stringify({ vinyl: document.querySelectorAll('.vinyl').length, playing: !!document.querySelector('.vinyl-playing') })`,
    true,
  );
  console.log('mini:', mini);
  await sleep(1200);
  await shot(win, 'vinyl-mini.png');

  console.log('errors:', errors.length ? errors : 'нет');
  app.quit();
});
