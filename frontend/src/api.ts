// Thin typed client for the KhanijDrishti API (see DATA_CONTRACT.md section 6).
import type { TerrainAnalysis } from './components/terrainTypes';
import type { Feature, FeatureCollection, Point, Polygon, MultiPolygon } from 'geojson';

export const BASE = import.meta.env.VITE_API_BASE ?? '/api';

async function send<T>(method: string, path: string, body: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try { const j = await res.json(); if (j?.detail) detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch { /* not JSON */ }
    throw Object.assign(new Error(detail), { status: res.status });
  }
  return res.json() as Promise<T>;
}

async function get<T>(path: string, params: Record<string, string | number | boolean | undefined> = {}): Promise<T> {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== '') qs.set(k, String(v));
  const url = `${BASE}${path}${qs.toString() ? `?${qs}` : ''}`;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText} for ${path}`);
  return res.json() as Promise<T>;
}

export const fileUrl = (url: string) => `${BASE}${url}`;

export interface AoiProps {
  aoi_id: string; state: string; district: string; commodity: string;
  alert_count: number; penalty_inr: number;
}
export interface AlertProps {
  alert_id: string; permit_id: string | null; aoi_id: string; district: string; state: string; mineral: string;
  measured_volume_m3: number; measured_unc_m3_1sigma: number; declared_etp_volume_m3: number;
  excess_volume_m3: number; excess_brass: number | null; penalty_estimate_inr: number | null;
  night_detections: number; monsoon_detections: number; outside_permit_detections: number;
  activity_detected: string; notice_issued: string | null; status: string; source: string; simulated: boolean;
}
export interface PermitProps {
  permit_id: string; aoi_id: string; district: string; mineral: string; permit_type: string; lessee: string;
  permitted_qty_brass: number | null; valid_from: string; valid_to: string; simulated: boolean;
}
export interface Layer {
  layer_id: string; aoi_id: string; kind: string; acq_date: string | null; cloud_pct: number | null; title: string; url: string;
  overlay: boolean; bounds: [number, number, number, number] | null; bounds_approx: boolean; simulated: boolean;
}
export interface Kpis {
  alerts_total: number; alerts_verified: number; notices_issued: number; penalty_inr: number;
  excess_volume_m3: number; median_days_activity_to_notice: number | null; verified_share: number | null;
  mss_triggers: number; mss_inspected_share: number; simulated: boolean;
}

export interface AlertFilters { district?: string; status?: string; outside_permit?: boolean; aoi?: string }

export const api = {
  aois: () => get<FeatureCollection<Polygon, AoiProps>>('/aois'),
  alerts: (f: AlertFilters = {}) => get<FeatureCollection<Point, AlertProps>>('/alerts', { ...f }),
  permits: () => get<FeatureCollection<MultiPolygon, PermitProps>>('/permits'),
  layers: (aoi: string) => get<Layer[]>('/layers', { aoi, overlay: true }),
  kpis: (district?: string) => get<Kpis>('/kpis', { district }),
};

// ---- Major-mineral leases, lease audit and change review (DATA_CONTRACT sections 8-10)
export interface LeaseProps {
  lease_id: string; aoi_id: string; district: string; mineral: string; lessee: string;
  /** null for a real lease whose documents give no validity */
  valid_from: string | null; valid_to: string | null;
  area_ha: number; planted_scenario: string | null; audit_buffer_m: number; simulated: boolean;
  approved_annual_quota_t?: number | null;
  /** real leases only (simulated=false) */
  boundary_quality?: 'surveyed' | 'digitised' | 'published_extent' | null; area_ha_stated?: number | null;
  source?: string | null; source_url?: string | null;
}
/** REAL lease outline from a published document or a DGM export (reference only, not in the workflow). */
export interface OsmMineProps {
  osm_id: string; kind: string; name: string | null; operator: string | null; resource: string | null;
  as_of: string; aoi_id: string; reshaped_since: string | null;
}

export interface ReferenceLeaseProps {
  lease_id: string; aoi_id: string | null; district: string | null; mineral: string; lessee: string | null;
  valid_from: string | null; valid_to: string | null; area_ha_stated: number | null; area_ha_drawn: number | null;
  boundary_quality: 'surveyed' | 'digitised' | 'published_extent'; source: string; source_url: string | null; note: string | null;
}
export interface AuditCandidate {
  candidate_id: string; inside_m2: number; outside_m2: number; change_score: number | null; review_status: string;
  centroid: Point;
}
export interface AuditRow {
  lease_id: string; aoi_id: string; district: string; mineral: string; lessee: string; valid_from: string | null; valid_to: string | null;
  planted_scenario: string | null; simulated: boolean; boundary_quality?: string | null; buffer_m: number; lease_area_ha: number; job_id: string | null;
  before_date: string | null; after_date: string | null; inside_change_m2: number; outside_change_m2: number;
  candidates: AuditCandidate[]; rank: number; flags: string[];
}
export interface AuditResult {
  runs: { job_id: string; aoi_id: string; before_date: string; after_date: string; method: string }[];
  lease_count: number; flagged_count: number; leases: AuditRow[]; disclaimer: string;
}
export interface CandidateProps {
  job_id: string; candidate_id: string; area_m2: number; change_score: number | null; mean_dbsi: number | null;
  mean_dndvi: number | null; review_status: string; reviewed_by: string | null; reviewed_at: string | null;
  review_note: string | null; inside_m2: number; outside_m2: number; location: 'inside' | 'outside';
}
export interface ChangeRun {
  job_id: string; aoi_id: string; before_date: string; after_date: string; method: string; candidate_count: number;
  overlay: { url: string; bounds_wgs84: [number, number, number, number] | null } | null;
  review_counts: Record<string, number>;
}
export interface RiskFactor { factor: string; value: number; weight: number; points: number; detail: string; sources: string[] }
export interface LeaseRisk {
  lease_id: string; district: string; score: number; level: 'high' | 'medium' | 'low'; quota_state: string;
  factors: RiskFactor[]; halt_recommended: boolean; halt_basis: string[]; rank?: number;
}
export interface LeaseDetail {
  lease: Feature<Polygon | MultiPolygon, LeaseProps>;
  audit_buffer: Feature<Polygon | MultiPolygon, { lease_id: string }>;
}
export interface StoredDem { name: string; source: 'stored' | 'survey'; product: string; label: string; period: string; end_year: number; sort_key: string;
  sigma_m: number; asset_id?: string; filename?: string; sha256?: string; uploaded_by?: string }
export interface CutPatch { id: string; zone: 'lease' | 'ring'; volume_m3: number; area_m2: number; max_depth_m: number; center: { longitude: number; latitude: number } }
export interface VolumeZone { cells: number; cut_m3: number; cut_unc_m3: number; fill_m3: number; fill_unc_m3: number;
  cut_area_m2: number; fill_area_m2: number; max_cut_m: number }
export interface LeaseVolume {
  volume_version: string; lease_id: string; aoi_id: string; ring_m: number; before: StoredDem; after: StoredDem; years_between: number;
  days_between?: number;
  pixel_area_m2: number; crs: string; bias_m: number; sigma_m: number; sigma_source: string; stable_cells: number; min_change_m: number;
  zones: { lease: VolumeZone; ring: VolumeZone }; formulas: Record<string, string>; vintage_note: string; sources: string[];
  simulated_lease: boolean; terrain: TerrainAnalysis; patches: CutPatch[];
  saved?: SavedVolumeRun;
}
/** A stored volume result; the same lease and DEM pair is not measured again unless forced. */
export interface SavedVolumeRun { run_id: string; before: string; after: string; min_change_m: number | null; volume_version: string;
  sha256: string; measured_by: string | null; measured_at: string;
  summary: { lease_cut_m3: number; lease_cut_unc_m3: number; ring_cut_m3: number; ring_cut_unc_m3: number; before_label: string; after_label: string } }
type VolumeBody = { before: string; after: string; min_change_m?: number | null; force?: boolean; officer?: string }
export interface CaseSummary { case_id: string; lease_id: string; status: string }

export interface ReconMonth {
  month: string; measured_t: number | null; measured_unc_t_1sigma: number | null; dispatched_t: number | null;
  weighed_t: number | null; declared_t: number | null; allowed_t: number; after_expiry: boolean;
  sources: Partial<Record<'measured' | 'dispatched' | 'weighed' | 'declared', string>>;
}
export interface ReconGap { gap: string; formula: string; value_t: number; pct_of_reference: number; threshold_t: number; flagged: boolean; sources: string[] }
export interface ReconCheck { check: string; status: 'pass' | 'fail' | 'warn' | 'no_data'; detail: string; sources: string[] }
export interface Reconciliation {
  lease: { lease_id: string; district: string; mineral: string; lessee: string; valid_from: string; valid_to: string; simulated: boolean };
  period: { start: string; end: string; months: number };
  conversion: { mineral: string; bulk_density_t_m3: number; royalty_inr_per_t: number; placeholder: boolean; note: string };
  quantities: {
    measured_t: { value: number; uncertainty_t_1sigma: number; volume_m3: number; bulk_density_t_m3: number; note: string; sources: string[] };
    dispatched_t: { value: number; passes: number; night_passes: number; sources: string[] };
    weighed_t: { value: number; sources: string[] }; declared_t: { value: number; sources: string[] }; allowed_t: { value: number; sources: string[] };
  };
  monthly: ReconMonth[]; records: Record<string, Record<string, unknown>>;
  gaps: ReconGap[]; quota_state: 'within' | 'approaching' | 'over'; checks: ReconCheck[];
  royalty: { rate_inr_per_t: number; placeholder_rate: boolean; unaccounted_t: number; overweight_t: number; undeclared_t: number;
    royalty_at_risk_inr: number; royalty_at_risk_unc_inr_1sigma: number; royalty_due_on_dispatched_inr: number; royalty_paid_inr: number;
    formula: string; sources: string[] };
  flags: string[]; simulated: boolean; disclaimer: string;
}

export const leaseApi = {
  leases: (f: { district?: string; aoi?: string } = {}) => get<FeatureCollection<Polygon | MultiPolygon, LeaseProps>>('/leases', f),
  osmMines: (district?: string) => get<FeatureCollection<Polygon | MultiPolygon, OsmMineProps> & { dates: string[] }>('/osm-mines', { district }),
  referenceLeases: (district?: string) => get<FeatureCollection<Polygon | MultiPolygon, ReferenceLeaseProps>>('/reference-leases', { district }),
  lease: (id: string) => get<LeaseDetail>(`/leases/${encodeURIComponent(id)}`),
  audit: (district?: string) => get<AuditResult>('/lease-audit', { district }),
  candidates: (id: string) => get<FeatureCollection<Polygon | MultiPolygon, CandidateProps>>(`/lease-audit/${encodeURIComponent(id)}/candidates`),
  latestRun: (aoi: string) => get<ChangeRun>('/change-runs/latest', { aoi }),
  risk: (district?: string) => get<{ leases: LeaseRisk[] }>('/risk', { district }),
  allLayers: (aoi: string) => get<Layer[]>('/layers', { aoi }),
  review: (jobId: string, candidateId: string, body: { officer: string; decision: 'accept' | 'reject' | 'reset'; note?: string }) =>
    send<{ review_status: string }>('POST', `/change-runs/${jobId}/candidates/${encodeURIComponent(candidateId)}/review`, body),
  reconciliation: (id: string, start?: string, end?: string) => get<Reconciliation>(`/leases/${encodeURIComponent(id)}/reconciliation`, { start, end }),
  openCase: (body: { lease_id: string; officer: string; note?: string }) => send<CaseSummary>('POST', '/cases', body),
  dems: (id: string) => get<{ lease_id: string; aoi_id: string; dems: StoredDem[]; vintage_note: string }>(`/leases/${encodeURIComponent(id)}/dems`),
  volume: (id: string, body: VolumeBody) =>
    send<LeaseVolume>('POST', `/leases/${encodeURIComponent(id)}/volume`, body),
  volumeJob: (id: string, body: VolumeBody) =>
    send<{ job_id: string; job_access_token: string } | { cached: true; result: LeaseVolume }>('POST', `/leases/${encodeURIComponent(id)}/volume-jobs`, body),
  volumeRuns: (id: string) => get<{ lease_id: string; runs: SavedVolumeRun[] }>(`/leases/${encodeURIComponent(id)}/volume-runs`),
  volumeRun: (id: string, runId: string) => get<LeaseVolume>(`/leases/${encodeURIComponent(id)}/volume-runs/${runId}`),
  uploadSurveyDem: async (id: string, file: File, surveyDate: string, officer: string) => {
    const form = new FormData();
    form.append('dem', file); form.append('survey_date', surveyDate); form.append('officer', officer);
    const res = await fetch(`${BASE}/leases/${encodeURIComponent(id)}/survey-dems`, { method: 'POST', body: form });
    if (!res.ok) {
      let detail = `${res.status} ${res.statusText}`;
      try { const j = await res.json(); if (j?.detail) detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch { /* not JSON */ }
      throw new Error(detail);
    }
    return res.json() as Promise<{ name: string; asset_id: string; sha256: string }>;
  },
  deleteSurveyDem: (id: string, assetId: string) =>
    send<{ deleted: string }>('DELETE', `/leases/${encodeURIComponent(id)}/survey-dems/${assetId}`, undefined),
};

export interface HaltRec {
  rec_id: string; lease_id: string; status: 'pending' | 'approved' | 'rejected'; basis: string[]; score: number; level: string;
  period: { start: string; end: string; months: number }; created_at: string; decided_at: string | null;
  decided_by: string | null; reason: string | null; case_id: string | null;
}
export interface CaseFact {
  fact_id: string; kind: string; statement_en: string; statement_mr: string; data: Record<string, unknown>;
  sources: string[]; status: 'proposed' | 'approved' | 'rejected'; reviewed_by: string | null; reviewed_at: string | null;
}
export interface CaseDoc {
  doc_id: string; kind: 'show_cause_notice' | 'halt_order'; lang: 'en' | 'mr'; status: string; sha256: string; fact_ids: string[];
  created_at: string; created_by: string; approved_at: string | null; approved_by: string | null; url: string;
}
export interface AuditEvent { at: string; actor: string; entity: string; action: string; detail: Record<string, unknown> | null }
export interface CaseListItem {
  case_id: string; lease_id: string; status: string; period_start: string; period_end: string; district: string;
  origin: { type: string; basis?: string[]; rec_id?: string; note?: string }; created_at: string; created_by: string;
}
export interface CaseDetail extends CaseListItem {
  lease: { lease_id: string; lessee: string; mineral: string; district: string; valid_from: string; valid_to: string; simulated: boolean };
  manifest_key: string; manifest_sha256: string; facts: CaseFact[]; documents: CaseDoc[]; audit_trail: AuditEvent[]; simulated: boolean;
}

async function getText(path: string): Promise<string> {
  const res = await fetch(`${BASE}${path}`);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText} for ${path}`);
  return res.text();
}

