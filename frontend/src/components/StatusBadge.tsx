import type { JobStatus } from "../types";

const STATUS_META: Record<JobStatus, { label: string; classes: string }> = {
  DISCOVERED: { label: "Keşfedildi", classes: "bg-slate-800 text-slate-300 border-slate-700" },
  SCORED: { label: "Puanlandı", classes: "bg-sky-500/15 text-sky-300 border-sky-500/30" },
  SKIPPED: { label: "Elendi", classes: "bg-rose-500/15 text-rose-300 border-rose-500/30" },
  TAILORED: { label: "CV Hazır", classes: "bg-violet-500/15 text-violet-300 border-violet-500/30" },
  APPROVED: { label: "Onaylandı", classes: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30" },
  FORM_FILLING: { label: "Dolduruluyor", classes: "bg-amber-500/15 text-amber-300 border-amber-500/30" },
  AWAITING_SUBMIT: { label: "Onay Bekliyor", classes: "bg-amber-500/20 text-amber-200 border-amber-400/40" },
  APPLIED: { label: "Başvuruldu", classes: "bg-teal-500/20 text-teal-200 border-teal-400/40" },
  FAILED: { label: "Hata", classes: "bg-red-500/20 text-red-300 border-red-500/40" },
};

export function StatusBadge({ status }: { status: JobStatus }) {
  const meta = STATUS_META[status] ?? STATUS_META.DISCOVERED;
  return (
    <span className={`inline-flex items-center px-2 py-0.5 text-xs font-medium rounded-full border ${meta.classes}`}>
      {meta.label}
    </span>
  );
}

export function ScorePill({ score }: { score: number | null }) {
  if (score === null || score === undefined) {
    return (
      <span className="inline-flex items-center px-2 py-0.5 text-xs font-mono rounded-md bg-slate-800 text-slate-400 border border-slate-700">
        --
      </span>
    );
  }
  const color =
    score >= 80
      ? "bg-emerald-500/20 text-emerald-300 border-emerald-500/40"
      : score >= 65
        ? "bg-amber-500/20 text-amber-300 border-amber-500/40"
        : "bg-rose-500/20 text-rose-300 border-rose-500/40";
  return (
    <span className={`inline-flex items-center px-2 py-0.5 text-xs font-mono font-semibold rounded-md border ${color}`}>
      {score}/100
    </span>
  );
}
