import { E, F, S, has } from "./data.ts";

export interface Chip {
  label: string;
  title: string;
  kind: "signal" | "warn" | "plain";
}

/** Pair flags as text chips (docs/03-statistics.md, flags table). */
export function pairChips(status: number, flags: number | null, eventBits = 0): Chip[] {
  const out: Chip[] = [];
  if (has(status, S.emerging)) out.push({ label: "Emerging", kind: "signal", title: "Newly a signal: in each of the last two quarters, and never one before the past year." });
  if (has(status, S.recent)) out.push({ label: "Recent change", kind: "signal", title: "A signal in the last eight quarters' reports, though not on all reports to date." });
  const ime = has(flags, F.ime) || has(eventBits, E.ime);
  const dme = has(flags, F.dme) || has(eventBits, E.dme);
  if (dme) out.push({ label: "DME", kind: "plain", title: "On EMA's Designated Medical Event list: serious, often medicine-related, reviewed case by case." });
  else if (ime) out.push({ label: "IME", kind: "plain", title: "On EMA's Important Medical Event list." });
  if (flags == null) return out;
  if (has(flags, F.label_known)) {
    out.push(has(flags, F.on_label)
      ? { label: "On US label", kind: "plain", title: "Found on the medicine's US label (OnSIDES)." }
      : { label: "Not found on label", kind: "plain", title: "Not found on the medicine's US label by OnSIDES, which can miss reactions worded differently." });
  }
  const warn: [number, string, string][] = [
    [F.likely_indication, "Likely indication", "The event is often the reason the medicine was given."],
    [F.non_clinical, "Not a clinical event", "A product, process, exposure or administrative term."],
    [F.co_reported, "Co-reported", "Most cases also name one other medicine with the same event."],
    [F.single_sender, "Single sender", "Most cases came from one sender."],
    [F.litigation_heavy, "Litigation", "A quarter or more of the cases were reported by lawyers."],
    [F.burst, "Burst", "Half the cases arrived in one quarter (stimulated reporting)."],
    [F.pregnancy_reports, "Pregnancy reports", "Most cases are pregnancy or newborn exposure reports."],
  ];
  for (const [bit, label, title] of warn) if (has(flags, bit)) out.push({ label, title, kind: "warn" });
  return out;
}

export function eventChips(bits: number): Chip[] {
  const out: Chip[] = [];
  if (has(bits, E.dme)) out.push({ label: "DME", kind: "plain", title: "On EMA's Designated Medical Event list." });
  else if (has(bits, E.ime)) out.push({ label: "IME", kind: "plain", title: "On EMA's Important Medical Event list." });
  if (has(bits, E.non_clinical)) out.push({ label: "Not a clinical event", kind: "warn", title: "A product, process, exposure or administrative term." });
  return out;
}