export const caseApi = {
  halts: (status?: string) => get<HaltRec[]>('/halt-recommendations', { status }),
  scan: (district?: string) => send<{ created: unknown[]; already_pending: unknown[] }>('POST', `/halt-recommendations/scan${district ? `?district=${encodeURIComponent(district)}` : ''}`, {}),
  decide: (recId: string, body: { decision: 'approve' | 'reject'; officer: string; reason: string }) =>
    send<{ status: string; case_id?: string | null }>('POST', `/halt-recommendations/${recId}/decision`, body),
  leaseRisk: (id: string) => get<LeaseRisk & { disclaimer: string }>(`/leases/${encodeURIComponent(id)}/risk`),
  cases: () => get<CaseListItem[]>('/cases'),
  case: (id: string) => get<CaseDetail>(`/cases/${encodeURIComponent(id)}`),
  manifest: (id: string) => get<Record<string, unknown>>(`/cases/${encodeURIComponent(id)}/manifest`),
  reviewFacts: (id: string, body: { officer: string; approve: string[]; reject: string[]; note?: string }) =>
    send<unknown>('POST', `/cases/${encodeURIComponent(id)}/facts/review`, body),
  draft: (id: string, body: { officer: string; kind: 'show_cause_notice' | 'halt_order' }) =>
    send<CaseDoc[]>('POST', `/cases/${encodeURIComponent(id)}/documents`, body),
  docText: (url: string) => getText(url),
  editDoc: (id: string, docId: string, officer: string, text: string) =>
    send<CaseDetail>('POST', `/cases/${encodeURIComponent(id)}/documents/${docId}/edit`, { officer, text }),
  approveDoc: (id: string, docId: string, officer: string) =>
    send<unknown>('POST', `/cases/${encodeURIComponent(id)}/documents/${docId}/approve`, { officer }),
  evidenceUrl: (id: string, factId: string) => `${BASE}/cases/${encodeURIComponent(id)}/facts/${factId}/evidence`,
  attachTerrain: (id: string, body: { officer: string; before: string; after: string; min_change_m?: number | null }) =>
    send<CaseDetail>('POST', `/cases/${encodeURIComponent(id)}/facts/terrain`, body),
};

