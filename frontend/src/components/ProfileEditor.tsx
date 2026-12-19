import { useEffect, useState } from "react";
import { CheckCircle2, Loader2, Save, UserCheck } from "lucide-react";
import { api } from "../api";

interface Props {
  onNotify: (msg: string, type?: "success" | "error") => void;
}

export function ProfileEditor({ onNotify }: Props) {
  const [rawJson, setRawJson] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [parseError, setParseError] = useState<string | null>(null);

  useEffect(() => {
    void (async () => {
      try {
        const data = await api.getProfile();
        setRawJson(JSON.stringify(data, null, 2));
      } catch (err) {
        onNotify(err instanceof Error ? err.message : "Master Profile yüklenemedi", "error");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const handleChange = (val: string) => {
    setRawJson(val);
    try {
      JSON.parse(val);
      setParseError(null);
    } catch (err) {
      setParseError(err instanceof Error ? err.message : "Geçersiz JSON");
    }
  };

  const handleSave = async () => {
    if (parseError) return;
    setSaving(true);
    try {
      const parsed = JSON.parse(rawJson) as Record<string, unknown>;
      const saved = await api.saveProfile(parsed);
      setRawJson(JSON.stringify(saved, null, 2));
      onNotify("Master Profile Pydantic doğrulamasından geçti ve kaydedildi.");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Kaydetme başarısız", "error");
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64 text-slate-400">
        <Loader2 className="w-6 h-6 animate-spin" />
      </div>
    );
  }

  return (
    <div className="max-w-5xl space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-3 bg-slate-900/80 border border-slate-800 rounded-2xl p-4">
        <div>
          <h2 className="text-base font-bold text-slate-100 flex items-center gap-2">
            <UserCheck className="w-5 h-5 text-emerald-400" />
            Master Profile (Single Source of Truth)
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            AI yalnızca burada yer alan gerçek deneyim, proje ve yetenekleri kullanarak halüsinasyonsuz CV üretir.
          </p>
        </div>
        <div className="flex items-center gap-3">
          {parseError ? (
            <span className="text-xs text-rose-400 font-mono">JSON Hatası: {parseError}</span>
          ) : (
            <span className="inline-flex items-center gap-1 text-xs text-emerald-400">
              <CheckCircle2 className="w-3.5 h-3.5" /> Geçerli JSON
            </span>
          )}
          <button
            onClick={() => void handleSave()}
            disabled={saving || Boolean(parseError)}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-sm font-medium text-white"
          >
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            Kaydet
          </button>
        </div>
      </div>

      <textarea
        value={rawJson}
        onChange={(e) => handleChange(e.target.value)}
        rows={28}
        spellCheck={false}
        className="w-full bg-slate-950 border border-slate-800 rounded-2xl p-4 text-xs font-mono text-slate-200 leading-relaxed focus:outline-none focus:border-indigo-500"
      />
    </div>
  );
}
