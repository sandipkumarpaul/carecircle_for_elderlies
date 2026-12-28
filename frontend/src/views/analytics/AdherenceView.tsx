import React from 'react';
import { Alert, Box, MenuItem, Paper, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography } from '@mui/material';
import { api } from '../../lib/api';
import { Patient } from '../../lib/types';
import { RiskPanel } from '../risk/RiskPanel';
import { DigestHistory } from './DigestHistory';
import { Analytics, DayRow, RANGES, dayLabel, localDate, shown, unanswered } from './analyticsTypes';

// CC-10 view: presents the numbers the server calculated. It holds no adherence rules of its own.
function Tile({ label, value, testId, note }: { label: string; value: string; testId: string; note?: string }) {
  return <Paper variant="outlined" sx={{ p: 2 }}>
    <Typography variant="overline" color="text.secondary">{label}</Typography>
    <Typography variant="h5" component="p" data-testid={testId}>{value}</Typography>
    {note && <Typography variant="body2" color="text.secondary">{note}</Typography>}
  </Paper>;
}

// One bar per day. Height is the adherence percentage; a day with nothing due is drawn as an empty, labelled slot.
function DayBars({ days }: { days: DayRow[] }) {
  const label = (d: DayRow) => d.adherence_percent === null ? `${dayLabel(d.date)}: no doses due` : `${dayLabel(d.date)}: ${d.adherence_percent}% (${d.taken} of ${d.eligible} doses taken)`;
  return <Box role="group" aria-label="Adherence by day" data-testid="day-bars" sx={{ display: 'flex', gap: days.length > 31 ? 0.25 : 1, alignItems: 'flex-end', height: 140, overflow: 'hidden' }}>
    {days.map(d => <Box key={d.date} role="img" aria-label={label(d)} title={label(d)} data-testid="day-bar"
      sx={{ flex: 1, minWidth: 0, height: '100%', display: 'flex', alignItems: 'flex-end', bgcolor: '#f1f5f2', borderRadius: 0.5 }}>
      {d.adherence_percent !== null && <Box sx={{ width: '100%', height: `${Math.max(Number(d.adherence_percent), 3)}%`, bgcolor: Number(d.adherence_percent) >= 80 ? 'success.main' : Number(d.adherence_percent) >= 50 ? 'warning.main' : 'error.main', borderRadius: 0.5 }} />}
    </Box>)}
  </Box>;
}

export function AdherenceView({ patient }: { patient: Patient | null }) {
  const scopes = patient?.scopes ?? [];
  const canRead = scopes.includes('adherence:read') || scopes.includes('adherence:write');
  const canManage = scopes.includes('circle:manage');
  const [days, setDays] = React.useState(7); const [data, setData] = React.useState<Analytics | null>(null);
  const [error, setError] = React.useState(''); const [loading, setLoading] = React.useState(true);

  async function load(span = days) {
    if (!patient || !canRead) { setLoading(false); return; }
    setError('');
    try {
      const end = localDate(patient.timezone, 1); const start = localDate(patient.timezone, 1 - span);
      setData(await api<Analytics>(`/patients/${patient.id}/analytics/adherence?start=${start}&end=${end}`));
    } catch (e) { setError((e as Error).message); } finally { setLoading(false); }
  }
  React.useEffect(() => { void load(); }, [patient?.id]);

  if (!patient) return null;
  return <Stack spacing={3} component="section" aria-label="Adherence analytics">
    <Box><Typography variant="h5" component="h2">Adherence analytics and weekly digest</Typography>
      <Typography color="text.secondary">{patient.display_name} · days follow {patient.timezone}</Typography></Box>
    {!canRead && <Alert severity="info">Your permissions do not include this patient’s dose history.</Alert>}
    {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}
    {canRead && <>
      <Alert severity="info">Adherence is doses taken out of doses that were due and whose confirmation window has ended. Skipped, missed and unconfirmed doses count against it; cancelled doses and doses not yet due do not. These are reminders for your care circle, not medical advice.</Alert>
      <TextField select size="small" label="Period" value={days} onChange={e => { const span = Number(e.target.value); setDays(span); void load(span); }} sx={{ maxWidth: 220 }}>
        {RANGES.map(r => <MenuItem key={r.days} value={r.days}>{r.label}</MenuItem>)}
      </TextField>
      {loading && <Typography role="status">Loading adherence…</Typography>}
      {data && <>
        <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr', md: 'repeat(4, 1fr)' } }}>
          <Tile label="Adherence" value={shown(data.adherence_percent)} testId="adherence-percent" note={data.eligible ? `${data.taken} of ${data.eligible} doses taken` : 'Nothing was due in this period'} />
          <Tile label="Taken on time" value={shown(data.on_time_percent)} testId="on-time-percent" note={data.eligible ? `${data.on_time} within the confirmation window` : undefined} />
          <Tile label="Doses due" value={String(data.eligible)} testId="eligible-count" />
          <Tile label="Skipped · missed" value={`${data.skipped} · ${unanswered(data)}`} testId="not-taken-count" note="Missed includes doses nobody confirmed" />
        </Box>
        <Paper variant="outlined" sx={{ p: 3 }}><Stack spacing={1.5}>
          <Typography variant="h6" component="h3">By day</Typography>
          <DayBars days={data.by_day} />
          <Typography variant="caption" color="text.secondary">Bar height is that day’s adherence. An empty slot means no doses were due. Hover or use a screen reader to read each day.</Typography>
        </Stack></Paper>
        <Paper variant="outlined" sx={{ p: 3 }}><Stack spacing={1.5}>
          <Typography variant="h6" component="h3">By medicine</Typography>
          {data.by_medicine === null && <Typography color="text.secondary">Medicine names are hidden because your access does not include medicines.</Typography>}
          {data.by_medicine?.length === 0 && <Typography>No doses were due in this period.</Typography>}
          {!!data.by_medicine?.length && <Box sx={{ overflowX: 'auto' }}><Table size="small" aria-label="Adherence by medicine"><TableHead><TableRow>
            <TableCell>Medicine</TableCell><TableCell align="right">Due</TableCell><TableCell align="right">Taken</TableCell><TableCell align="right">Rate</TableCell></TableRow></TableHead>
            <TableBody>{data.by_medicine.map(m => <TableRow key={m.medicine_id}><TableCell>{m.name}</TableCell><TableCell align="right">{m.eligible}</TableCell>
              <TableCell align="right">{m.taken}</TableCell><TableCell align="right">{shown(m.adherence_percent)}</TableCell></TableRow>)}</TableBody></Table></Box>}
        </Stack></Paper>
      </>}
      <RiskPanel key={`risk-${patient.id}`} patient={patient} />
      <DigestHistory key={patient.id} patient={patient} canManage={canManage} />
    </>}
  </Stack>;
}