export const reportUrl = (district?: string) =>
  `${BASE}/reports/executive${district ? `?district=${encodeURIComponent(district)}` : ''}`;

// ---- L5 environmental screening (DATA_CONTRACT section 13)
export type EcStatus = 'complied' | 'not_complied' | 'partly_complied' | 'not_verified';
export interface EcCondition {
  condition_id: string; text: string; auto_status: 'pass' | 'fail' | 'not_automated'; auto_detail: string | null; sources: string[];
  officer_status: EcStatus | null; officer_note: string | null; officer: string | null; updated_at: string | null;
}
export interface LeaseEnvironment {
  lease_id: string; flags: string[]; value: number; detail: string; sources: string[];
  change: { record_id: string; source: string; simulated: boolean; before_date: string | null; after_date: string | null; scenes: string[];
    veg_loss_outside_ha: number; forest_loss_outside_ha: number; new_bare_outside_ha: number; water_change_ha: number };
  ec: { record_id: string; source: string; ec_number: string; valid_to: string };
  cto: { record_id: string; source: string; valid_to: string; renewal_applied: boolean };
  checklist: EcCondition[]; thresholds: { veg_loss_flag_ha: number; water_change_flag_ha: number };
  simulated: boolean; disclaimer: string;
}
export const envApi = {
  environment: (id: string) => get<LeaseEnvironment>(`/leases/${encodeURIComponent(id)}/environment`),
  setCondition: (id: string, conditionId: string, body: { officer: string; status: EcStatus; note?: string }) =>
    send<EcCondition>('PUT', `/leases/${encodeURIComponent(id)}/ec-checklist/${conditionId}`, body),
};

