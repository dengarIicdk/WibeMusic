import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { QrCode } from '../components/QrCode';
import { Button, Card, ErrorState, PageHeader, SkeletonRows, Spinner, cx } from '../components/ui';
import { useAsync } from '../lib/hooks';
import { toast } from '../lib/ui';

/** «Ещё» → «С телефона»: LAN-режим, адрес с QR, вход администратора и адрес для удалённого доступа. */
export function PhonePage() {
  const network = useAsync((s) => api.network(s), []);
  const [busy, setBusy] = useState<string | null>(null);
  const [restarting, setRestarting] = useState(false);
  const [password, setPassword] = useState<string | null>(null);
  const [remote, setRemote] = useState('');
  const [check, setCheck] = useState<'idle' | 'ok' | 'fail'>('idle');

  useEffect(() => {
    if (network.data) setRemote(network.data.public_url);
  }, [network.data]);

  const restartAndWait = () => {
    setRestarting(true);
    const started = Date.now();
    const timer = window.setInterval(async () => {
      try {
        const res = await fetch('/healthz', { cache: 'no-store' });
        if (res.ok) {
          window.clearInterval(timer);
          window.location.reload();
        }
      } catch {
        /* still restarting */
      }
      if (Date.now() - started > 60_000) window.clearInterval(timer);
    }, 1500);
  };

  const toggleLan = async () => {
    const next = !(network.data?.lan ?? false);
    setBusy('lan');
    try {
      const data = await api.saveNetwork({ lan: next });
      network.setData(data);
      toast(next ? 'LAN включён: телефон в той же Wi-Fi увидит приложение' : 'LAN выключен: приложение снова только на этом компьютере', 'success');
      restartAndWait();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Не удалось переключить LAN', 'error');
    } finally {
      setBusy(null);
    }
  };

  const reveal = async () => {
    setBusy('password');
    try {
      const data = await api.revealPassword();
      setPassword(data.password);
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Не удалось получить пароль', 'error');
    } finally {
      setBusy(null);
    }
  };

  const copyPassword = async () => {
    if (!password) return;
    try {
      await navigator.clipboard.writeText(password);
      toast('Пароль скопирован', 'success');
    } catch {
      toast('Не удалось скопировать', 'error');
    }
  };

  const checkRemote = async () => {
    const url = remote.trim().replace(/\/+$/, '');
    if (!url) return;
    setCheck('idle');
    const ctl = new AbortController();
    const timer = window.setTimeout(() => ctl.abort(), 3000);
    try {
      const res = await fetch(`${url}/healthz`, { signal: ctl.signal, cache: 'no-store' });
      setCheck(res.ok ? 'ok' : 'fail');
    } catch {
      setCheck('fail');
    } finally {
      window.clearTimeout(timer);
    }
  };

  const saveRemote = async () => {
    setBusy('remote');
    try {
      const data = await api.saveNetwork({ public_url: remote.trim() });
      network.setData(data);
      toast('Внешний адрес сохранён', 'success');
      restartAndWait();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Не удалось сохранить адрес', 'error');
    } finally {
      setBusy(null);
    }
  };

  if (network.loading && !network.data) return <SkeletonRows n={4} />;
  if (network.error && !network.data) return <ErrorState text={network.error} onRetry={() => network.reload()} />;
  const n = network.data!;
  const phoneUrl = n.lan_url ?? '';

  return (
    <div className="pb-8">
      <PageHeader title="С телефона" sub="Слушать музыку с телефона в своей Wi-Fi и вне дома" />

      {restarting && (
        <Card className="mx-4 mb-3 flex items-center gap-3 p-4">
          <Spinner size={18} />
          <span className="text-sm">Применяем настройку и перезапускаем службы…</span>
        </Card>
      )}

      <Card className="mx-4 mb-3 p-4">
        <div className="flex items-center justify-between gap-3">
          <div className="min-w-0">
            <div className="text-sm font-semibold">LAN-режим</div>
            <div className="mt-0.5 text-xs text-muted">
              {n.lan ? 'Телефон в той же Wi-Fi может открыть приложение' : 'Приложение открыто только на этом компьютере'}
            </div>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={n.lan}
            onClick={toggleLan}
            disabled={busy !== null || restarting}
            className={cx('relative h-7 w-12 shrink-0 rounded-full transition-colors disabled:opacity-60', n.lan ? 'bg-accent' : 'bg-line')}
          >
            <span className={cx('absolute top-0.5 h-6 w-6 rounded-full bg-white shadow transition-all', n.lan ? 'left-[22px]' : 'left-0.5')} />
          </button>
        </div>

        {n.lan && (
          <div className="mt-4">
            {phoneUrl ? (
              <div className="flex flex-col items-center gap-2">
                <QrCode value={phoneUrl} />
                <code className="break-all text-center text-sm font-semibold">{phoneUrl}</code>
                <span className="text-[11px] text-muted">Наведите камеру телефона или откройте адрес вручную</span>
              </div>
            ) : (
              <p className="text-xs text-warn">Не удалось определить адрес в локальной сети. Проверьте подключение к Wi-Fi.</p>
            )}
            {!n.desktop && (
              <p className="mt-3 text-[11px] leading-relaxed text-muted">
                Службы запускаются вне приложения: переключатель сохранит настройку, но перезапустить их нужно вам.
              </p>
            )}
          </div>
        )}
      </Card>

      <Card className="mx-4 mb-3 p-4">
        <h2 className="text-sm font-semibold">Вход с телефона</h2>
        <div className="mt-2 flex items-baseline justify-between gap-3 text-sm">
          <span className="text-muted">Логин</span>
          <span className="font-medium">{n.admin_user}</span>
        </div>
        <div className="mt-2 flex items-baseline justify-between gap-3 text-sm">
          <span className="text-muted">Пароль</span>
          <span className="font-mono text-xs">{password ?? '••••••••'}</span>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          {n.password_available ? (
            password ? (
              <Button small variant="secondary" icon="paste" onClick={copyPassword}>Скопировать пароль</Button>
            ) : (
              <Button small variant="secondary" icon="lock" busy={busy === 'password'} onClick={reveal}>Показать пароль</Button>
            )
          ) : (
            <span className="text-xs text-muted">Пароль хранится только в настольной сборке.</span>
          )}
        </div>
      </Card>

      <Card className="mx-4 mb-3 p-4">
        <h2 className="text-sm font-semibold">Удалённый доступ</h2>
        <p className="mt-1 text-xs leading-relaxed text-muted">
          Вне дома телефон не видит компьютер по локальной сети. Поставьте Tailscale на этот ПК и на телефон (вход
          каждый под своим аккаунтом), опубликуйте Hub командой <code className="text-fg">tailscale serve</code> и
          вставьте сюда адрес вида <code className="text-fg">https://имя-пк.tailnet.ts.net</code>. Funnel не включайте:
          это публичный интернет.
        </p>
        <input
          value={remote}
          onChange={(e) => {
            setRemote(e.target.value);
            setCheck('idle');
          }}
          spellCheck={false}
          autoCapitalize="off"
          placeholder="https://имя-пк.tailnet.ts.net"
          className="mt-2 w-full rounded-lg border border-line bg-bg px-3 py-2 text-sm outline-none focus-visible:border-accent"
        />
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Button small variant="secondary" icon="refresh" onClick={checkRemote} disabled={!remote.trim()}>Проверить</Button>
          <Button small busy={busy === 'remote'} onClick={saveRemote}>Сохранить адрес</Button>
          {check !== 'idle' && (
            <span className={cx('text-xs font-semibold', check === 'ok' ? 'text-accent' : 'text-danger')}>
              {check === 'ok' ? 'Отвечает' : 'Не отвечает за 3 секунды'}
            </span>
          )}
        </div>
        {n.public_url && <p className="mt-2 break-all text-[11px] text-muted">Сейчас: {n.public_url}</p>}
      </Card>

      <Card className="mx-4 p-4">
        <p className="text-[11.5px] leading-relaxed text-muted">
          LAN-режим виден всем в вашей Wi-Fi — включайте его только в доверенной сети. Телефон открывает приложение
          по адресу выше и входит своим логином; на самом компьютере вход остаётся автоматическим.
        </p>
      </Card>
    </div>
  );
}
