import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  FileText,
  Link2,
  Loader2,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
  Sparkles,
  Trash2,
  Wand2,
  XCircle,
} from "lucide-react";
import { api } from "../api";
import type { AgentSessionResult, JobDetail, JobStatus, JobSummary } from "../types";
import { ScorePill, StatusBadge } from "./StatusBadge";

interface Props {
  jobs: JobSummary[];
  loading: boolean;
  onRefresh: () => Promise<void>;
  onNotify: (msg: string, type?: "success" | "error") => void;
}

const FILTER_TABS: { key: string; label: string }[] = [
  { key: "ALL", label: "Tümü" },
  { key: "DISCOVERED", label: "Keşfedildi" },
  { key: "SCORED", label: "Puanlandı" },
  { key: "TAILORED", label: "CV Hazır" },
  { key: "APPROVED", label: "Onaylandı" },
  { key: "APPLIED", label: "Başvuruldu" },
  { key: "SKIPPED", label: "Elendi" },
];

export function JobsWorkspace({ jobs, loading, onRefresh, onNotify }: Props) {
  const [filterStatus, setFilterStatus] = useState<string>("ALL");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<JobDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [reviewTab, setReviewTab] = useState<"cv" | "cover" | "jd">("cv");

  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [agentReport, setAgentReport] = useState<AgentSessionResult | null>(null);
  const [urlInput, setUrlInput] = useState("");
  const [showManualModal, setShowManualModal] = useState(false);
  const [manualForm, setManualForm] = useState({
    company: "",
    title: "",
    url: "",
    location: "Istanbul, Turkey",
    description: "",
  });
  const [cvNonce, setCvNonce] = useState(0);

  const filteredJobs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return jobs.filter((j) => {
      if (filterStatus !== "ALL" && j.status !== filterStatus) return false;
      if (!q) return true;
      return (
        j.title.toLowerCase().includes(q) ||
        j.company.toLowerCase().includes(q) ||
        j.location.toLowerCase().includes(q) ||
        j.source.toLowerCase().includes(q)
      );
    });
  }, [jobs, filterStatus, searchQuery]);

  useEffect(() => {
    if (selectedId === null && filteredJobs.length > 0) {
      setSelectedId(filteredJobs[0].id);
    }
  }, [filteredJobs, selectedId]);

  const loadDetail = async (id: number) => {
    setDetailLoading(true);
    try {
      const data = await api.getJob(id);
      setDetail(data);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "İlan detayı yüklenemedi", "error");
    } finally {
      setDetailLoading(false);
    }
  };

  useEffect(() => {
    setAgentReport(null);
    if (selectedId !== null) {
      void loadDetail(selectedId);
    } else {
      setDetail(null);
    }
  }, [selectedId]);

  const kpis = useMemo(() => {
    return {
      total: jobs.length,
      unscored: jobs.filter((j) => j.status === "DISCOVERED").length,
      highMatch: jobs.filter((j) => j.status !== "SKIPPED" && (j.match_score ?? 0) >= 65).length,
      tailored: jobs.filter((j) => j.has_pdf).length,
      applied: jobs.filter((j) => j.status === "APPLIED" || j.status === "APPROVED").length,
    };
  }, [jobs]);

  const handleIngestUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!urlInput.trim()) return;
    setBusyAction("url");
    try {
      const res = await api.ingestFromUrl(urlInput.trim());
      setUrlInput("");
      await onRefresh();
      const newId = res.stats.inserted_job_ids[0];
      if (newId) setSelectedId(newId);
      onNotify(
        res.stats.inserted > 0
          ? `İlan URL'den çekildi${res.prefilter_passed ? "" : ` (Not: ön-filtre uyarısı: ${res.prefilter_reason})`}.`
          : "Bu ilan zaten veritabanında mevcut."
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "URL okunamadı", "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleBatchScore = async () => {
    setBusyAction("batch-score");
    try {
      const res = await api.scoreBatch(25);
      await onRefresh();
      if (selectedId) await loadDetail(selectedId);
      onNotify(`Toplu puanlama tamamlandı: ${res.scored} başarılı, ${res.failed} hata.`);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Toplu puanlama başarısız", "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleScoreOne = async (jobId: number) => {
    setBusyAction("score");
    try {
      await api.scoreJob(jobId);
      await onRefresh();
      await loadDetail(jobId);
      onNotify("AI uyum puanı hesaplandı.");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Puanlama başarısız", "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleTailor = async (jobId: number) => {
    setBusyAction("tailor");
    try {
      await api.tailorCv(jobId);
      await onRefresh();
      await loadDetail(jobId);
      setCvNonce((n) => n + 1);
      setReviewTab("cv");
      onNotify("İlana özel ATS-uyumlu CV ve PDF üretildi!");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "CV özelleştirme başarısız", "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleStatusChange = async (jobId: number, status: JobStatus) => {
    setBusyAction(`status-${status}`);
    try {
      await api.updateJobStatus(jobId, status);
      await onRefresh();
      await loadDetail(jobId);
      onNotify(`Durum güncellendi: ${status}`);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Durum güncellenemedi", "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleDelete = async (jobId: number) => {
    setBusyAction("delete");
    try {
      await api.deleteJob(jobId);
      setSelectedId(null);
      await onRefresh();
      onNotify("İlan silindi.");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Silinemedi", "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleAgentFill = async (jobId: number, resumeOpenTab = false) => {
    setBusyAction(resumeOpenTab ? "agent-resume" : "agent-fill");
    try {
      const res = await api.fillJobForm(jobId, resumeOpenTab);
      setAgentReport(res);
      await onRefresh();
      await loadDetail(jobId);
      onNotify(res.message, res.status === "FAILED" ? "error" : "success");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Tarayıcı ajanı çalıştırılamadı", "error");
    } finally {
      setBusyAction(null);
    }
  };

  const handleCloseBrowser = async () => {
    try {
      await api.closeAgentBrowser();
      setAgentReport(null);
      onNotify("Kalıcı tarayıcı penceresi kapatıldı.");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Tarayıcı kapatılamadı", "error");
    }
  };

  const handleManualSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusyAction("manual");
    try {
      const res = await api.addManualJob(manualForm);
      setShowManualModal(false);
      setManualForm({ company: "", title: "", url: "", location: "Istanbul, Turkey", description: "" });
      await onRefresh();
      setSelectedId(res.id);
      onNotify(res.duplicate ? "İlan zaten mevcut." : "Manuel ilan eklendi.");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Eklenemedi", "error");
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <div className="flex flex-col h-full gap-4">
      {/* KPI Şeridi */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        {[
          { label: "Toplam İlan", value: kpis.total, accent: "text-slate-100" },
          { label: "Puan Bekleyen", value: kpis.unscored, accent: "text-sky-300" },
          { label: "Yüksek Uyum (≥65)", value: kpis.highMatch, accent: "text-emerald-300" },
          { label: "Özel CV Hazır", value: kpis.tailored, accent: "text-violet-300" },
          { label: "Onaylı / Başvurulan", value: kpis.applied, accent: "text-teal-300" },
        ].map((card) => (
          <div
            key={card.label}
            className="bg-slate-900/80 border border-slate-800 rounded-xl px-4 py-3 flex flex-col justify-between"
          >
            <span className="text-xs text-slate-400">{card.label}</span>
            <span className={`text-2xl font-bold font-mono mt-1 ${card.accent}`}>{card.value}</span>
          </div>
        ))}
      </div>

      {/* Hızlı Aksiyon Çubuğu */}
      <div className="flex flex-wrap items-center gap-2 bg-slate-900/70 border border-slate-800 rounded-xl p-3">
        <form onSubmit={handleIngestUrl} className="flex-1 min-w-[260px] flex items-center gap-2">
          <div className="relative flex-1">
            <Link2 className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="url"
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
              placeholder="Herhangi bir şirket ilan linki yapıştır (Greenhouse, Lever, Kariyer.net, şirket sitesi...)"
              className="w-full bg-slate-950 border border-slate-700 rounded-lg pl-9 pr-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-indigo-500"
            />
          </div>
          <button
            type="submit"
            disabled={busyAction !== null || !urlInput.trim()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-sm font-medium text-white transition"
          >
            {busyAction === "url" ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plus className="w-4 h-4" />}
            URL'den Çek
          </button>
        </form>

        <button
          onClick={() => setShowManualModal(true)}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-sm text-slate-200 transition"
        >
          <FileText className="w-4 h-4" />
          Manuel Ekle
        </button>

        <button
          onClick={handleBatchScore}
          disabled={busyAction !== null || kpis.unscored === 0}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-sky-600/20 hover:bg-sky-600/30 border border-sky-500/40 disabled:opacity-40 text-sm font-medium text-sky-200 transition"
        >
          {busyAction === "batch-score" ? (
            <Loader2 className="w-4 h-4 animate-spin" />
          ) : (
            <Sparkles className="w-4 h-4" />
          )}
          Toplu Puanla ({kpis.unscored})
        </button>

        <button
          onClick={() => void onRefresh()}
          disabled={loading}
          className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 transition"
          title="Yenile"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
        </button>
      </div>

      {/* Ana İki Sütunlu Çalışma Alanı (Master-Detail HITL) */}
      <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Sol Liste */}
        <div className="lg:col-span-5 flex flex-col bg-slate-900/70 border border-slate-800 rounded-xl overflow-hidden min-h-[480px]">
          <div className="p-3 border-b border-slate-800 space-y-2.5">
            <div className="relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Şirket, pozisyon, lokasyon ara..."
                className="w-full bg-slate-950 border border-slate-700 rounded-lg pl-9 pr-3 py-1.5 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-indigo-500"
              />
            </div>
            <div className="flex flex-wrap gap-1.5">
              {FILTER_TABS.map((tab) => (
                <button
                  key={tab.key}
                  onClick={() => setFilterStatus(tab.key)}
                  className={`px-2.5 py-1 rounded-md text-xs font-medium transition ${
                    filterStatus === tab.key
                      ? "bg-indigo-600 text-white"
                      : "bg-slate-800/80 text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          <div className="flex-1 overflow-y-auto divide-y divide-slate-800/70">
            {filteredJobs.length === 0 ? (
              <div className="p-8 text-center text-sm text-slate-400">
                Henüz bu filtrede ilan yok. Yukarıdan bir link yapıştırabilir veya{" "}
                <strong className="text-slate-200">İlan Keşfi</strong> sekmesinden tarama başlatabilirsin.
              </div>
            ) : (
              filteredJobs.map((job) => {
                const selected = job.id === selectedId;
                return (
                  <button
                    key={job.id}
                    onClick={() => setSelectedId(job.id)}
                    className={`w-full text-left p-3.5 transition ${
                      selected
                        ? "bg-indigo-500/15 border-l-2 border-l-indigo-400"
                        : "hover:bg-slate-800/50 border-l-2 border-l-transparent"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="text-sm font-semibold text-slate-100 truncate">{job.title}</div>
                        <div className="text-xs text-slate-400 mt-0.5 truncate">
                          {job.company} {job.location ? `• ${job.location}` : ""}
                        </div>
                      </div>
                      <ScorePill score={job.match_score} />
                    </div>
                    <div className="flex items-center justify-between gap-2 mt-2.5">
                      <div className="flex items-center gap-1.5">
                        <StatusBadge status={job.status} />
                        <span className="text-[11px] uppercase font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-400">
                          {job.source}
                        </span>
                        {job.ats_type !== job.source && job.ats_type !== "unknown" && (
                          <span className="text-[11px] font-mono px-1.5 py-0.5 rounded bg-slate-800/70 text-indigo-300">
                            {job.ats_type}
                          </span>
                        )}
                      </div>
                      {job.has_pdf && (
                        <span className="text-[11px] text-violet-300 font-medium flex items-center gap-1">
                          <FileText className="w-3 h-3" /> PDF
                        </span>
                      )}
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Sağ HITL İnceleme & CV Önizleme Paneli */}
        <div className="lg:col-span-7 flex flex-col bg-slate-900/70 border border-slate-800 rounded-xl overflow-hidden min-h-[480px]">
          {!detail ? (
            <div className="flex-1 flex flex-col items-center justify-center text-slate-400 p-8 text-center">
              {detailLoading ? (
                <Loader2 className="w-6 h-6 animate-spin text-indigo-400" />
              ) : (
                <>
                  <Wand2 className="w-8 h-8 text-slate-600 mb-2" />
                  <p className="text-sm">İncelemek ve özel CV üretmek için soldan bir ilan seç.</p>
                </>
              )}
            </div>
          ) : (
            <div className="flex flex-col h-full">
              {/* Üst Başlık ve Aksiyonlar */}
              <div className="p-4 border-b border-slate-800 space-y-3">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2 flex-wrap">
                      <h2 className="text-lg font-bold text-slate-100">{detail.title}</h2>
                      <StatusBadge status={detail.status} />
                      <ScorePill score={detail.match_score} />
                    </div>
                    <div className="text-xs text-slate-400 mt-1 flex items-center gap-2 flex-wrap">
                      <span className="font-medium text-slate-300">{detail.company}</span>
                      {detail.location && <span>• {detail.location}</span>}
                      <span>• ATS: {detail.ats_type}</span>
                      <a
                        href={detail.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-indigo-400 hover:text-indigo-300 underline"
                      >
                        İlanı Aç <ExternalLink className="w-3 h-3" />
                      </a>
                    </div>
                  </div>
                  <button
                    onClick={() => void handleDelete(detail.id)}
                    disabled={busyAction !== null}
                    className="p-1.5 rounded-lg text-slate-500 hover:text-rose-400 hover:bg-rose-500/10 transition"
                    title="İlanı Sil"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>

                {/* HITL Aksiyon Butonları */}
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    onClick={() => void handleScoreOne(detail.id)}
                    disabled={busyAction !== null}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-sky-600/20 hover:bg-sky-600/30 border border-sky-500/40 text-xs font-medium text-sky-200 disabled:opacity-50"
                  >
                    {busyAction === "score" ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <Sparkles className="w-3.5 h-3.5" />
                    )}
                    AI Puanla
                  </button>

                  <button
                    onClick={() => void handleTailor(detail.id)}
                    disabled={busyAction !== null}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-xs font-medium text-white disabled:opacity-50"
                  >
                    {busyAction === "tailor" ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <Wand2 className="w-3.5 h-3.5" />
                    )}
                    Özel CV & PDF Üret
                  </button>

                  {detail.application?.has_pdf && (
                    <a
                      href={`/api/jobs/${detail.id}/cv/pdf`}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-medium text-slate-200"
                    >
                      <Download className="w-3.5 h-3.5" />
                      PDF İndir
                    </a>
                  )}

                  <button
                    onClick={() => void handleStatusChange(detail.id, "APPROVED")}
                    disabled={busyAction !== null}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600/20 hover:bg-emerald-600/30 border border-emerald-500/40 text-xs font-medium text-emerald-200 disabled:opacity-50"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    Onayla (HITL)
                  </button>

                  <button
                    onClick={() => void handleAgentFill(detail.id, false)}
                    disabled={busyAction !== null}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-xs font-semibold text-slate-950 disabled:opacity-50"
                  >
                    {busyAction === "agent-fill" ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <Bot className="w-3.5 h-3.5" />
                    )}
                    Ajanla Formu Doldur
                  </button>

                  <button
                    onClick={() => void handleStatusChange(detail.id, "APPLIED")}
                    disabled={busyAction !== null}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-teal-600/20 hover:bg-teal-600/30 border border-teal-500/40 text-xs font-medium text-teal-200 disabled:opacity-50"
                  >
                    <Send className="w-3.5 h-3.5" />
                    Başvuruldu
                  </button>
                </div>

                {/* HITL Tarayıcı Ajanı Canlı Rapor Kartı */}
                {agentReport && agentReport.job_id === detail.id && (
                  <div className="bg-amber-500/10 border border-amber-500/35 rounded-xl p-3 space-y-2 text-xs">
                    <div className="flex items-center justify-between flex-wrap gap-2">
                      <div className="flex items-center gap-2 font-semibold text-amber-200">
                        <Bot className="w-4 h-4" />
                        <span>{agentReport.message}</span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <button
                          onClick={() => void handleAgentFill(detail.id, true)}
                          disabled={busyAction !== null}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/40 text-amber-100"
                        >
                          {busyAction === "agent-resume" ? (
                            <Loader2 className="w-3 h-3 animate-spin" />
                          ) : (
                            <RotateCcw className="w-3 h-3" />
                          )}
                          Açık Sekmede Devam Et
                        </button>
                        <button
                          onClick={() => void handleCloseBrowser()}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-300"
                        >
                          <XCircle className="w-3 h-3" />
                          Tarayıcıyı Kapat
                        </button>
                      </div>
                    </div>

                    <div className="flex flex-wrap gap-2 text-[11px] font-mono">
                      <span className="px-2 py-0.5 rounded bg-slate-900 text-slate-200">
                        Alan: {agentReport.fields_filled}/{agentReport.fields_detected}
                      </span>
                      <span
                        className={`px-2 py-0.5 rounded ${
                          agentReport.cv_uploaded
                            ? "bg-emerald-500/20 text-emerald-300"
                            : "bg-slate-900 text-slate-400"
                        }`}
                      >
                        {agentReport.cv_uploaded ? "✓ Özel PDF Yüklendi" : "PDF Yüklenmedi"}
                      </span>
                      {agentReport.llm_provider && (
                        <span className="px-2 py-0.5 rounded bg-slate-900 text-indigo-300">
                          {agentReport.llm_provider} ({agentReport.latency_ms} ms)
                        </span>
                      )}
                    </div>

                    {agentReport.needs_user_attention.length > 0 && (
                      <div className="bg-slate-950/70 border border-amber-500/25 rounded-lg p-2 space-y-1">
                        <div className="flex items-center gap-1 font-semibold text-amber-300">
                          <AlertTriangle className="w-3.5 h-3.5" />
                          Kontrol Etmen Gereken Alanlar:
                        </div>
                        <ul className="list-disc list-inside text-slate-200 space-y-0.5">
                          {agentReport.needs_user_attention.map((item, i) => (
                            <li key={i}>{item}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                )}

                {/* AI Uyum Analizi Özeti */}
                {detail.match_analysis && (
                  <div className="bg-slate-950/80 border border-slate-800 rounded-lg p-3 space-y-2 text-xs">
                    <p className="text-slate-300 leading-relaxed">{detail.match_analysis.reasoning}</p>
                    <div className="flex flex-wrap gap-1.5">
                      {detail.match_analysis.matched_skills.map((s) => (
                        <span
                          key={`m-${s}`}
                          className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/25"
                        >
                          ✓ {s}
                        </span>
                      ))}
                      {detail.match_analysis.missing_skills.map((s) => (
                        <span
                          key={`x-${s}`}
                          className="px-2 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/25"
                        >
                          ! {s}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {/* Alt Sekmeler */}
                <div className="flex gap-2 pt-1">
                  {[
                    { id: "cv" as const, label: "Canlı CV Önizleme" },
                    { id: "cover" as const, label: "Ön Yazı & AI Notları" },
                    { id: "jd" as const, label: "İlan Açıklaması" },
                  ].map((t) => (
                    <button
                      key={t.id}
                      onClick={() => setReviewTab(t.id)}
                      className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                        reviewTab === t.id
                          ? "bg-slate-800 text-white border border-slate-700"
                          : "text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* İçerik Alanı */}
              <div className="flex-1 min-h-0 overflow-y-auto p-4">
                {reviewTab === "cv" &&
                  (detail.application?.has_html ? (
                    <div className="h-full min-h-[520px] rounded-lg overflow-hidden border border-slate-700 bg-white">
                      <iframe
                        key={`${detail.id}-${cvNonce}`}
                        src={`/api/jobs/${detail.id}/cv/html?v=${cvNonce}`}
                        title="ATS CV Önizleme"
                        className="w-full h-full min-h-[520px]"
                      />
                    </div>
                  ) : (
                    <div className="h-64 flex flex-col items-center justify-center text-slate-400 border border-dashed border-slate-700 rounded-xl p-6 text-center">
                      <FileText className="w-8 h-8 text-slate-600 mb-2" />
                      <p className="text-sm">Bu ilan için henüz özel CV üretilmedi.</p>
                      <button
                        onClick={() => void handleTailor(detail.id)}
                        disabled={busyAction !== null}
                        className="mt-3 inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-violet-600 hover:bg-violet-500 text-xs font-medium text-white"
                      >
                        <Wand2 className="w-3.5 h-3.5" />
                        Şimdi Özel CV & PDF Üret
                      </button>
                    </div>
                  ))}

                {reviewTab === "cover" && (
                  <div className="space-y-4">
                    {detail.tailoring_notes && (
                      <div className="bg-violet-500/10 border border-violet-500/30 rounded-xl p-4">
                        <h4 className="text-xs font-semibold uppercase tracking-wider text-violet-300 mb-1.5">
                          AI Özelleştirme Notları (Neler Öne Çıkarıldı?)
                        </h4>
                        <p className="text-sm text-slate-200 leading-relaxed">{detail.tailoring_notes}</p>
                      </div>
                    )}
                    {detail.application?.cover_letter ? (
                      <div className="bg-slate-950 border border-slate-800 rounded-xl p-4 space-y-2">
                        <div className="flex items-center justify-between">
                          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                            Ön Yazı (Cover Letter)
                          </h4>
                          <button
                            onClick={() => {
                              void navigator.clipboard.writeText(detail.application?.cover_letter || "");
                              onNotify("Ön yazı panoya kopyalandı.");
                            }}
                            className="inline-flex items-center gap-1 text-xs text-indigo-400 hover:text-indigo-300"
                          >
                            <Copy className="w-3.5 h-3.5" /> Kopyala
                          </button>
                        </div>
                        <pre className="whitespace-pre-wrap font-sans text-sm text-slate-200 leading-relaxed">
                          {detail.application.cover_letter}
                        </pre>
                      </div>
                    ) : (
                      <p className="text-sm text-slate-400">
                        Ön yazı ve özelleştirme notları için önce <strong>Özel CV & PDF Üret</strong> butonuna bas.
                      </p>
                    )}
                  </div>
                )}

                {reviewTab === "jd" && (
                  <div className="bg-slate-950 border border-slate-800 rounded-xl p-4">
                    <pre className="whitespace-pre-wrap font-sans text-sm text-slate-300 leading-relaxed">
                      {detail.description}
                    </pre>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Manuel İlan Ekleme Modalı */}
      {showManualModal && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <form
            onSubmit={handleManualSubmit}
            className="bg-slate-900 border border-slate-700 rounded-2xl w-full max-w-lg p-5 space-y-3"
          >
            <h3 className="text-base font-bold text-slate-100">Manuel İlan Ekle</h3>
            <div className="grid grid-cols-2 gap-3">
              <input
                required
                placeholder="Şirket Adı"
                value={manualForm.company}
                onChange={(e) => setManualForm({ ...manualForm, company: e.target.value })}
                className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm"
              />
              <input
                required
                placeholder="Pozisyon Başlığı"
                value={manualForm.title}
                onChange={(e) => setManualForm({ ...manualForm, title: e.target.value })}
                className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <input
                required
                type="url"
                placeholder="İlan URL"
                value={manualForm.url}
                onChange={(e) => setManualForm({ ...manualForm, url: e.target.value })}
                className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm"
              />
              <input
                placeholder="Lokasyon"
                value={manualForm.location}
                onChange={(e) => setManualForm({ ...manualForm, location: e.target.value })}
                className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm"
              />
            </div>
            <textarea
              required
              rows={6}
              placeholder="İlan açıklaması (en az 20 karakter)..."
              value={manualForm.description}
              onChange={(e) => setManualForm({ ...manualForm, description: e.target.value })}
              className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowManualModal(false)}
                className="px-3.5 py-2 rounded-lg bg-slate-800 text-sm text-slate-300"
              >
                İptal
              </button>
              <button
                type="submit"
                disabled={busyAction !== null}
                className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-sm font-medium text-white"
              >
                Kaydet
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
