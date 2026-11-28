// Кадры «Мой Вайб» после наполнения: настольный и узкий, плюс счётчики секций.
const { app, BrowserWindow } = require('electron');
const path = require('node:path');
const fs = require('node:fs');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const OUT = process.env.E2E_OUT || path.join(__dirname, 'out');
const BASE = process.env.VIBE_BASE || 'http://127.0.0.1:8080/';

app.whenReady().then(async () => {
  const win = new BrowserWindow({ width: 1280, height: 900, show: false, backgroundColor: '#0b0b0b' });
  const errors = [];
  win.webContents.on('console-message', (e) => {
    const msg = String(e.message ?? '');
    if ((e.level === 'error' || e.level === 3) && !/DevTools|Security Warning/.test(msg)) errors.push(msg.slice(0, 160));
  });
  for (const [name, w, h] of [['vibe-desktop.png', 1280, 900], ['vibe-mobile.png', 420, 900]]) {
    await win.setContentSize(w, h);
    await win.loadURL(`${BASE}#/vibe`);
    await sleep(3500);
    const info = await win.webContents.executeJavaScript(`JSON.stringify({
      moods: document.querySelectorAll('.mood-tile').length,
      genres: document.querySelectorAll('a[href*="/catalog/genre/"]').length,
      sections: [...document.querySelectorAll('h2')].map(h => h.textContent.trim()),
      hero: !!document.querySelector('.vibe-hero-bg') && document.querySelector('.vibe-hero-bg').naturalWidth > 0,
      rows: document.querySelectorAll('.no-scrollbar').length,
    })`, true);
    console.log(name, info);
    fs.writeFileSync(path.join(OUT, name), (await win.webContents.capturePage()).toPNG());
  }
  console.log('errors:', errors.length ? errors : 'нет');
  app.quit();
});
