import { useEffect, useRef, useState } from "react";
import { getToken, SourceImageLocation } from "../api";

const CONTEXT_LABELS = ["Strip", "More", "Most", "Whole page"];

/**
 * The page-image strip a Catawba entry was read from, cut from the source PDF by the API.
 * Loads only when scrolled into view (review lists are long).
 */
export function SourceStrip({ rowId, location }: { rowId: string; location: SourceImageLocation }) {
  const holder = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  const [context, setContext] = useState(location.strip == null ? 3 : 0);
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const el = holder.current;
    if (!el) return;
    const obs = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setVisible(true);
          obs.disconnect();
        }
      },
      { rootMargin: "300px" }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, []);

  useEffect(() => {
    if (!visible) return;
    let objectUrl: string | null = null;
    let cancelled = false;
    setLoading(true);
    setError(null);
    const token = getToken();
    fetch(`/api/pending/catawba/${rowId}/source-image?context=${context}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then(async (res) => {
        if (!res.ok) {
          const body = await res.json().catch(() => ({}));
          throw new Error(body?.detail || `Image unavailable (${res.status})`);
        }
        return res.blob();
      })
      .then((blob) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [visible, context, rowId]);

  const where =
    location.strip == null
      ? `page ${location.page}`
      : `page ${location.page}, strip ${location.strip + 1}${location.line != null ? `, line ${location.line + 1}` : ""}`;

  return (
    <div ref={holder} className="mt-3">
      <div className="flex items-center justify-between gap-2 mb-1">
        <span className="text-[11px] uppercase tracking-wider text-render-subtle">Printed source · {where}</span>
        {location.strip != null && (
          <div className="flex gap-1">
            {CONTEXT_LABELS.map((label, i) => (
              <button
                key={label}
                type="button"
                onClick={() => setContext(i)}
                className={`text-[11px] px-2 py-0.5 rounded border transition-colors ${
                  context === i
                    ? "border-amber-400/50 text-amber-100 bg-amber-500/10"
                    : "border-render-border text-render-muted hover:text-white"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="rounded-lg overflow-hidden border border-render-border bg-white min-h-[48px] flex items-center justify-center">
        {url && !error && (
          <img src={url} alt={`Source image, ${where}`} className={`w-full h-auto ${loading ? "opacity-60" : ""}`} />
        )}
        {!url && loading && <span className="text-xs text-neutral-500 py-4">Loading page image…</span>}
        {error && <span className="text-xs text-red-600 py-4 px-3">{error}</span>}
      </div>
    </div>
  );
}