// ---- Step-by-step flow per lease alert (DATA_CONTRACT section 16)
export type AlertStage = 'officer_review' | 'field_check' | 'awaiting_collector' | 'order_issued' | 'closed';
export type OfficerStep = 'alert' | 'boundary' | 'ground' | 'volume' | 'records' | 'environment' | 'decide';
export interface AlertReason {
  flags: string[]; outside_change_m2: number; inside_change_m2: number; change_job_id: string | null; simulated: boolean;
  risk_score?: number; risk_level?: string; halt_basis?: string[]; source?: string; site_id?: string; vehicles?: number;
}
export interface LeaseAlertSummary {
  alert_id: string; lease_id: string; district: string | null; stage: AlertStage; reason: AlertReason;
  field_request: string | null; outcome: 'no_issue' | 'order_issued' | null; closed_note: string | null;
  collector_reviewed: boolean; case_id: string | null; created_at: string; updated_at: string; has_field_report: boolean;
  lessee: string | null; mineral: string | null; simulated: boolean; boundary_quality: string | null;
  returned_note: ReturnedNote | null;
}
export interface ReturnedNote { note: string; by: string; from: 'collector_return' | 'collector_reopen' }
export interface AlertSummaryLine {
  district: string | null; open_alerts: number; by_stage: Record<string, number>; royalty_at_risk_inr: number;
  royalty_at_risk_unc_inr_1sigma: number; placeholder_rate: boolean; halts_approved_this_month: number;
}
export interface FieldReport {
  digging_seen: boolean; machines_present: boolean; vehicles_loading: boolean; pillars_found: boolean;
  illegal_activity_seen: boolean; note: string | null; by: string; photos: unknown[];
}
export interface LeaseAlert extends Omit<LeaseAlertSummary, 'has_field_report'> {
  steps: Partial<Record<OfficerStep, { answer: string | null; note: string | null; by: string }>>;
  field_report: FieldReport | null; field_photos: FieldPhoto[]; rec_id: string | null; owner_role: 'officer' | 'squad' | 'collector' | null;
  valid_from: string | null; valid_to: string | null; has_before_after?: boolean;
  history: { at: string; actor: string; action: string; detail: Record<string, unknown> }[];
}
export interface FieldPhoto {
  photo_id: string; media_type: string; sha256: string; size_bytes: number; filename: string;
  lat: number | null; lon: number | null; taken_by: string; uploaded_at: string;
}
export interface AlertActionBody { action: string; actor?: string; note?: string; data?: Record<string, unknown> }
export const alertApi = {
  scan: (district?: string) =>
    send<{ created: unknown[]; already_open: string[] }>('POST', `/lease-alerts/scan${district ? `?district=${encodeURIComponent(district)}` : ''}`, {}),
  list: (stage?: AlertStage, district?: string, outcome?: 'no_issue' | 'order_issued') =>
    get<LeaseAlertSummary[]>('/lease-alerts', { stage, district, outcome }),
  get: (id: string) => get<LeaseAlert>(`/lease-alerts/${encodeURIComponent(id)}`),
  summary: (district?: string) => get<AlertSummaryLine>('/lease-alerts/summary', { district }),
  act: (id: string, body: AlertActionBody) => send<LeaseAlert>('POST', `/lease-alerts/${encodeURIComponent(id)}/actions`, body),
  photoUrl: (id: string, photoId: string) => `${BASE}/lease-alerts/${encodeURIComponent(id)}/photos/${encodeURIComponent(photoId)}`,
  addPhoto: async (id: string, file: File, takenBy: string, pos: { lat: number; lon: number } | null) => {
    const form = new FormData();
    form.set('photo', file);
    form.set('taken_by', takenBy);
    if (pos) { form.set('lat', String(pos.lat)); form.set('lon', String(pos.lon)); }
    const res = await fetch(`${BASE}/lease-alerts/${encodeURIComponent(id)}/photos`, { method: 'POST', body: form });
    if (!res.ok) {
      let detail = `${res.status} ${res.statusText}`;
      try { const j = await res.json(); if (j?.detail) detail = String(j.detail); } catch { /* not JSON */ }
      throw new Error(detail);
    }
    return res.json() as Promise<FieldPhoto>;
  },
};

