import React from 'react';
import { Alert, Box, Button, Checkbox, Chip, Divider, FormControlLabel, MenuItem, Paper, Stack, TextField, Typography } from '@mui/material';
import { api } from '../../lib/api';
import { Page, Patient } from '../../lib/types';

// CC-16 (Sandip): one-press SOS, minimal health card, emergency contacts and SOS history.
type Medicine = { name: string; dose: string; times: string[] };
type Vital = { kind: string; value: string; secondary_value: string | null; unit: string; observed_at: string };
type Card = { patient_name: string; timezone: string; allergies: string[] | null; blood_group: string | null; conditions: string | null; medicines: Medicine[] | null; vitals: Vital[] | null; generated_at: string };
type Profile = { blood_group: string | null; conditions: string | null; share_card_with_contacts: boolean; escalation_minutes: number };
type Contact = { id: string; name: string; relationship: string; email: string | null };
type HealthCard = { card: Card; profile: Profile; contacts: Contact[]; can_manage: boolean; can_trigger: boolean; notice: string };
type ContactEmail = { contact_name: string; status: 'pending' | 'sent' | 'cancelled' | 'failed'; due_at: string; sent_at: string | null };
type SosEvent = { id: string; triggered_at: string; triggered_by_name: string; alert_id: string; status: 'open' | 'acknowledged' | 'resolved';
  location_shared: boolean; location: { latitude: number; longitude: number; accuracy_m: number | null } | null; health_snapshot: Card; contact_emails: ContactEmail[] };

const groups = ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-'];
const vitalNames: Record<string, string> = { bp: 'Blood pressure', sugar: 'Blood sugar', weight: 'Weight', spo2: 'Oxygen (SpO2)' };
const emailStatus: Record<ContactEmail['status'], string> = { pending: 'waiting', sent: 'emailed', cancelled: 'not needed (acknowledged)', failed: 'email failed' };
const fmt = (iso: string) => new Date(iso).toLocaleString();

function position(): Promise<GeolocationPosition> {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) { reject(new Error('This browser cannot share location')); return; }
    navigator.geolocation.getCurrentPosition(resolve, reject, { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 });
  });
}

function CardView({ card }: { card: Card }) {
  return <Stack spacing={0.5}>
    <Typography><b>{card.patient_name}</b> · {card.timezone}</Typography>
    <Typography>Blood group: {card.blood_group ?? 'not recorded'}</Typography>
    <Typography>Conditions: {card.conditions ?? 'none recorded'}</Typography>
    {card.allergies !== null && <Typography>Allergies: {card.allergies.length ? card.allergies.join(', ') : 'none recorded'}</Typography>}
    {card.medicines !== null && <Typography>Current medicines: {card.medicines.length ? card.medicines.map(m => `${m.name}, ${m.dose} at ${m.times.join(', ')}`).join('; ') : 'none recorded'}</Typography>}
    {card.vitals !== null && <Typography>Latest vitals: {card.vitals.length ? card.vitals.map(v => `${vitalNames[v.kind] ?? v.kind} ${v.value}${v.secondary_value ? `/${v.secondary_value}` : ''} ${v.unit} (${fmt(v.observed_at)})`).join('; ') : 'none recorded'}</Typography>}
    {(card.medicines === null || card.vitals === null) && <Typography variant="body2" color="text.secondary">Some sections are hidden because your access does not include them.</Typography>}
  </Stack>;
}

