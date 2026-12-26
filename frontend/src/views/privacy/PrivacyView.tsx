import React from 'react';
import { Alert, Box, Button, Checkbox, Dialog, DialogActions, DialogContent, DialogTitle, Divider, FormControlLabel, MenuItem, Paper, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Typography } from '@mui/material';
import { api } from '../../lib/api';
import { Page, Patient } from '../../lib/types';

// CC-20 (Sandip): who viewed or changed the record, a private expiring export, and verified erasure.
type Entry = { id: string; occurred_at: string; actor_name: string | null; action: string };
type ExportFile = { id: string; status: 'ready' | 'expired' | 'withdrawn'; created_at: string; expires_at: string; size_bytes: number };
type Receipt = { id: string; patient_ref: string; completed_at: string; removed_total: number; removed_counts: Record<string, number> };
const noEntries: Page<Entry> = { items: [], total: 0, offset: 0, limit: 10 };
const label = (action: string) => { const text = action.replace(/[._-]/g, ' '); return text[0].toUpperCase() + text.slice(1); };

export function PrivacyView({ patient, onErased }: { patient: Patient | null; onErased: (name: string, removed: number) => void }) {
  const allowed = !!patient?.scopes.includes('privacy:manage');
  const path = `/patients/${patient?.id}`;
  const [log, setLog] = React.useState(noEntries); const [kind, setKind] = React.useState('');
  const [files, setFiles] = React.useState<ExportFile[]>([]); const [canErase, setCanErase] = React.useState(false); const [hours, setHours] = React.useState('24');
  const [receipts, setReceipts] = React.useState<Receipt[]>([]);
  const [confirming, setConfirming] = React.useState(false); const [name, setName] = React.useState(''); const [understood, setUnderstood] = React.useState(false);
  const [busy, setBusy] = React.useState(false); const [error, setError] = React.useState(''); const [notice, setNotice] = React.useState('');

  async function act(work: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('');
    try { await work(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  async function loadLog(offset = 0, only = kind) {
    const params = new URLSearchParams({ offset: String(offset), limit: '10' });
    if (only) params.set('kind', only);
    setLog(await api<Page<Entry>>(`${path}/audit?${params}`));
  }
  async function loadFiles() {
    const result = await api<{ items: ExportFile[]; can_erase: boolean }>(`${path}/privacy/exports`);
    setFiles(result.items); setCanErase(result.can_erase);
  }
  React.useEffect(() => { void act(async () => {
    setReceipts((await api<{ items: Receipt[] }>('/privacy/erasures')).items);
    if (allowed) { await loadLog(); await loadFiles(); }
  }); }, []);

  async function download(file: ExportFile) {
    try {
      const data = await api<unknown>(`${path}/privacy/exports/${file.id}/download`);
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
      const link = document.createElement('a'); link.href = url; link.download = 'carecircle-export.json'; link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } finally { await loadFiles(); }
    await loadLog(); setNotice('Export downloaded. Keep the file somewhere private.');
  }
  async function erase() {
    if (!patient) return;
    const receipt = await api<Receipt>(`${path}/privacy/erasures`, { method: 'POST', body: JSON.stringify({ confirm_name: name, understood }) });
    setConfirming(false); onErased(patient.display_name, receipt.removed_total);
  }
  const time = (iso: string) => new Date(iso).toLocaleString();

  if (!allowed && !receipts.length) return patient ? <Alert severity="info">Your permissions do not include this patient’s privacy controls.</Alert> : null;
  return <Paper variant="outlined" sx={{ p: { xs: 2, sm: 3 } }}><Stack spacing={2}>
    <Typography component="h2" variant="h5">Privacy controls</Typography>
    {error && !confirming && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}{notice && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}
    {allowed && patient && <>
      <Typography component="h3" variant="h6">Who viewed or changed this record</Typography>
      <Typography variant="body2">Shows who, what area and when. It never contains health details. Repeated views within 10 minutes count once.</Typography>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems={{ sm: 'center' }}>
        <TextField select label="Show activity" value={kind} onChange={e => { setKind(e.target.value); void act(() => loadLog(0, e.target.value)); }} sx={{ minWidth: 180 }}><MenuItem value="">Everything</MenuItem><MenuItem value="view">Views only</MenuItem><MenuItem value="change">Changes only</MenuItem></TextField>
        <Button disabled={busy} onClick={() => void act(() => loadLog())}>Refresh activity</Button><Typography role="status">{log.total} entries</Typography>
      </Stack>
      <TableContainer><Table size="small"><TableHead><TableRow><TableCell>When</TableCell><TableCell>Who</TableCell><TableCell>Activity</TableCell></TableRow></TableHead><TableBody>
        {log.items.map(e => <TableRow key={e.id} data-testid="audit-entry"><TableCell>{time(e.occurred_at)}</TableCell><TableCell>{e.actor_name ?? 'System'}</TableCell><TableCell>{label(e.action)}</TableCell></TableRow>)}
      </TableBody></Table></TableContainer>
      <Stack direction="row"><Button disabled={busy || !log.offset} onClick={() => void act(() => loadLog(log.offset - 10))}>Newer</Button><Button disabled={busy || log.offset + 10 >= log.total} onClick={() => void act(() => loadLog(log.offset + 10))}>Older</Button></Stack>
      <Divider />
      <Typography component="h3" variant="h6">Export a copy</Typography>
      <Typography variant="body2">Creates a file with everything you are allowed to see for {patient.display_name}. Only you can download it, and it is deleted when it expires. A new export replaces your previous one.</Typography>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems={{ sm: 'center' }}>
        <TextField select label="Export expires after" value={hours} onChange={e => setHours(e.target.value)} sx={{ minWidth: 180 }}><MenuItem value="1">1 hour</MenuItem><MenuItem value="24">24 hours</MenuItem><MenuItem value="72">3 days</MenuItem></TextField>
        <Button variant="contained" disabled={busy} onClick={() => void act(async () => { await api(`${path}/privacy/exports`, { method: 'POST', body: JSON.stringify({ expires_in_hours: Number(hours) }) }); await loadFiles(); await loadLog(); setNotice('Export ready to download.'); })}>Create export</Button>
      </Stack>
      {files.map(f => <Stack key={f.id} data-testid="export-entry" direction={{ xs: 'column', sm: 'row' }} alignItems={{ sm: 'center' }} gap={2}>
        <Typography variant="body2">{time(f.created_at)} · {Math.max(1, Math.round(f.size_bytes / 1024))} KB · {f.status === 'ready' ? `expires ${time(f.expires_at)}` : f.status}</Typography>
        {f.status === 'ready' && <Button size="small" disabled={busy} onClick={() => void act(() => download(f))}>Download export</Button>}
      </Stack>)}
      <Divider />
      <Typography component="h3" variant="h6">Erase this profile</Typography>
      {canErase ? <><Typography variant="body2">Permanently deletes {patient.display_name}’s profile and everything recorded in it, including caregiver access, exports and this activity log. It cannot be undone. Your sign-in account stays.</Typography>
        <Box><Button color="error" variant="outlined" disabled={busy} onClick={() => { setName(''); setUnderstood(false); setError(''); setConfirming(true); }}>Erase all data</Button></Box></>
        : <Typography variant="body2">Only {patient.display_name} can erase their own profile.</Typography>}
    </>}
    {!!receipts.length && <><Divider /><Typography component="h3" variant="h6">Your completed erasures</Typography>
      {receipts.map(r => <Typography key={r.id} data-testid="erasure-receipt" variant="body2" sx={{ overflowWrap: 'anywhere' }}>{time(r.completed_at)} · {r.removed_total} records removed and checked · reference {r.patient_ref}</Typography>)}</>}
    <Dialog open={confirming} onClose={busy ? undefined : () => setConfirming(false)} fullWidth maxWidth="sm"><form onSubmit={e => { e.preventDefault(); void act(erase); }}>
      <DialogTitle>Erase all data for {patient?.display_name}?</DialogTitle><DialogContent><Stack spacing={2} sx={{ pt: 1 }}>
        <Alert severity="warning">This cannot be undone. Create and download an export first if you want to keep a copy.</Alert>
        <TextField label="Type the patient name to confirm" value={name} onChange={e => setName(e.target.value)} autoComplete="off" />
        <FormControlLabel control={<Checkbox checked={understood} onChange={(_, v) => setUnderstood(v)} />} label="I understand that everything will be permanently deleted." />
        {error && <Alert severity="error">{error}</Alert>}
      </Stack></DialogContent><DialogActions><Button disabled={busy} onClick={() => setConfirming(false)}>Keep the data</Button><Button type="submit" color="error" variant="contained" disabled={busy || !understood || name.trim() !== patient?.display_name}>Erase permanently</Button></DialogActions>
    </form></Dialog>
  </Stack></Paper>;
}
