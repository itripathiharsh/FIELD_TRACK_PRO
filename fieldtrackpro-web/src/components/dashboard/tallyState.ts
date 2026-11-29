import type { TallyIntegrationStatus } from '../../types';
import { formatIstDateTime } from '../../utils/ist';

export type Tone = 'ok' | 'warn' | 'bad' | 'none';

function ago(iso: string | null | undefined, now: number): string | null {
  if (!iso) return null;
  const s = Math.max(0, (now - new Date(iso).getTime()) / 1000);
  if (s < 90) return 'just now';
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 172800) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}

/**
 * ONE plain statement of the Tally connection, from the backend's sync_state (the same heartbeat rule the health
 * monitor uses: no heartbeat for 3 minutes = offline). "Last data sync" is when data last arrived, which can be
 * much older than "now" - both are shown so the figures' age is never hidden.
 */
export function tallyState(st: TallyIntegrationStatus | null, now = Date.now()): { tone: Tone; title: string; detail: string } {
  if (!st) return { tone: 'none', title: 'Tally status unknown', detail: 'The Tally status could not be loaded.' };
  const state = st.sync_state ?? (st.agent_status === 'NOT_CONFIGURED' ? 'NOT_CONFIGURED' : st.agent_status === 'ONLINE' ? (st.is_connected ? 'OK' : 'TALLY_UNAVAILABLE') : 'OFFLINE');
  const data = st.last_sync_at ? `Data last received ${formatIstDateTime(st.last_sync_at)} IST (${ago(st.last_sync_at, now)}).` : 'No data received yet.';
  const heard = st.last_heartbeat_at ? `last signal ${formatIstDateTime(st.last_heartbeat_at)} IST (${ago(st.last_heartbeat_at, now)})` : 'no signal yet';
  switch (state) {
    case 'NOT_CONFIGURED':
      return { tone: 'none', title: 'Tally not connected yet', detail: 'No Tally connection has been set up.' };
    case 'OK':
      return { tone: 'ok', title: 'Tally connected', detail: data };
    case 'SYNCING':
      return { tone: 'ok', title: 'Tally connected · catching up', detail: `Loading data from Tally. ${data}` };
    case 'DEGRADED':
      return { tone: 'warn', title: 'Tally connected · some records need attention', detail: `Some records were held back or rejected. ${data}` };
    case 'STALLED':
      return { tone: 'warn', title: 'Tally updates have stopped', detail: `The agent is running but has not finished an update recently. ${data}` };
    case 'TALLY_UNAVAILABLE':
      return { tone: 'warn', title: 'Tally is closed on the office computer', detail: `The FieldTrack agent is running, but Tally is not open. ${data}` };
    case 'OFFLINE':
    default:
      return { tone: 'bad', title: 'Tally connection lost', detail: `No signal from the office computer (${heard}). Figures are as of the last data received. ${data}` };
  }
}