// ---- Before/after evidence sites (photo, infrared, ground type, dug outlines); most "after" images are SIMULATED
export interface BeforeAfterImage { photo: string; url: string | null; date: string | null; simulated: boolean; sensor?: string }
export interface BeforeAfterSite {
  id: string; kind: 'mine' | 'sand'; name: string; mineral: string; district: string; state: string;
  bounds: [number, number, number, number]; before: BeforeAfterImage; after: BeforeAfterImage;
  source: string; bands: number; pixel_m: number; showcase: boolean; simulated?: boolean; lease_id: string | null;
  method?: string;
  liss?: { sensor: string; before: BeforeAfterImage; after: BeforeAfterImage };
  lease: { id: string; demo: boolean; geometry: Polygon | MultiPolygon; operator?: string; quality?: string };
  digging: { geometry: Polygon | MultiPolygon; area_ha: number; outside_ha: number }[];
  vehicles: { type: string; score: number; geometry: Polygon | MultiPolygon }[];
  emit?: { sensor: string; credit: string; method: string; pixel_m: number; newly_exposed_ha: number;
    newly_exposed_by_kind_ha: Record<string, number>;
    before: { date: string; url: string | null; minerals_url: string | null };
    after: { date: string; url: string | null; minerals_url: string | null };
    classes: { key: string; label: string; color: string }[];
    area_ha: { before: Record<string, number>; after: Record<string, number> } };
  hyper?: { kinds: string[]; colours: string[]; infrared: { before: string | null; after: string | null };
    ground: { before: string | null; after: string | null } };
}
export const beforeAfterApi = {
  forLease: (leaseId: string) => get<BeforeAfterSite>(`/leases/${encodeURIComponent(leaseId)}/before-after`),
  fileUrl: (url: string | null) => (url ? `${BASE}${url}` : null),
};
