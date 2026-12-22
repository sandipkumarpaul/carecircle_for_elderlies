import React from 'react';
import { Alert, Box, Button, Chip, Paper, Stack, Typography } from '@mui/material';
import { api } from '../../lib/api';
import { Page, Patient } from '../../lib/types';
import { Digest, DeliveryState, dateTime, deliveryText, shown, unanswered } from './analyticsTypes';

const chipColor: Record<DeliveryState, 'default' | 'success' | 'error' | 'warning'> = { pending: 'warning', sent: 'success', failed: 'error', cancelled: 'default' };

// Weekly digest history. A digest is a snapshot: its numbers stay as they were when it was made.
export function DigestHistory({ patient, canManage }: { patient: Patient; canManage: boolean }) {
  const [page, setPage] = React.useState<Page<Digest>>({ items: [], total: 0, offset: 0, limit: 5 });
  const [error, setError] = React.useState(''); const [notice, setNotice] = React.useState(''); const [busy, setBusy] = React.useState(false);
  const base = `/patients/${patient.id}/digests`;

  async function load(offset = 0) {
    try { setPage(await api<Page<Digest>>(`${base}?offset=${offset}&limit=5`)); } catch (e) { setError((e as Error).message); }
  }
  React.useEffect(() => { void load(); }, [patient.id]);

  async function create() {
    setBusy(true); setError(''); setNotice('');
    try {
      const made = await api<Digest>(base, { method: 'POST', body: JSON.stringify({}) });
      setNotice(made.status === 'no_doses' ? 'No doses were due last week, so there is nothing to email.'
        : 'Digest for the last completed week is ready. Emails go out when the digest sender runs.');
      await load();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  return <Paper variant="outlined" component="section" aria-label="Weekly digests" sx={{ p: 3 }}><Stack spacing={2}>
    <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent="space-between" gap={2}>
      <Box><Typography variant="h6" component="h3">Weekly digests</Typography>
        <Typography variant="body2" color="text.secondary">One email per week to each care-circle member who can see dose history. Digests are made after Monday 09:00 patient time and cover the week that just ended.</Typography></Box>
      {canManage && <Button variant="outlined" disabled={busy} onClick={create} sx={{ alignSelf: 'flex-start' }}>Create digest for last week</Button>}
    </Stack>
    {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
    {notice && <Alert severity="success" role="status" onClose={() => setNotice('')}>{notice}</Alert>}
    {!page.items.length && <Typography>No weekly digests yet.</Typography>}
    {page.items.map(d => <Box key={d.id} data-testid="digest" sx={{ borderTop: '1px solid #e0e7e2', pt: 1.5 }}>
      <Stack direction="row" justifyContent="space-between" flexWrap="wrap" gap={1}>
        <Typography fontWeight={700}>Week of {d.week_start} to {d.week_end}</Typography>
        {d.my_delivery && <Chip size="small" color={chipColor[d.my_delivery.status]} label={`You: ${deliveryText[d.my_delivery.status]}`} />}
      </Stack>
      {d.status === 'no_doses'
        ? <Typography variant="body2" color="text.secondary">No doses were due this week, so no email was sent.</Typography>
        : <Typography variant="body2">Adherence {shown(d.adherence_percent)} · on time {shown(d.on_time_percent)} · {d.taken} of {d.eligible} doses taken · {d.skipped} skipped · {unanswered(d)} missed or not confirmed
          {d.previous_adherence_percent !== null && ` · previous week ${d.previous_adherence_percent}%`}</Typography>}
      <Typography variant="caption" color="text.secondary">Made {dateTime(d.generated_at, patient.timezone)}. Numbers are fixed at that moment; later confirmations show in the dashboard above.</Typography>
      {d.deliveries && d.deliveries.length > 0 && <Stack spacing={0.5} sx={{ mt: 1 }}>{d.deliveries.map((x, i) => <Typography key={i} variant="body2">
        {x.name}: {deliveryText[x.status]}{x.attempts ? ` (${x.attempts} attempt${x.attempts === 1 ? '' : 's'})` : ''}
        {x.next_attempt_at && x.attempts > 0 ? `, next try ${dateTime(x.next_attempt_at, patient.timezone)}` : ''}{x.last_error ? ` · last error: ${x.last_error}` : ''}</Typography>)}</Stack>}
    </Box>)}
    {page.total > page.limit && <Stack direction="row" alignItems="center" gap={2}>
      <Button disabled={!page.offset} onClick={() => void load(Math.max(0, page.offset - page.limit))}>Newer</Button>
      <Typography variant="body2">{page.offset + 1}–{Math.min(page.offset + page.limit, page.total)} of {page.total}</Typography>
      <Button disabled={page.offset + page.limit >= page.total} onClick={() => void load(page.offset + page.limit)}>Older</Button></Stack>}
  </Stack></Paper>;
}
