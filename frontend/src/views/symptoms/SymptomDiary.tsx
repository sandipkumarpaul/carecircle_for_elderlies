import React from 'react';
import { Alert, Box, Button, Chip, Divider, MenuItem, Paper, Stack, TextField, Typography } from '@mui/material';
import { api } from '../../lib/api';
import { Page, Patient } from '../../lib/types';

// CC-13 (Tanjila): symptom diary with history and possible (not diagnostic) medicine associations.
type Severity = 'mild' | 'moderate' | 'severe';
type Change = { item_id: string; version_number?: number; medicine_label?: string; kind?: 'started' | 'revised'; changed_at?: string; days_after?: number };
type Symptom = { id: string; occurred_at: string; description: string; severity: Severity; notes: string | null; recorded_by_name: string; recorded_at: string;
  possible_side_effect: boolean; flagged_association: Change | null; association_flagged_by_name: string | null; possible_associations: Change[] };
type History = Page<Symptom> & { association_window_days: number; medicine_details_visible: boolean; disclaimer: string };

const severityChip: Record<Severity, { label: string; color: 'default' | 'warning' | 'error' }> = {
  mild: { label: 'Mild', color: 'default' }, moderate: { label: 'Moderate', color: 'warning' }, severe: { label: 'Severe', color: 'error' },
};
const pad = (n: number) => String(n).padStart(2, '0');
function localNow() {
  const d = new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
// occurred_at stays null, meaning "now", until the person picks a time. A time fixed when the page opened
// would fall before a medicine confirmed since then and hide its possible association.
const blank = () => ({ occurred_at: null as string | null, description: '', severity: 'mild' as Severity, notes: '' });
const describeChange = (c: Change) => `${c.medicine_label ?? 'A prescription item'} ${c.kind === 'revised' ? `dose revised (version ${c.version_number})` : 'started'}${c.days_after !== undefined ? ` · ${c.days_after} day(s) before the symptom` : ''}`;

export function SymptomDiary({ patient }: { patient: Patient | null }) {
  const scopes = patient?.scopes ?? [];
  const canRead = scopes.includes('symptoms:read') || scopes.includes('symptoms:write');
  const canWrite = scopes.includes('symptoms:write');
  const canSeeMedicines = scopes.includes('medicines:read') || scopes.includes('medicines:write');
  const path = `/patients/${patient?.id}`;
  const [busy, setBusy] = React.useState(false); const [error, setError] = React.useState(''); const [notice, setNotice] = React.useState('');
  const [page, setPage] = React.useState<History | null>(null);
  const [form, setForm] = React.useState(blank);
  const [filter, setFilter] = React.useState({ severity: '' as '' | Severity, from: '', to: '' });
  const [windowDays, setWindowDays] = React.useState('14');
  const [now, setNow] = React.useState(localNow);
  React.useEffect(() => { const timer = window.setInterval(() => setNow(localNow()), 5000); return () => clearInterval(timer); }, []);

  async function act(work: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('');
    try { await work(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  async function load(offset = 0, f = filter) {
    const params = new URLSearchParams({ offset: String(offset), limit: '10' });
    if (f.severity) params.set('severity', f.severity);
    if (f.from) params.set('from', new Date(`${f.from}T00:00`).toISOString());
    if (f.to) params.set('to', new Date(`${f.to}T23:59:59`).toISOString());
    const result = await api<History>(`${path}/symptoms?${params}`);
    setPage(result); setWindowDays(String(result.association_window_days));
  }
  React.useEffect(() => { if (canRead) void act(() => load()); }, [patient?.id]);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    await act(async () => {
      const body: Record<string, unknown> = { occurred_at: (form.occurred_at === null ? new Date() : new Date(form.occurred_at)).toISOString(), description: form.description, severity: form.severity };
      if (form.notes.trim()) body.notes = form.notes.trim();
      const saved = await api<Symptom>(`${path}/symptoms`, { method: 'POST', body: JSON.stringify(body) });
      setForm(blank());
      await load(0);
      setNotice(saved.possible_associations.length ? 'Symptom saved. It began soon after a medicine change — see the possible association below.' : 'Symptom saved.');
    });
  }
  async function saveWindow() {
    await act(async () => {
      await api(`${path}/symptom-settings`, { method: 'PUT', body: JSON.stringify({ association_window_days: Number(windowDays) }) });
      await load(page?.offset ?? 0); setNotice(`Association window set to ${windowDays} day(s).`);
    });
  }
  async function flag(symptom: Symptom, itemId: string | null) {
    await act(async () => {
      await api(`${path}/symptoms/${symptom.id}/association`, { method: 'PUT', body: JSON.stringify({ related_item_id: itemId }) });
      await load(page?.offset ?? 0);
      setNotice(itemId ? 'Flagged as a possible side effect to discuss with a clinician.' : 'Possible side-effect flag cleared.');
    });
  }
  function applyFilter(next: typeof filter) { setFilter(next); void act(() => load(0, next)); }
  const fmt = (iso: string) => new Date(iso).toLocaleString(undefined, { timeZone: patient?.timezone, dateStyle: 'medium', timeStyle: 'short' });

  return <Stack spacing={3}>
    <Typography variant="h5" component="h2">Symptom diary</Typography>
    {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
    {notice && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}
    {!patient ? <Alert severity="info">Choose a patient profile to see the symptom diary.</Alert>
      : !canRead ? <Alert severity="warning">Your access does not include viewing symptoms for this patient.</Alert>
      : <>
      {canWrite && <Paper variant="outlined" sx={{ p: 3 }}><form onSubmit={save}><Stack spacing={2}>
        <Typography variant="h6" component="h3">Record a symptom</Typography>
        <TextField required label="What did you notice?" value={form.description} onChange={e => setForm({ ...form, description: e.target.value })} slotProps={{ htmlInput: { maxLength: 500 } }} helperText="For example: dizziness after breakfast" />
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
          <TextField required type="datetime-local" label="When did it start?" value={form.occurred_at ?? now} onChange={e => setForm({ ...form, occurred_at: e.target.value })} slotProps={{ inputLabel: { shrink: true } }} sx={{ minWidth: 260 }} helperText="Your device's local time. Follows the clock until you change it." />
          <TextField select required label="Severity" value={form.severity} onChange={e => setForm({ ...form, severity: e.target.value as Severity })} sx={{ minWidth: 180 }}>
            <MenuItem value="mild">Mild</MenuItem><MenuItem value="moderate">Moderate</MenuItem><MenuItem value="severe">Severe</MenuItem>
          </TextField>
        </Stack>
        <TextField label="Notes (optional)" value={form.notes} onChange={e => setForm({ ...form, notes: e.target.value })} multiline minRows={2} slotProps={{ htmlInput: { maxLength: 1000 } }} />
        {form.severity === 'severe' && <Alert severity="warning">For severe or worsening symptoms, contact a clinician or emergency services. CareCircle does not assess symptoms.</Alert>}
        <Box><Button type="submit" variant="contained" disabled={busy || !form.description.trim() || form.occurred_at === ''}>Save symptom</Button></Box>
      </Stack></form></Paper>}

      <Paper variant="outlined" sx={{ p: 3 }}><Stack spacing={2}>
        <Typography variant="h6" component="h3">Possible medicine associations</Typography>
        <Typography variant="body2" color="text.secondary">{page?.disclaimer ?? 'A possible association is not a diagnosis.'}</Typography>
        {!canSeeMedicines && <Alert severity="info">Your access does not include medicines, so possible medicine associations are hidden.</Alert>}
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems={{ sm: 'center' }}>
          <TextField type="number" label="Association window (days)" value={windowDays} onChange={e => setWindowDays(e.target.value)} disabled={!canWrite} slotProps={{ htmlInput: { min: 1, max: 90 } }} helperText="Symptoms starting within this many days after a medicine is started or its dose is revised" sx={{ maxWidth: 420 }} />
          {canWrite && <Button variant="outlined" disabled={busy || !(Number(windowDays) >= 1 && Number(windowDays) <= 90)} onClick={() => void saveWindow()}>Save window</Button>}
        </Stack>
      </Stack></Paper>

      <Paper variant="outlined" sx={{ p: 3 }}><Stack spacing={2}>
        <Typography variant="h6" component="h3">Symptom history ({page?.total ?? 0})</Typography>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
          <TextField select size="small" label="Severity" value={filter.severity} onChange={e => applyFilter({ ...filter, severity: e.target.value as '' | Severity })} sx={{ minWidth: 160 }}>
            <MenuItem value="">All</MenuItem><MenuItem value="mild">Mild</MenuItem><MenuItem value="moderate">Moderate</MenuItem><MenuItem value="severe">Severe</MenuItem>
          </TextField>
          <TextField size="small" type="date" label="From" value={filter.from} onChange={e => applyFilter({ ...filter, from: e.target.value })} slotProps={{ inputLabel: { shrink: true } }} />
          <TextField size="small" type="date" label="To" value={filter.to} onChange={e => applyFilter({ ...filter, to: e.target.value })} slotProps={{ inputLabel: { shrink: true } }} />
        </Stack>
        <Typography variant="body2" color="text.secondary">Times shown in {patient.timezone}.</Typography>
        {page && page.items.length === 0 && <Typography color="text.secondary">No symptoms recorded for this selection.</Typography>}
        {page?.items.map(s => <Box key={s.id} data-testid="symptom-entry">
          <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
            <Typography fontWeight={600}>{s.description}</Typography>
            <Chip size="small" label={severityChip[s.severity].label} color={severityChip[s.severity].color} />
            {s.possible_side_effect && <Chip size="small" variant="outlined" color="warning" label="Flagged: possible side effect" />}
          </Stack>
          <Typography variant="body2" color="text.secondary">Started {fmt(s.occurred_at)} · recorded by {s.recorded_by_name} on {fmt(s.recorded_at)}</Typography>
          {s.notes && <Typography variant="body2" sx={{ mt: 0.5 }}>{s.notes}</Typography>}
          {s.flagged_association && <Alert severity="warning" sx={{ mt: 1 }} action={canWrite && canSeeMedicines ? <Button size="small" disabled={busy} onClick={() => void flag(s, null)}>Clear flag</Button> : undefined}>
            Possible association (not a diagnosis): {describeChange(s.flagged_association)}{s.association_flagged_by_name ? ` — flagged by ${s.association_flagged_by_name}` : ''}.
          </Alert>}
          {s.possible_associations.filter(c => c.item_id !== s.flagged_association?.item_id).map(c => <Alert key={c.item_id} severity="info" sx={{ mt: 1 }}
            action={canWrite && canSeeMedicines ? <Button size="small" disabled={busy} onClick={() => void flag(s, c.item_id)}>Flag as possible side effect</Button> : undefined}>
            Possible association: {describeChange(c)}.
          </Alert>)}
          <Divider sx={{ mt: 2 }} />
        </Box>)}
        {page && page.total > page.limit && <Stack direction="row" spacing={2} alignItems="center">
          <Button disabled={busy || !page.offset} onClick={() => void act(() => load(page.offset - page.limit))}>Previous</Button>
          <Typography>{page.offset + 1}–{Math.min(page.offset + page.limit, page.total)} of {page.total}</Typography>
          <Button disabled={busy || page.offset + page.limit >= page.total} onClick={() => void act(() => load(page.offset + page.limit))}>Next</Button>
        </Stack>}
      </Stack></Paper>
    </>}
  </Stack>;
}
