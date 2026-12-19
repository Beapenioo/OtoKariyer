import { useEffect, useState } from "react";
import { Building2, Loader2, Play, Radar, Save } from "lucide-react";
import { api } from "../api";
import type { DiscoveryStats, SearchConfig } from "../types";

interface Props {
  onDiscovered: () => Promise<void>;
  onNotify: (msg: string, type?: "success" | "error") => void;
}

const ALL_SOURCES = [
  { id: "linkedin", label: "LinkedIn" },
  { id: "indeed", label: "Indeed" },
  { id: "glassdoor", label: "Glassdoor" },
  { id: "kariyernet", label: "Kariyer.net" },
  { id: "ats", label: "Şirket ATS Panoları" },
];

export function DiscoveryPanel({ onDiscovered, onNotify }: Props) {
  const [config, setConfig] = useState<SearchConfig | null>(null);
  const [selectedSources, setSelectedSources] = useState<string[]>(["linkedin", "indeed", "kariyernet"]);
  const [selectedClusters, setSelectedClusters] = useState<string[]>([]);
  const [maxQueries, setMaxQueries] = useState<number>(2);
  const [running, setRunning] = useState(false);
  const [saving, setSaving] = useState(false);
  const [lastStats, setLastStats] = useState<DiscoveryStats | null>(null);

  const [atsForm, setAtsForm] = useState<{
    company: string;
    ats_type: "greenhouse" | "lever" | "ashby";
    board_token: string;
    keywords: string;
  }>({
    company: "Stripe",
    ats_type: "greenhouse",
    board_token: "stripe",
    keywords: "Engineer, Solutions",
  });
  const [pullingAts, setPullingAts] = useState(false);

  useEffect(() => {
    void (async () => {
      try {
        const cfg = await api.getSearchConfig();
        setConfig(cfg);
        setSelectedClusters(cfg.role_clusters.filter((c) => c.enabled).map((c) => c.id));
      } catch (err) {
        onNotify(err instanceof Error ? err.message : "Arama profili yüklenemedi", "error");
      }
    })();
  }, []);

  const toggleSource = (id: string) => {
    setSelectedSources((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const toggleClusterSelection = (id: string) => {
    setSelectedClusters((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const handleRunDiscovery = async () => {
    if (selectedSources.length === 0) {
      onNotify("En az bir kaynak seçmelisin.", "error");
      return;
    }
    setRunning(true);
    try {
      const stats = await api.runDiscovery({
        sources: selectedSources,
        cluster_ids: selectedClusters.length > 0 ? selectedClusters : undefined,
        max_queries_per_cluster: maxQueries,
      });
      setLastStats(stats);
      await onDiscovered();
      onNotify(`Tarama bitti: ${stats.inserted} yeni ilan eklendi (${stats.filtered_out} kıdemli elendi).`);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Tarama başarısız", "error");
    } finally {
      setRunning(false);
    }
  };

  const handlePullAts = async (e: React.FormEvent) => {
    e.preventDefault();
    setPullingAts(true);
    try {
      const kws = atsForm.keywords
        .split(",")
        .map((k) => k.trim())
        .filter(Boolean);
      const stats = await api.pullAtsBoard({
        company: atsForm.company,
        ats_type: atsForm.ats_type,
        board_token: atsForm.board_token,
        query_keywords: kws.length > 0 ? kws : undefined,
      });
      setLastStats(stats);
      await onDiscovered();
      onNotify(
        `${atsForm.company} (${atsForm.ats_type}): ${stats.inserted} yeni uygun ilan eklendi, ${stats.filtered_out} kıdemli elendi.`
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "ATS panosu çekilemedi", "error");
    } finally {
      setPullingAts(false);
    }
  };

  const handleSaveConfig = async () => {
    if (!config) return;
    setSaving(true);
    try {
      const updated = await api.saveSearchConfig(config);
      setConfig(updated);
      onNotify("Arama profilleri ve ön-filtre kuralları kaydedildi.");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Kaydedilemedi", "error");
    } finally {
      setSaving(false);
    }
  };

  if (!config) {
    return (
      <div className="flex items-center justify-center h-64 text-slate-400">
        <Loader2 className="w-6 h-6 animate-spin" />
      </div>
    );
  }

  return (
    <div className="space-y-5 max-w-6xl">
      {/* Hızlı Tarama Başlatıcı */}
      <div className="bg-slate-900/80 border border-slate-800 rounded-2xl p-5 space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-3">
          <div>
            <h2 className="text-base font-bold text-slate-100 flex items-center gap-2">
              <Radar className="w-5 h-5 text-indigo-400" />
              Çok Kaynaklı İlan Taraması Başlat
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Seçili kaynak ve rol kümelerinden ilan çeker; 0–{config.filter_rules.max_experience_years} yıl kuralı ile
              kıdemli ilanları LLM'e gitmeden eler ve tekilleştirir.
            </p>
          </div>
          <button
            onClick={() => void handleRunDiscovery()}
            disabled={running}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-sm font-semibold text-white transition"
          >
            {running ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
            {running ? "Taranıyor..." : "Taramayı Başlat"}
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 pt-1">
          <div className="space-y-2">
            <label className="text-xs font-semibold uppercase tracking-wider text-slate-400">Kaynaklar</label>
            <div className="flex flex-wrap gap-2">
              {ALL_SOURCES.map((src) => {
                const active = selectedSources.includes(src.id);
                return (
                  <button
                    key={src.id}
                    type="button"
                    onClick={() => toggleSource(src.id)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition ${
                      active
                        ? "bg-indigo-600/20 border-indigo-500 text-indigo-200"
                        : "bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    {src.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="space-y-2">
            <label className="text-xs font-semibold uppercase tracking-wider text-slate-400">Rol Kümeleri</label>
            <div className="flex flex-col gap-1.5">
              {config.role_clusters.map((cluster) => {
                const active = selectedClusters.includes(cluster.id);
                return (
                  <label
                    key={cluster.id}
                    className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer select-none"
                  >
                    <input
                      type="checkbox"
                      checked={active}
                      onChange={() => toggleClusterSelection(cluster.id)}
                      className="rounded border-slate-700 bg-slate-950 text-indigo-500"
                    />
                    <span>{cluster.name}</span>
                    <span className="text-xs text-slate-500">({cluster.queries.length} unvan)</span>
                  </label>
                );
              })}
            </div>
          </div>

          <div className="space-y-2">
            <label className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Küme Başına Sorgu Limiti
            </label>
            <input
              type="number"
              min={1}
              max={10}
              value={maxQueries}
              onChange={(e) => setMaxQueries(Math.max(1, Number(e.target.value) || 1))}
              className="w-28 bg-slate-950 border border-slate-700 rounded-lg px-3 py-1.5 text-sm font-mono"
            />
            <p className="text-xs text-slate-500">
              Hızlı tarama için 1–2, kapsamlı günlük tarama için 6 seçebilirsin.
            </p>
          </div>
        </div>

        {lastStats && (
          <div className="space-y-2.5">
            <div className="bg-slate-950 border border-slate-800 rounded-xl p-4 grid grid-cols-2 md:grid-cols-4 gap-3 text-center">
              <div>
                <div className="text-xs text-slate-400">Çekilen Ham İlan</div>
                <div className="text-xl font-bold font-mono text-slate-100">{lastStats.fetched}</div>
              </div>
              <div>
                <div className="text-xs text-slate-400">Ön-Filtre ile Elenen</div>
                <div className="text-xl font-bold font-mono text-amber-300">{lastStats.filtered_out}</div>
              </div>
              <div>
                <div className="text-xs text-slate-400">Mükerrer (Duplicate)</div>
                <div className="text-xl font-bold font-mono text-slate-400">{lastStats.duplicates}</div>
              </div>
              <div>
                <div className="text-xs text-slate-400">Yeni Eklenen</div>
                <div className="text-xl font-bold font-mono text-emerald-300">{lastStats.inserted}</div>
              </div>
            </div>
            {lastStats.errors.length > 0 && (
              <div className="bg-amber-500/10 border border-amber-500/30 rounded-xl p-3 text-xs text-amber-200 space-y-1">
                {lastStats.errors.map((err, i) => (
                  <div key={i}>• {err}</div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Doğrudan Şirket ATS Panosu Çekme */}
      <form
        onSubmit={handlePullAts}
        className="bg-slate-900/80 border border-slate-800 rounded-2xl p-5 space-y-3"
      >
        <h3 className="text-sm font-bold text-slate-100 flex items-center gap-2">
          <Building2 className="w-4 h-4 text-emerald-400" />
          Şirket Kariyer Sayfasından Doğrudan Çek (Greenhouse / Lever / Ashby JSON API)
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-5 gap-3">
          <input
            required
            placeholder="Şirket Adı (örn. Stripe)"
            value={atsForm.company}
            onChange={(e) => setAtsForm({ ...atsForm, company: e.target.value })}
            className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm"
          />
          <select
            value={atsForm.ats_type}
            onChange={(e) =>
              setAtsForm({ ...atsForm, ats_type: e.target.value as "greenhouse" | "lever" | "ashby" })
            }
            className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm"
          >
            <option value="greenhouse">Greenhouse</option>
            <option value="lever">Lever</option>
            <option value="ashby">Ashby</option>
          </select>
          <input
            required
            placeholder="Board Token (örn. stripe)"
            value={atsForm.board_token}
            onChange={(e) => setAtsForm({ ...atsForm, board_token: e.target.value })}
            className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm font-mono"
          />
          <input
            placeholder="Anahtar kelimeler (virgülle)"
            value={atsForm.keywords}
            onChange={(e) => setAtsForm({ ...atsForm, keywords: e.target.value })}
            className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm"
          />
          <button
            type="submit"
            disabled={pullingAts}
            className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-sm font-medium text-white"
          >
            {pullingAts ? <Loader2 className="w-4 h-4 animate-spin" /> : "ATS'den Çek"}
          </button>
        </div>
      </form>

      {/* Rol Kümeleri & Sıfır-Token Ön-Filtre Kuralları */}
      <div className="bg-slate-900/80 border border-slate-800 rounded-2xl p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-bold text-slate-100">Arama Profilleri ve Ön-Filtre Kuralları</h3>
          <button
            onClick={() => void handleSaveConfig()}
            disabled={saving}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-medium text-slate-100"
          >
            {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
            Ayarları Kaydet
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="space-y-1.5">
            <label className="text-xs text-slate-400">Hedef Lokasyonlar (satır başına bir tane)</label>
            <textarea
              rows={3}
              value={config.locations.join("\n")}
              onChange={(e) =>
                setConfig({
                  ...config,
                  locations: e.target.value
                    .split("\n")
                    .map((x) => x.trim())
                    .filter(Boolean),
                })
              }
              className="w-full bg-slate-950 border border-slate-700 rounded-lg p-2.5 text-sm font-mono"
            />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs text-slate-400">Hariç Tutulan Kıdem Kelimeleri (virgülle)</label>
            <textarea
              rows={3}
              value={config.filter_rules.excluded_title_keywords.join(", ")}
              onChange={(e) =>
                setConfig({
                  ...config,
                  filter_rules: {
                    ...config.filter_rules,
                    excluded_title_keywords: e.target.value
                      .split(",")
                      .map((x) => x.trim())
                      .filter(Boolean),
                  },
                })
              }
              className="w-full bg-slate-950 border border-slate-700 rounded-lg p-2.5 text-xs font-mono"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {config.role_clusters.map((cluster, idx) => (
            <div key={cluster.id} className="bg-slate-950 border border-slate-800 rounded-xl p-3.5 space-y-2">
              <div className="text-xs font-semibold text-indigo-300">{cluster.name}</div>
              <textarea
                rows={6}
                value={cluster.queries.join("\n")}
                onChange={(e) => {
                  const next = [...config.role_clusters];
                  next[idx] = {
                    ...cluster,
                    queries: e.target.value
                      .split("\n")
                      .map((q) => q.trim())
                      .filter(Boolean),
                  };
                  setConfig({ ...config, role_clusters: next });
                }}
                className="w-full bg-slate-900 border border-slate-800 rounded-lg p-2 text-xs font-mono text-slate-200"
              />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
