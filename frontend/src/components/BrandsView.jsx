import { useEffect, useState } from "react";
import { Store, Globe2, CheckCircle2, Headphones, Sparkles } from "lucide-react";
import { api } from "../api";
import { LANG_LABELS, OUTCOME_META } from "../utils/formatters";

export default function BrandsView() {
  const [brands, setBrands] = useState({});
  const [brandScope, setBrandScope] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api
      .getBrands()
      .then((res) => {
        setBrands(res.brands || {});
        setBrandScope(res.brand_scope || null);
      })
      .catch(console.error)
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        {[...Array(6)].map((_, i) => (
          <div key={i} className="h-44 animate-pulse rounded-2xl border border-slate-200 bg-white" />
        ))}
      </div>
    );
  }

  const entries = Object.entries(brands);

  return (
    <div className="space-y-5">
      <div className="rounded-2xl border border-slate-200 bg-white px-5 py-4 shadow-2xs flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-bold text-slate-900">
            Configured Brand Policies ({entries.length})
          </h2>
          <p className="text-xs text-slate-500">
            Per-brand conversational tone, supported Indian languages, and approved TMS write-back actions.
          </p>
        </div>
        {brandScope && (
          <span className="rounded-full bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-800 ring-1 ring-amber-200">
            Showing scoped policy: {brandScope}
          </span>
        )}
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {entries.map(([name, cfg]) => (
          <div
            key={name}
            className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs space-y-4 hover:border-indigo-200 transition"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
                  <Store className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    {name === "default" ? "Default Fallback Policy" : name}
                  </h3>
                  <div className="flex items-center gap-1 text-xs text-slate-500">
                    <Headphones className="h-3 w-3" />
                    {cfg.support_contact || "Dellivery Support"}
                  </div>
                </div>
              </div>
              {name === "default" && (
                <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold uppercase text-slate-600">
                  Fallback
                </span>
              )}
            </div>

            <div className="rounded-xl bg-slate-50 p-3 text-xs text-slate-700 border border-slate-100">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">
                <Sparkles className="h-3 w-3 text-indigo-500" />
                Voice &amp; Tone
              </div>
              <span className="capitalize">{cfg.tone || "Polite, concise, helpful"}</span>
            </div>

            <div className="space-y-2">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                <Globe2 className="h-3 w-3" />
                Supported Languages
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(cfg.languages || []).map((lang) => (
                  <span
                    key={lang}
                    className="rounded-md bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-700 ring-1 ring-sky-200"
                  >
                    {LANG_LABELS[lang] || lang}
                  </span>
                ))}
              </div>
            </div>

            <div className="space-y-2">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                <CheckCircle2 className="h-3 w-3" />
                Allowed Actions
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(cfg.allowed_actions || []).map((act) => {
                  const meta = OUTCOME_META[act];
                  return (
                    <span
                      key={act}
                      className={`rounded-md px-2 py-0.5 text-[11px] font-medium ring-1 ${
                        meta?.badge || "bg-slate-100 text-slate-700 ring-slate-200"
                      }`}
                    >
                      {meta?.label || act}
                    </span>
                  );
                })}
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
