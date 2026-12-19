import { useEffect, useState } from "react";
import { Activity, Loader2, RefreshCw } from "lucide-react";
import { api } from "../api";
import type { ExecutionLogItem } from "../types";

export function TelemetryPanel() {
  const [logs, setLogs] = useState<ExecutionLogItem[]>([]);
  const [loading, setLoading] = useState(true);

  const load = async () => {
    setLoading(true);
    try {
      setLogs(await api.listLogs(100));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  return (
    <div className="max-w-6xl space-y-4">
      <div className="flex items-center justify-between bg-slate-900/80 border border-slate-800 rounded-2xl p-4">
        <div>
          <h2 className="text-base font-bold text-slate-100 flex items-center gap-2">
            <Activity className="w-5 h-5 text-sky-400" />
            LLM & Sistem Gözlemlenebilirliği (Execution Logs)
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Hangi aşamada hangi ücretsiz LLM sağlayıcısının kullanıldığını, gecikme süresini ve fallback olaylarını izle.
          </p>
        </div>
        <button
          onClick={() => void load()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs text-slate-200"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          Yenile
        </button>
      </div>

      <div className="bg-slate-900/80 border border-slate-800 rounded-2xl overflow-hidden">
        {loading && logs.length === 0 ? (
          <div className="p-8 flex justify-center text-slate-400">
            <Loader2 className="w-6 h-6 animate-spin" />
          </div>
        ) : logs.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-400">Henüz kayıtlı bir LLM veya tarama logu yok.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-950/90 text-slate-400 uppercase border-b border-slate-800">
                <tr>
                  <th className="px-4 py-3">Aşama</th>
                  <th className="px-4 py-3">Sağlayıcı / Model</th>
                  <th className="px-4 py-3">Gecikme</th>
                  <th className="px-4 py-3">Durum</th>
                  <th className="px-4 py-3">Detay</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {logs.map((log) => (
                  <tr key={log.id} className="hover:bg-slate-800/30">
                    <td className="px-4 py-2.5 font-mono text-indigo-300">{log.stage}</td>
                    <td className="px-4 py-2.5 font-mono text-slate-200">
                      {log.provider_used || "-"}
                      {log.model_used ? <span className="text-slate-500"> / {log.model_used}</span> : null}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-slate-300">
                      {log.latency_ms > 0 ? `${log.latency_ms} ms` : "-"}
                    </td>
                    <td className="px-4 py-2.5">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                          log.status === "success"
                            ? "bg-emerald-500/15 text-emerald-300"
                            : log.status === "fallback"
                              ? "bg-amber-500/20 text-amber-300"
                              : "bg-rose-500/20 text-rose-300"
                        }`}
                      >
                        {log.status}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-slate-300 max-w-md truncate" title={log.detail}>
                      {log.detail}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