export function EmergencyPanel({ patient }: { patient: Patient | null }) {
  const scopes = patient?.scopes ?? [];
  const canRead = scopes.includes('alerts:read') || scopes.includes('alerts:write');
  const path = `/patients/${patient?.id}`;
  const [busy, setBusy] = React.useState(false); const [error, setError] = React.useState(''); const [notice, setNotice] = React.useState('');
  const [data, setData] = React.useState<HealthCard | null>(null);
  const [events, setEvents] = React.useState<Page<SosEvent> | null>(null);
  const [shareLocation, setShareLocation] = React.useState(false);
  const [profile, setProfile] = React.useState<Profile>({ blood_group: null, conditions: null, share_card_with_contacts: false, escalation_minutes: 5 });
  const [contact, setContact] = React.useState({ name: '', email: '', relationship: '', consent: false });

  async function act(work: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('');
    try { await work(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  async function load() {
    const card = await api<HealthCard>(`${path}/health-card`);
    setData(card); setProfile(card.profile);
    setEvents(await api<Page<SosEvent>>(`${path}/sos?limit=5`));
  }
  React.useEffect(() => { if (canRead) void act(load); }, [patient?.id]);

  async function sendSos() {
    await act(async () => {
      const body: Record<string, unknown> = { client_key: crypto.randomUUID(), share_location: false };
      let locationNote = '';
      if (shareLocation) {
        try {
          const where = await position();
          Object.assign(body, { share_location: true, latitude: where.coords.latitude, longitude: where.coords.longitude, accuracy_m: Math.round(where.coords.accuracy) });
        } catch { locationNote = ' Your location could not be read, so it was not shared.'; }
      }
      await api<SosEvent>(`${path}/sos`, { method: 'POST', body: JSON.stringify(body) });
      await load();
      setNotice(`SOS sent. Your care circle has been alerted.${data?.contacts.length ? ' Your emergency contacts will be emailed if nobody acknowledges it in time.' : ''}${locationNote}`);
    });
  }
  async function respond(event: SosEvent, action: 'acknowledge' | 'resolve') {
    await act(async () => {
      await api(`${path}/alerts/${event.alert_id}/${action}`, { method: 'POST' });
      await load();
      setNotice(action === 'acknowledge' ? 'SOS acknowledged. Emergency contacts will not be emailed.' : 'SOS closed.');
    });
  }
  async function saveProfile(e: React.FormEvent) {
    e.preventDefault();
    await act(async () => {
      setProfile(await api<Profile>(`${path}/emergency-profile`, { method: 'PUT', body: JSON.stringify({ ...profile, conditions: profile.conditions || null }) }));
      await load(); setNotice('Emergency details saved.');
    });
  }
  async function addContact(e: React.FormEvent) {
    e.preventDefault();
    await act(async () => {
      await api(`${path}/emergency-contacts`, { method: 'POST', body: JSON.stringify(contact) });
      setContact({ name: '', email: '', relationship: '', consent: false }); await load(); setNotice('Emergency contact added.');
    });
  }
  async function removeContact(id: string) {
    await act(async () => { await api(`${path}/emergency-contacts/${id}`, { method: 'DELETE' }); await load(); setNotice('Emergency contact removed.'); });
  }

  if (!patient) return null;
  if (!canRead) return <Alert severity="info">Your permissions do not include this patient’s SOS and health card.</Alert>;
  return <Paper variant="outlined" sx={{ p: { xs: 2, sm: 3 } }}><Stack spacing={2}>
    <Typography component="h2" variant="h5">SOS and health card</Typography>
    <Alert severity="warning">{data?.notice ?? 'CareCircle does not contact an ambulance or emergency services. In immediate danger, call 999.'}</Alert>
    {error && <Alert severity="error">{error}</Alert>}{notice && <Alert severity="success">{notice}</Alert>}

    {data?.can_trigger && <Stack spacing={1} alignItems="flex-start">
      <Button variant="contained" color="error" size="large" disabled={busy} onClick={() => void sendSos()} sx={{ px: 5, py: 2, fontSize: '1.25rem' }}>Send SOS</Button>
      <FormControlLabel control={<Checkbox checked={shareLocation} onChange={e => setShareLocation(e.target.checked)} />} label="Share my current location with this SOS" />
      <Typography variant="body2">One press alerts everyone in the care circle (critical alerts ignore quiet hours) and saves a copy of the health card below.{data.contacts.length ? ` If nobody acknowledges within ${data.profile.escalation_minutes} minute(s), your emergency contacts are emailed.` : ' Add an emergency contact so someone outside the app is emailed if nobody responds.'}</Typography>
    </Stack>}

    <Divider />
    <Typography component="h3" variant="h6">Health card</Typography>
    {data ? <CardView card={data.card} /> : <Typography>Loading health card…</Typography>}

    <Typography component="h3" variant="h6">Emergency contacts</Typography>
    {data && !data.contacts.length && <Typography>No emergency contacts saved.</Typography>}
    {data?.contacts.map(c => <Stack key={c.id} direction="row" alignItems="center" gap={1} data-testid="emergency-contact">
      <Typography>{c.name} ({c.relationship}){c.email ? ` · ${c.email}` : ''}</Typography>
      {data.can_manage && <Button size="small" disabled={busy} onClick={() => void removeContact(c.id)}>Remove</Button>}
    </Stack>)}

    {data?.can_manage && <>
      <Box component="form" onSubmit={addContact}><Stack spacing={2}>
        <Typography component="h4" variant="subtitle1">Add an emergency contact (up to 3)</Typography>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
          <TextField label="Contact name" required value={contact.name} onChange={e => setContact({ ...contact, name: e.target.value })} />
          <TextField label="Contact email" type="email" required value={contact.email} onChange={e => setContact({ ...contact, email: e.target.value })} />
          <TextField label="Relationship" required value={contact.relationship} onChange={e => setContact({ ...contact, relationship: e.target.value })} />
        </Stack>
        <FormControlLabel control={<Checkbox checked={contact.consent} onChange={e => setContact({ ...contact, consent: e.target.checked })} />} label="This person agreed to receive SOS emails" />
        <Box><Button type="submit" disabled={busy || !contact.consent}>Add contact</Button></Box>
      </Stack></Box>
      <Box component="form" onSubmit={saveProfile}><Stack spacing={2}>
        <Typography component="h4" variant="subtitle1">Emergency details</Typography>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
          <TextField select label="Blood group" value={profile.blood_group ?? ''} onChange={e => setProfile({ ...profile, blood_group: e.target.value || null })} sx={{ minWidth: 160 }}>
            <MenuItem value="">Not recorded</MenuItem>{groups.map(g => <MenuItem key={g} value={g}>{g}</MenuItem>)}
          </TextField>
          <TextField label="Conditions" value={profile.conditions ?? ''} onChange={e => setProfile({ ...profile, conditions: e.target.value })} sx={{ flex: 1 }} slotProps={{ htmlInput: { maxLength: 500 } }} />
          <TextField label="Email contacts after (minutes)" type="number" value={profile.escalation_minutes} onChange={e => setProfile({ ...profile, escalation_minutes: Number(e.target.value) })} slotProps={{ htmlInput: { min: 1, max: 60 } }} />
        </Stack>
        <FormControlLabel control={<Checkbox checked={profile.share_card_with_contacts} onChange={e => setProfile({ ...profile, share_card_with_contacts: e.target.checked })} />} label="Include the health card in emails to emergency contacts" />
        <Box><Button type="submit" disabled={busy}>Save emergency details</Button></Box>
      </Stack></Box>
    </>}

    <Divider />
    <Typography component="h3" variant="h6">SOS history{events ? ` (${events.total})` : ''}</Typography>
    {events && !events.items.length && <Typography>No SOS has been sent.</Typography>}
    {events?.items.map(e => <Box key={e.id} data-testid="sos-entry" sx={{ border: '1px solid #dce6df', borderRadius: 1, p: 2 }}>
      <Stack direction="row" gap={1} flexWrap="wrap"><Chip size="small" color="error" label="SOS" /><Chip size="small" label={e.status} /></Stack>
      <Typography sx={{ mt: 1 }}>Sent {fmt(e.triggered_at)} by {e.triggered_by_name}</Typography>
      {e.location ? <Typography><a href={`https://www.openstreetmap.org/?mlat=${e.location.latitude}&mlon=${e.location.longitude}#map=17/${e.location.latitude}/${e.location.longitude}`} target="_blank" rel="noreferrer">Shared location</a>{e.location.accuracy_m !== null ? ` (about ${e.location.accuracy_m} m)` : ''}</Typography>
        : <Typography variant="body2">{e.location_shared ? 'Location shared (your access does not include viewing it).' : 'Location not shared.'}</Typography>}
      {e.contact_emails.map((m, i) => <Typography key={i} variant="body2">Emergency contact {m.contact_name}: {emailStatus[m.status]}{m.status === 'pending' ? ` after ${fmt(m.due_at)}` : ''}</Typography>)}
      {data?.can_trigger && <Stack direction="row" gap={1} sx={{ mt: 1 }}>
        {e.status === 'open' && <Button disabled={busy} onClick={() => void respond(e, 'acknowledge')}>Acknowledge SOS</Button>}
        {e.status !== 'resolved' && <Button disabled={busy} onClick={() => void respond(e, 'resolve')}>Close SOS</Button>}
      </Stack>}
    </Box>)}
    <Button disabled={busy} onClick={() => void act(load)} sx={{ alignSelf: 'flex-start' }}>Refresh SOS</Button>
  </Stack></Paper>;
}
