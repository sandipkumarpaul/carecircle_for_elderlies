import React from 'react';
import { Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Paper, Stack, TextField, Typography } from '@mui/material';
import { api } from '../../lib/api';
import { Page, Patient } from '../../lib/types';

// CC-19 (Sandip): shared family tasks. The server decides who may do what and sends it as can_* flags.
type Task = {
  id: string; title: string; notes: string | null; status: 'open' | 'claimed' | 'done' | 'cancelled';
  due_at: string | null; due_local: string | null; overdue: boolean; created_by_name: string | null; assignee_name: string | null;
  assigned_to_me: boolean; completed_at: string | null; cancelled_at: string | null;
  can_claim: boolean; can_release: boolean; can_complete: boolean; can_edit: boolean; can_cancel: boolean;
};
type Form = { title: string; notes: string; due_local: string };
const blank: Form = { title: '', notes: '', due_local: '' };
const empty: Page<Task> = { items: [], total: 0, offset: 0, limit: 10 };
const chip = { open: 'info', claimed: 'warning', done: 'success', cancelled: 'default' } as const;
const payload = (f: Form) => JSON.stringify({ title: f.title, notes: f.notes.trim() || null, due_local: f.due_local || null });

function TaskFields({ value, onChange, timezone }: { value: Form; onChange: (f: Form) => void; timezone: string }) {
  return <>
    <TextField required label="Task" value={value.title} onChange={e => onChange({ ...value, title: e.target.value })} slotProps={{ htmlInput: { maxLength: 200 } }} />
    <TextField label="Task notes (optional)" value={value.notes} multiline onChange={e => onChange({ ...value, notes: e.target.value })} slotProps={{ htmlInput: { maxLength: 1000 } }} />
    <TextField label="Due (optional)" type="datetime-local" value={value.due_local} helperText={`Time in ${timezone}`} onChange={e => onChange({ ...value, due_local: e.target.value })} slotProps={{ inputLabel: { shrink: true } }} sx={{ maxWidth: 320 }} />
  </>;
}

