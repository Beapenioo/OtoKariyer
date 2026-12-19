import { useCallback, useEffect, useState } from "react";
import { Activity, Briefcase, Cpu, Radar, UserCheck } from "lucide-react";
import { api } from "./api";
import { DiscoveryPanel } from "./components/DiscoveryPanel";
import { JobsWorkspace } from "./components/JobsWorkspace";
import { ProfileEditor } from "./components/ProfileEditor";
import { TelemetryPanel } from "./components/TelemetryPanel";
import type { HealthResponse, JobSummary } from "./types";

type NavTab = "jobs" | "discovery" | "profile" | "telemetry";

export default function App() {
  const [tab, setTab] = useState<NavTab>("jobs");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [jobsLoading, setJobsLoading] = useState(true);
  const [toast, setToast] = useState<{ msg: string; type: "success" | "error" } | null>(null);

  const notify = useCallback((msg: string, type: "success" | "error" = "success") => {
    setToast({ msg, type });
    window.setTimeout(() => {
      setToast((prev) => (prev?.msg === msg ? null : prev));
    }, 4500);
  }, []);

  const refreshJobs = useCallback(async () => {
    setJobsLoading(true);
    try {
      const list = await api.listJobs();
      setJobs(list);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Backend bağlantısı kurulamadı", "error");
    } finally {
      setJobsLoading(false);
    }
  }, [notify]);

  useEffect(() => {
    void (async () => {
      try {
        setHealth(await api.health());
      } catch {
        // backend offline handled via toast
      }
    })();
    void refreshJobs();
  }, [refreshJobs]);

  const navItems: { id: NavTab; label: string; icon: typeof Briefcase }[] = [
    { id: "jobs", label: "İlanlar & CV Onay", icon: Briefcase },
    { id: "discovery", label: "İlan Keşfi", icon: Radar },
    { id: "profile", label: "Master Profile", icon: UserCheck },
    { id: "telemetry", label: "LLM Gözlemlenebilirlik", icon: Activity },
  ];

  return (
    <div className="min-h-screen flex bg-slate-950 text-slate-100">
      {/* Sol Navigasyon */}
      <aside className="w-60 shrink-0 border-r border-slate-800/90 bg-slate-950 flex flex-col justify-between p-4">
        <div className="space-y-6">
          <div className="px-2">
            <div className="flex items-center gap-2">
              <div className="w-8 h-8 rounded-lg bg-indigo-600 flex items-center justify-center font-bold text-white shadow-lg shadow-indigo-600/30">
                OK
              </div>
              <div>
                <h1 className="text-sm font-bold tracking-tight text-white">OtoKariyer</h1>
                <p className="text-[11px] text-slate-400">HITL AI Control Plane</p>
              </div>
            </div>
          </div>

          <nav className="space-y-1">
            {navItems.map((item) => {
              const Icon = item.icon;
              const active = tab === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => setTab(item.id)}
                  className={`w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-sm font-medium transition ${
                    active
                      ? "bg-indigo-600/20 text-indigo-200 border border-indigo-500/30"
                      : "text-slate-400 hover:text-slate-100 hover:bg-slate-900 border border-transparent"
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  {item.label}
                </button>
              );
            })}
          </nav>
        </div>

        {/* Alt Sağlayıcı Durumu */}
        <div className="bg-slate-900/90 border border-slate-800 rounded-xl p-3 space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="text-slate-400 flex items-center gap-1.5">
              <Cpu className="w-3.5 h-3.5 text-indigo-400" />
              LLM Router
            </span>
            <span
              className={`w-2 h-2 rounded-full ${health?.status === "ok" ? "bg-emerald-400" : "bg-rose-500"}`}
            />
          </div>
          <div className="flex flex-wrap gap-1">
            {(health?.configured_llm_providers ?? []).length > 0 ? (
              health!.configured_llm_providers.map((p) => (
                <span
                  key={p}
                  className="text-[10px] font-mono uppercase px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/25"
                >
                  {p}
                </span>
              ))
            ) : (
              <span className="text-[11px] text-amber-300">API bağlantısı bekleniyor</span>
            )}
          </div>
        </div>
      </aside>

      {/* Ana İçerik */}
      <main className="flex-1 min-w-0 p-5 overflow-y-auto">
        {tab === "jobs" && (
          <JobsWorkspace jobs={jobs} loading={jobsLoading} onRefresh={refreshJobs} onNotify={notify} />
        )}
        {tab === "discovery" && (
          <DiscoveryPanel
            onDiscovered={async () => {
              await refreshJobs();
            }}
            onNotify={notify}
          />
        )}
        {tab === "profile" && <ProfileEditor onNotify={notify} />}
        {tab === "telemetry" && <TelemetryPanel />}
      </main>

      {/* Bildirim Toast */}
      {toast && (
        <div
          className={`fixed bottom-5 right-5 z-50 px-4 py-3 rounded-xl border text-sm font-medium shadow-2xl max-w-md ${
            toast.type === "error"
              ? "bg-rose-950/95 border-rose-500/50 text-rose-100"
              : "bg-slate-900/95 border-emerald-500/40 text-emerald-100"
          }`}
        >
          {toast.msg}
        </div>
      )}
    </div>
  );
}
