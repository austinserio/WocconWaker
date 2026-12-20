import { useState } from "react";
import { api, PendingCatawba } from "../api";
import { SourceCitation } from "./SourceCitation";
import { SourceStrip } from "./SourceStrip";

const VERIFICATION: Record<string, { label: string; cls: string }> = {
  verified: { label: "Matches page", cls: "bg-emerald-500/15 text-emerald-300 border-emerald-500/25" },
  variant_review: { label: "Pick the printed form", cls: "bg-amber-500/15 text-amber-200 border-amber-500/25" },
  needs_review_close_match: { label: "Close match — check", cls: "bg-amber-500/15 text-amber-200 border-amber-500/25" },
  needs_review_not_found: { label: "Not found on page", cls: "bg-red-500/15 text-red-300 border-red-500/25" },
  reviewed: { label: "Reviewed", cls: "bg-blue-500/15 text-blue-200 border-blue-500/25" },
};

/**
 * One Catawba entry for review: the printed page strip it was read from, the verified reading,
 * the previous OCR form, and controls to choose or type the form as printed.
 */
export function CatawbaReviewCard({
  row,
  onStatus,
  onChanged,
}: {
  row: PendingCatawba;
  onStatus: (id: string, status: string) => void;
  onChanged: (row: PendingCatawba) => void;
}) {
  const [draft, setDraft] = useState(row.catawba);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const v = row.verification_status ? VERIFICATION[row.verification_status] : null;
  const loc = row.source_image;
  const choices = [
    ...(loc?.variants ?? []).map((x) => x.form),
    ...(loc?.suggested ? [loc.suggested] : []),
  ].filter((f, i, a) => f && a.indexOf(f) === i);

  const saveForm = async (form: string) => {
    if (!form.trim() || form === row.catawba) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await api<PendingCatawba>(`/pending/catawba/${row.id}`, {
        method: "PATCH",
        body: JSON.stringify({ catawba: form.trim() }),
      });
      setDraft(updated.catawba);
      onChanged(updated);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <li className="panel-card p-4">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="font-semibold text-amber-100 text-base">{row.catawba}</span>
        <span className="text-sm text-render-muted">— {row.english}</span>
        {row.pos && <span className="text-render-subtle text-xs">({row.pos})</span>}
        {v && (
          <span className={`badge border text-[10px] uppercase tracking-wider ml-auto ${v.cls}`}>{v.label}</span>
        )}
      </div>

      {(row.catawba_prev && row.catawba_prev !== row.catawba) && (
        <dl className="mt-2 grid grid-cols-[auto,1fr] gap-x-3 gap-y-0.5 text-xs">
          <dt className="text-render-subtle">Page reading</dt>
          <dd className="text-render-text font-medium">{row.catawba}</dd>
          <dt className="text-render-subtle">Old OCR form</dt>
          <dd className="text-render-muted line-through decoration-red-400/60">{row.catawba_prev}</dd>
        </dl>
      )}
      {row.reviewer_notes && <p className="text-xs text-amber-200/80 mt-2">{row.reviewer_notes}</p>}
      {row.woccon_cited && (
        <p className="text-xs text-render-subtle mt-1">Woccon cited in source: {row.woccon_cited}</p>
      )}

      {loc ? (
        <SourceStrip rowId={row.id} location={loc} />
      ) : (
        <p className="text-xs text-render-subtle mt-3">No page image location recorded for this entry yet.</p>
      )}

      <div className="mt-3 space-y-2">
        {choices.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-render-subtle">Use the form printed here:</span>
            {choices.map((f) => (
              <button
                key={f}
                type="button"
                disabled={saving || f === row.catawba}
                onClick={() => saveForm(f)}
                className={`text-sm px-2.5 py-1 rounded-md border transition-colors ${
                  f === row.catawba
                    ? "border-emerald-500/40 text-emerald-200 bg-emerald-500/10 cursor-default"
                    : "border-render-border text-render-text hover:border-amber-400/50 hover:text-white"
                }`}
              >
                {f}
              </button>
            ))}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-xs text-render-subtle" htmlFor={`form-${row.id}`}>
            Form as printed
          </label>
          <input
            id={`form-${row.id}`}
            className="input-field text-sm flex-1 min-w-[180px]"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            spellCheck={false}
          />
          <button
            type="button"
            className="btn-secondary text-xs py-1.5 px-3"
            disabled={saving || !draft.trim() || draft === row.catawba}
            onClick={() => saveForm(draft)}
          >
            {saving ? "Saving…" : "Save form"}
          </button>
        </div>
        {error && <p className="text-xs text-red-400">{error}</p>}
      </div>

      <SourceCitation citation={row.citation} />
      {row.status === "modified" && (
        <span className="badge border border-amber-500/30 text-amber-200 mt-2 inline-flex">Modified</span>
      )}
      <div className="flex gap-2 mt-4">
        <button type="button" onClick={() => onStatus(row.id, "approved")} className="btn-success">
          Approve
        </button>
        <button type="button" onClick={() => onStatus(row.id, "rejected")} className="btn-danger">
          Reject
        </button>
      </div>
    </li>
  );
}
