import React from 'react';
import { Alert, Chip, Paper, Stack, Typography } from '@mui/material';
import { api } from '../../lib/api';
import { Patient } from '../../lib/types';
type Model = { available: boolean; message?: string; version?: string; synthetic?: boolean; disclaimer?: string; threshold?: number;
  evaluation?: { split: string; test_examples: number; auc: number; brier: number; baseline_brier: number } };
type Item = { dose_event_id: string; scheduled_at: string; medicine_name: string | null; score: string; model_version: string; high_risk: boolean };

export function RiskPanel({ patient }: { patient: Patient }) {
  const [data, setData] = React.useState<{ model: Model; items: Item[] } | null>(null); const [error, setError] = React.useState('');
  React.useEffect(() => { api<{ model: Model; items: Item[] }>(`/patients/${patient.id}/risk`).then(setData).catch(e => setError((e as Error).message)); }, [patient.id]);
  const when = (iso: string) => new Date(iso).toLocaleString(undefined, { timeZone: patient.timezone, weekday: 'short', hour: '2-digit', minute: '2-digit' });
  return <Paper variant="outlined" sx={{ p: 2 }} component="section" aria-label="Adherence risk">
    <Stack spacing={1.5}>
      <Typography variant="h6" component="h3">Adherence risk (experimental)</Typography>
      {error && <Alert severity="error">{error}</Alert>}
      {data && !data.model.available && <Alert severity="info" data-testid="risk-unavailable">{data.model.message}</Alert>}
      {data?.model.available && <>
        <Alert severity="warning" data-testid="risk-synthetic-note">{data.model.disclaimer} Model {data.model.version}, checked on later held-out synthetic doses (AUC {data.model.evaluation?.auc}). A score of {Math.round((data.model.threshold ?? 0.7) * 100)}% or more adds one early heads-up 15 minutes before the dose.</Alert>
        {data.items.length === 0 && <Typography color="text.secondary" data-testid="risk-empty">No upcoming doses have a score yet. A dose is scored about an hour before it is due, once there is enough recent history.</Typography>}
        {data.items.map(i => <Stack key={i.dose_event_id} direction="row" spacing={1} alignItems="center" data-testid="risk-item">
          <Typography>{when(i.scheduled_at)}{i.medicine_name ? ` · ${i.medicine_name}` : ''}</Typography>
          <Chip size="small" color={i.high_risk ? 'warning' : 'default'} label={`${Math.round(Number(i.score) * 100)}% chance of a missed or late dose${i.high_risk ? ' · high' : ''}`} />
        </Stack>)}
      </>}
    </Stack>
  </Paper>;
}
