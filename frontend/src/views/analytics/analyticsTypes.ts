// CC-10 (Saif): shapes returned by the analytics API and small presentation helpers.
// No adherence rules live here: the server decides which doses are eligible and calculates every percentage.

export type Counts = { eligible: number; taken: number; on_time: number; skipped: number; missed: number; unconfirmed: number };
export type Rates = { adherence_percent: string | null; on_time_percent: string | null };
export type DayRow = Counts & Rates & { date: string };
export type MedicineRow = Counts & Rates & { medicine_id: string; name: string; generic_name: string };
export type Analytics = Counts & Rates & {
  period_start: string; period_end: string; timezone: string; as_of: string; by_day: DayRow[]; by_medicine: MedicineRow[] | null;
};
export type DeliveryState = 'pending' | 'sent' | 'failed' | 'cancelled';
export type Digest = Counts & Rates & {
  id: string; week_start: string; week_end: string; timezone: string; status: 'generated' | 'no_doses'; generated_at: string;
  previous_adherence_percent: string | null; delivery_counts: Record<DeliveryState, number>;
  my_delivery: { status: DeliveryState; attempts: number; sent_at: string | null } | null;
  deliveries?: { name: string; status: DeliveryState; attempts: number; sent_at: string | null; next_attempt_at: string | null; last_error: string | null }[];
};

export const RANGES = [{ days: 7, label: 'Last 7 days' }, { days: 30, label: 'Last 30 days' }, { days: 90, label: 'Last 90 days' }];

export const shown = (percent: string | null) => (percent === null ? 'No doses due' : `${percent}%`);
export const unanswered = (c: Counts) => c.missed + c.unconfirmed;

// Patient-local calendar dates as YYYY-MM-DD (the server turns them into exact instants in the patient's time zone).
export function localDate(timeZone: string, plusDays = 0) {
  const today = new Date().toLocaleDateString('en-CA', { timeZone });
  const [y, m, d] = today.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + plusDays)).toISOString().slice(0, 10);
}

export const dayLabel = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString([], { timeZone: 'UTC', weekday: 'short', day: 'numeric', month: 'short' });
export const dateTime = (iso: string, timeZone: string) => new Date(iso).toLocaleString([], { timeZone, dateStyle: 'medium', timeStyle: 'short' });

export const deliveryText: Record<DeliveryState, string> = {
  pending: 'Waiting to be emailed', sent: 'Emailed', failed: 'Email failed after retries', cancelled: 'Not sent (access changed)',
};
