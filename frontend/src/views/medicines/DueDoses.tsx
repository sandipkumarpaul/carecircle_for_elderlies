import React from 'react';
import { Alert, AlertTitle, Box, Button, Chip, Paper, Stack, Typography } from '@mui/material';
import { api } from '../../lib/api';

type DueDose = {
  id: string; medicine_name: string; generic_name: string; strength: string; quantity: string; unit: string;
  timezone: string; instructions: string | null; scheduled_at: string; grace_until: string;
  snoozed_until: string | null; snooze_count: number; can_snooze: boolean; state: 'due' | 'snoozed' | 'overdue';
};
type Action = 'taken' | 'skipped' | 'snoozed';
const done: Record<Action, string> = { taken: 'marked as taken', skipped: 'marked as skipped', snoozed: 'snoozed for 10 minutes' };

function time(value: string, zone: string) {
  return new Date(value).toLocaleTimeString('en-GB', { timeZone: zone, hour: '2-digit', minute: '2-digit' });
}

// CC-07: in-app due reminder with Taken / Skip / Snooze responses.
export function DueDoses({ patientId, canAnswer, refreshKey }: { patientId: string; canAnswer: boolean; refreshKey?: unknown }) {
  const [items, setItems] = React.useState<DueDose[]>([]);
  const [error, setError] = React.useState(''); const [notice, setNotice] = React.useState('');
  const [busy, setBusy] = React.useState<string | null>(null);
  const path = `/patients/${patientId}/doses`;
  const load = React.useCallback(async () => {
    try { setItems((await api<{ items: DueDose[] }>(`${path}/due`)).items); setError(''); }
    catch (e) { setError((e as Error).message); }
  }, [path]);
  React.useEffect(() => {
    void load();
    const timer = window.setInterval(() => { if (!document.hidden) void load(); }, 60000);
    return () => clearInterval(timer);
  }, [load, refreshKey]);
  async function answer(dose: DueDose, action: Action) {
    setBusy(dose.id); setError(''); setNotice('');
    try {
      // One key per click: a network retry of the same click cannot record twice.
      await api(`${path}/${dose.id}/adherence`, { method: 'POST', body: JSON.stringify({ action, idempotency_key: crypto.randomUUID() }) });
      setNotice(`${dose.medicine_name} ${done[action]}.`);
      await load();
    } catch (e) { setError((e as Error).message); await load(); }
    finally { setBusy(null); }
  }
  const waiting = items.filter(d => d.state !== 'snoozed');
  return <Stack spacing={2} aria-label="Due doses">
    <Typography component="h3" variant="h6">Due now</Typography>
    {waiting.length > 0 && <Alert severity="warning" role="alert" data-testid="due-reminder">
      <AlertTitle>Medicine reminder</AlertTitle>
      {waiting.length === 1 ? `${waiting[0].medicine_name} is due now.` : `${waiting.length} doses are due now.`}
    </Alert>}
    {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
    {notice && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}
    {items.map(d => <Paper key={d.id} variant="outlined" sx={{ p: 2 }} data-testid="due-dose">
      <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent="space-between" gap={1}>
        <Box>
          <Typography fontWeight={600}>{d.medicine_name} · {d.strength} · {d.quantity} {d.unit}</Typography>
          <Typography variant="body2">Scheduled {time(d.scheduled_at, d.timezone)} · respond by {time(d.grace_until, d.timezone)} ({d.timezone})</Typography>
          {d.instructions && <Typography variant="body2" sx={{ overflowWrap: 'anywhere' }}>{d.instructions}</Typography>}
          {d.state === 'snoozed' && d.snoozed_until && <Typography variant="body2">Snoozed until {time(d.snoozed_until, d.timezone)}</Typography>}
          {d.state === 'overdue' && <Typography variant="body2">Past the response window. You can still record it truthfully.</Typography>}
        </Box>
        <Chip size="small" label={d.state} color={d.state === 'overdue' ? 'error' : d.state === 'due' ? 'warning' : 'default'} sx={{ alignSelf: 'flex-start' }} />
      </Stack>
      {canAnswer && <Stack direction="row" spacing={1} sx={{ mt: 1 }}>
        <Button variant="contained" disabled={busy === d.id} onClick={() => void answer(d, 'taken')}>Taken</Button>
        <Button disabled={busy === d.id} onClick={() => void answer(d, 'skipped')}>Skip</Button>
        <Button disabled={busy === d.id || !d.can_snooze} onClick={() => void answer(d, 'snoozed')}>Snooze 10 min</Button>
      </Stack>}
      {canAnswer && d.state !== 'overdue' && <Typography variant="caption">{2 - d.snooze_count} snoozes left</Typography>}
    </Paper>)}
    {!items.length && <Typography>No doses are due right now.</Typography>}
    {!canAnswer && items.length > 0 && <Typography variant="body2">You can view due doses but not record responses for this patient.</Typography>}
  </Stack>;
}
