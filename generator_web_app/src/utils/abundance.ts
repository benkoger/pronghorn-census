// Abundance estimate display rules and number formatting
// Author: Owen Martin
// ---------------------------------------------------------------------------------------------------------------------------

import type { AbundanceEstimate } from "@/models";

// The count, its interval, the density and the abundance are withheld during the detection
// check and until the estimate's figures_from tiles are reviewed: before that, one animal
// found in a tile the proposal thought empty moves the count by hundreds and the interval by
// thousands of percent, which is the estimator being honest about a tiny sample, not a result
// worth reading.
export function figuresShown(e: AbundanceEstimate | null | undefined): boolean {
  if (!e || e.phase === "detection check") return false;
  return e.figures_from === null || e.n_reviewed >= e.figures_from;
}

// Why the figures are withheld, or "" when they are shown
export function maskedNote(e: AbundanceEstimate | null | undefined): string {
  if (!e || figuresShown(e)) return "";
  const share = `${Math.round(e.show_fraction * 100)}%`;
  const from = e.figures_from === null ? "" : ` (${e.figures_from.toLocaleString()} tiles)`;
  return `Statistics masked until ${share} of tiles reviewed${from}`;
}

export function whole(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : Math.round(value).toLocaleString();
}

export function decimal(value: number | null | undefined, digits: number): string {
  return value === null || value === undefined ? "—" : value.toFixed(digits);
}

export function percent(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${(100 * value).toFixed(1)}%`;
}

// ---------------------------------------------------------------------------------------------------------------------------
// CSV export of a completed estimate: one header row and one row of figures, unrounded, so
// surveys can be stacked into one table. Areas are in km².

function csvCell(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return "";
  const text = String(value);
  return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

const KM2 = 1e6;

function perKm2(m2: number | null | undefined): number | null {
  return m2 === null || m2 === undefined ? null : m2 / KM2;
}

export function abundanceCsv(
  e: AbundanceEstimate,
  survey: { name: string; uuid: string },
  label: string | null,
): string {
  const a = e.abundance;
  const row: [string, string | number | null | undefined][] = [
    ["survey_name", survey.name],
    ["survey_uuid", survey.uuid],
    ["measurement_uuid", e.uuid],
    ["label", label],
    ["exported_at", new Date().toISOString()],
    ["status", e.status],
    ["tiles_total", e.n_units],
    ["tiles_reviewed", e.n_reviewed],
    ["target_relative_ci", e.target],
    ["relative_ci", e.relative_ci],
    ["stop_recommended_at", e.stop_recommended_at],
    ["count", e.count],
    ["count_std_error", e.std_error],
    ["count_ci_lower", e.ci_lower],
    ["count_ci_upper", e.ci_upper],
    ["surveyed_area_km2", perKm2(e.area_m2)],
    ["density_per_km2", e.density_per_km2],
    ["density_ci_lower_per_km2", e.density_ci_lower_per_km2],
    ["density_ci_upper_per_km2", e.density_ci_upper_per_km2],
    ["abundance", a?.abundance],
    ["abundance_ci_lower", a?.ci_lower],
    ["abundance_ci_upper", a?.ci_upper],
    ["abundance_sigma", a?.sigma],
    ["habitable_area_km2", perKm2(a?.habitable_area_m2)],
    ["overlap_factor", a?.overlap_factor],
  ];
  const header = row.map(([name]) => name).join(",");
  const values = row.map(([, value]) => csvCell(value)).join(",");
  return `${header}\n${values}\n`;
}

// Saves `text` as a file through the browser
export function downloadText(filename: string, text: string, type = "text/csv"): void {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Safari cancels a download whose URL is revoked straight away
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
