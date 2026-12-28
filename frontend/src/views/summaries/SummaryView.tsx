import React from 'react';
import { Alert, Box, Button, Chip, MenuItem, Paper, Stack, TextField, Typography } from '@mui/material';
import { api } from '../../lib/api';
import { Patient } from '../../lib/types';
type Share = { id: string; status: 'active' | 'expired' | 'revoked'; expires_at: string; accesses: number; last_accessed_at: string | null };
type Summary = { id: string; period_start: string; period_end: string; sections: string[]; generated_at: string; downloadable: boolean; shares: Share[] };
const PERIODS = [{ days: 7, label: 'Last 7 days' }, { days: 30, label: 'Last 30 days' }, { days: 90, label: 'Last 90 days' }];
const EXPIRY = [{ hours: 1, label: '1 hour' }, { hours: 24, label: '24 hours' }, { hours: 72, label: '3 days' }, { hours: 168, label: '7 days' }];

function localDate(zone: string, plusDays: number) {
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(Date.now() + plusDays * 86400000));
  return parts;
}

export function SummaryView({ patient }: { patient: Patient | null }) {
  const scopes = patient?.scopes ?? [];
  const canRead = scopes.includes('summary:read'); const canCreate = scopes.includes('summary:create');
  const [items, setItems] = React.useState<Summary[]>([]); const [error, setError] = React.useState(''); const [busy, setBusy] = React.useState(false);
  const [days, setDays] = React.useState(30); const [hours, setHours] = React.useState(24);
  const [fresh, setFresh] = React.useState<{ id: string; url: string } | null>(null); const [copied, setCopied] = React.useState(false);

  async function load() {
    if (!patient || !canRead) return;
    try { setItems((await api<{ items: Summary[] }>(`/patients/${patient.id}/summaries`)).items); } catch (e) { setError((e as Error).message); }
  }
  React.useEffect(() => { void load(); }, [patient?.id]);
  async function run(action: () => Promise<void>) { setBusy(true); setError(''); try { await action(); await load(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } }

  if (!patient) return null;
  const base = `/patients/${patient.id}/summaries`;
  const create = () => run(async () => { await api(base, { method: 'POST', body: JSON.stringify({ period_start: localDate(patient.timezone, 1 - days), period_end: localDate(patient.timezone, 1) }) }); });
  const makeShare = (s: Summary) => run(async () => {
    const link = await api<{ path: string }>(`${base}/${s.id}/shares`, { method: 'POST', body: JSON.stringify({ expires_in_hours: hours }) });
    setFresh({ id: s.id, url: `${window.location.origin}${link.path}` }); setCopied(false);
  });
  const revoke = (s: Summary, share: Share) => run(async () => { await api(`${base}/${s.id}/shares/${share.id}/revoke`, { method: 'POST' }); });
  const when = (iso: string) => new Date(iso).toLocaleString(undefined, { timeZone: patient.timezone });

  return <Stack spacing={2} component="section" aria-label="Doctor summary">
    <Box><Typography variant="h5" component="h2">Doctor summary and share link</Typography>
      <Typography color="text.secondary">A PDF of the medicines, adherence, vitals and symptoms you are allowed to see.</Typography></Box>
    {!canRead && <Alert severity="info">Your permissions do not include doctor summaries.</Alert>}
    {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
    {canRead && <>
      <Alert severity="info">A share link lets anyone who has it open one prepared PDF without signing in, until it expires or you withdraw it. Share it only with the person you mean to. Withdrawing a link, or removing the person who made it from the care circle, stops it immediately.</Alert>
      {canCreate && <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems={{ sm: 'center' }}>
        <TextField select size="small" label="Summary period" value={days} onChange={e => setDays(Number(e.target.value))} sx={{ minWidth: 180 }}>{PERIODS.map(p => <MenuItem key={p.days} value={p.days}>{p.label}</MenuItem>)}</TextField>
        <Button variant="contained" disabled={busy} onClick={create}>Create summary</Button>
      </Stack>}
      {canCreate && <TextField select size="small" label="Link expires after" value={hours} onChange={e => setHours(Number(e.target.value))} sx={{ maxWidth: 220 }}>{EXPIRY.map(p => <MenuItem key={p.hours} value={p.hours}>{p.label}</MenuItem>)}</TextField>}
      {items.length === 0 && <Typography color="text.secondary">No summaries yet.</Typography>}
      {items.map(s => <Paper key={s.id} variant="outlined" sx={{ p: 2 }} data-testid="summary-item"><Stack spacing={1}>
        <Typography fontWeight={600}>{when(s.period_start).split(',')[0]} to {when(new Date(new Date(s.period_end).getTime() - 1000).toISOString()).split(',')[0]}</Typography>
        <Typography variant="body2" color="text.secondary">Prepared {when(s.generated_at)} · includes {s.sections.join(', ')}</Typography>
        <Stack direction="row" spacing={1} flexWrap="wrap">
          {s.downloadable ? <Button size="small" variant="outlined" component="a" href={`/api/v1${base}/${s.id}/pdf`} target="_blank" rel="noopener noreferrer">Open PDF</Button>
            : <Chip size="small" label="Contains records you cannot read" />}
          {canCreate && s.downloadable && <Button size="small" variant="outlined" disabled={busy} onClick={() => makeShare(s)}>Create share link</Button>}
        </Stack>
        {fresh?.id === s.id && <Alert severity="success" data-testid="fresh-link" action={<Button color="inherit" size="small" onClick={() => { void navigator.clipboard?.writeText(fresh.url); setCopied(true); }}>{copied ? 'Copied' : 'Copy'}</Button>}>
          Copy this link now. For safety it cannot be shown again.<br /><code data-testid="share-url" style={{ wordBreak: 'break-all' }}>{fresh.url}</code></Alert>}
        {s.shares.map(l => <Stack key={l.id} direction="row" spacing={1} alignItems="center" flexWrap="wrap" data-testid="share-row">
          <Chip size="small" color={l.status === 'active' ? 'success' : 'default'} label={l.status} />
          <Typography variant="body2">{l.status === 'active' ? `expires ${when(l.expires_at)}` : `expired or withdrawn · was due ${when(l.expires_at)}`} · opened {l.accesses} time{l.accesses === 1 ? '' : 's'}</Typography>
          {canCreate && l.status === 'active' && <Button size="small" color="error" disabled={busy} onClick={() => revoke(s, l)}>Withdraw link</Button>}
        </Stack>)}
      </Stack></Paper>)}
    </>}
  </Stack>;
}
