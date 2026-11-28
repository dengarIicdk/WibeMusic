import { useEffect, useState } from 'react';
import QRCode from 'qrcode';

/** QR of a server address, drawn locally (no external service: the address never leaves this machine). */
export function QrCode({ value, size = 176 }: { value: string; size?: number }) {
  const [src, setSrc] = useState<string>();
  useEffect(() => {
    let alive = true;
    setSrc(undefined);
    QRCode.toDataURL(value, { margin: 1, width: size * 2, errorCorrectionLevel: 'M' })
      .then((url) => {
        if (alive) setSrc(url);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [value, size]);
  if (!src) return <div className="skeleton rounded-lg" style={{ width: size, height: size }} aria-hidden="true" />;
  return (
    <img
      src={src}
      width={size}
      height={size}
      alt={`QR-код: ${value}`}
      className="rounded-lg bg-white p-1"
      draggable={false}
    />
  );
}