export function TaskBoard({ patient }: { patient: Patient | null }) {
  const canRead = !!patient?.scopes.some(s => s === 'tasks:read' || s === 'tasks:write');
  const canWrite = !!patient?.scopes.includes('tasks:write');
  const path = `/patients/${patient?.id}/tasks`;
  const [page, setPage] = React.useState<Page<Task>>(empty); const [filter, setFilter] = React.useState('active');
  const [form, setForm] = React.useState(blank); const [editing, setEditing] = React.useState<(Form & { id: string }) | null>(null);
  const [busy, setBusy] = React.useState(false); const [error, setError] = React.useState(''); const [notice, setNotice] = React.useState('');

  async function load(offset = 0, status = filter) {
    const params = new URLSearchParams({ offset: String(offset), limit: '10' });
    if (status) params.set('status', status);
    setPage(await api<Page<Task>>(`${path}?${params}`));
  }
  async function act(work: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('');
    try { await work(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  React.useEffect(() => { if (canRead) void act(() => load()); }, []);

  async function change(task: Task, action: 'claim' | 'release' | 'complete' | 'cancel', done: string) {
    setBusy(true); setError(''); setNotice('');
    try { await api(`${path}/${task.id}/${action}`, { method: 'POST' }); setNotice(done); }
    catch (e) { setError((e as Error).message); }
    // Reload after a failure too: losing a claim to someone else should show who has the task now.
    await load(page.offset).catch(() => setPage(empty)); setBusy(false);
  }
  const time = (iso: string) => new Date(iso).toLocaleString(undefined, { timeZone: patient?.timezone, dateStyle: 'medium', timeStyle: 'short' });

  if (!patient) return null;
  if (!canRead) return <Alert severity="info">Your permissions do not include this patient’s family tasks.</Alert>;
  return <Paper variant="outlined" sx={{ p: { xs: 2, sm: 3 } }}><Stack spacing={2}>
    <Typography component="h2" variant="h5">Family tasks</Typography>
    <Typography>Share the everyday jobs for {patient.display_name}. Claim a task so everyone knows who is doing it.</Typography>
    {error && <Alert severity="error" onClose={() => setError('')}>{error}</Alert>}{notice && <Alert severity="success" onClose={() => setNotice('')}>{notice}</Alert>}
    {canWrite && <form onSubmit={e => { e.preventDefault(); void act(async () => { await api(path, { method: 'POST', body: payload(form) }); setForm(blank); setFilter('active'); await load(0, 'active'); setNotice('Task added.'); }); }}><Stack spacing={2}>
      <TaskFields value={form} onChange={setForm} timezone={patient.timezone} />
      <Box><Button type="submit" variant="contained" disabled={busy || !form.title.trim()}>Add task</Button></Box>
    </Stack></form>}
    <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems={{ sm: 'center' }}>
      <TextField select label="Show tasks" value={filter} onChange={e => { setFilter(e.target.value); void act(() => load(0, e.target.value)); }} sx={{ minWidth: 180 }}>
        <MenuItem value="active">To do</MenuItem><MenuItem value="open">Unclaimed</MenuItem><MenuItem value="claimed">Claimed</MenuItem><MenuItem value="done">Done</MenuItem><MenuItem value="cancelled">Cancelled</MenuItem><MenuItem value="">All tasks</MenuItem>
      </TextField>
      <Button disabled={busy} onClick={() => void act(() => load(page.offset))}>Refresh tasks</Button>
      <Typography role="status">{page.total} {page.total === 1 ? 'task' : 'tasks'}</Typography>
    </Stack>
    {!page.items.length && !busy && !error && <Typography color="text.secondary">No tasks here.</Typography>}
    {page.items.map(task => <Box key={task.id} data-testid="task-entry" sx={{ border: '1px solid #dce6df', borderRadius: 1, p: 2 }}>
      <Stack direction="row" gap={1} flexWrap="wrap"><Chip size="small" color={chip[task.status]} label={task.status} />{task.overdue && <Chip size="small" color="error" label="Overdue" />}</Stack>
      <Typography component="h3" variant="h6" sx={{ mt: 1, overflowWrap: 'anywhere' }}>{task.title}</Typography>
      {task.notes && <Typography sx={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{task.notes}</Typography>}
      <Typography variant="body2">{task.due_at ? `Due ${time(task.due_at)} (${patient.timezone})` : 'No due time'}</Typography>
      <Typography variant="body2" color="text.secondary">Added by {task.created_by_name}{task.assignee_name && ` · ${task.status === 'done' ? 'Done' : 'Claimed'} by ${task.assigned_to_me ? 'you' : task.assignee_name}`}{task.completed_at && ` on ${time(task.completed_at)}`}{task.cancelled_at && ` · Cancelled ${time(task.cancelled_at)}`}</Typography>
      <Stack direction="row" flexWrap="wrap" gap={1} sx={{ mt: 1 }}>
        {task.can_claim && <Button variant="outlined" disabled={busy} onClick={() => void change(task, 'claim', 'Task claimed. It is yours to do.')}>Claim</Button>}
        {task.can_complete && <Button variant="contained" disabled={busy} onClick={() => void change(task, 'complete', 'Task marked done.')}>Mark done</Button>}
        {task.can_release && <Button disabled={busy} onClick={() => void change(task, 'release', 'Task released for someone else.')}>Release</Button>}
        {task.can_edit && <Button disabled={busy} onClick={() => { setError(''); setEditing({ id: task.id, title: task.title, notes: task.notes ?? '', due_local: task.due_local ?? '' }); }}>Edit task</Button>}
        {task.can_cancel && <Button color="error" disabled={busy} onClick={() => void change(task, 'cancel', 'Task cancelled.')}>Cancel task</Button>}
      </Stack>
    </Box>)}
    {page.total > 10 && <Stack direction="row"><Button disabled={busy || !page.offset} onClick={() => void act(() => load(page.offset - 10))}>Previous tasks</Button><Button disabled={busy || page.offset + 10 >= page.total} onClick={() => void act(() => load(page.offset + 10))}>Next tasks</Button></Stack>}
    <Dialog open={!!editing} onClose={busy ? undefined : () => setEditing(null)} fullWidth maxWidth="sm">{editing && <form onSubmit={e => { e.preventDefault(); void act(async () => { await api(`${path}/${editing.id}`, { method: 'PATCH', body: payload(editing) }); setEditing(null); await load(page.offset); setNotice('Task updated.'); }); }}>
      <DialogTitle>Edit task</DialogTitle><DialogContent><Stack spacing={2} sx={{ pt: 1 }}><TaskFields value={editing} onChange={f => setEditing({ ...editing, ...f })} timezone={patient.timezone} />{error && <Alert severity="error">{error}</Alert>}</Stack></DialogContent>
      <DialogActions><Button disabled={busy} onClick={() => setEditing(null)}>Close</Button><Button type="submit" variant="contained" disabled={busy || !editing.title.trim()}>Save task</Button></DialogActions>
    </form>}</Dialog>
  </Stack></Paper>;
}
