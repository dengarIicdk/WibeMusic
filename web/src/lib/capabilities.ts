import type { HealthOut, PlayEventIn } from '../api/types';

interface Caps {
  typed: boolean;
  checkpoints: boolean;
  semantic: boolean;
}

const NONE: Caps = { typed: false, checkpoints: false, semantic: false };

let caps: Caps = NONE;
let checkedAt = 0;
let checking: Promise<Caps | null> | null = null;

/** One `/healthz` for all capability questions, kept for half a minute. `null` means the server did not answer. */
function loadCaps(): Promise<Caps | null> {
  if (Date.now() - checkedAt < 30_000) return Promise.resolve(caps);
  if (checking) return checking;
  checking = (async () => {
    let result: Caps | null = null;
    try {
      const r = await fetch('/healthz', { cache: 'no-store', signal: AbortSignal.timeout(5000) });
      if (!r.ok) throw new Error('health');
      const list = ((await r.json()) as HealthOut).capabilities ?? [];
      caps = {
        typed: list.includes('typed_favorites_v1'),
        checkpoints: list.includes('listening_checkpoints_v1'),
        semantic: list.includes('semantic_search_v1'),
      };
      checkedAt = Date.now();
      result = caps;
    } catch {
      caps = NONE;
    } finally {
      checking = null;
    }
    return result;
  })();
  return checking;
}

/** Unknown/offline servers are treated conservatively; a later request checks again. */
export async function typedFavoritesSupported(): Promise<boolean | null> {
  const c = await loadCaps();
  return c ? c.typed : null;
}

/** The Hub itself knows whether an embedder is configured; the tab is hidden without it, not broken. */
export async function semanticSearchSupported(): Promise<boolean> {
  return (await loadCaps())?.semantic ?? false;
}

export function canSendPlayEvent(event: PlayEventIn): boolean {
  if (['progress', 'interrupted', 'error'].includes(event.kind) && !checkpointsSupported()) return false;
  return typedSupported() || ((!event.target_type || event.target_type === 'track') && !event.reverts_event_id);
}

/** Cached answer of the last `/healthz` (a play event must not await the network to know its shape). */
function typedSupported(): boolean {
  return caps.typed;
}

function checkpointsSupported(): boolean {
  return caps.checkpoints;
}
