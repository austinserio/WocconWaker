import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  api,
  CatawbaGrammarDraft,
  CatawbaGrammarStats,
  ComparativeLink,
  ComparativeLinkDecision,
  ComparativeLinkStats,
  ComparativeLinkType,
  PendingCatawba,
  PendingCatawbaStats,
  PendingLexicon,
  PendingRule,
  SameWordCheck,
  SameWordConfidence,
} from "../api";
import { BaseWordPicker } from "../components/BaseWordPicker";
import { CatawbaReviewCard } from "../components/CatawbaReviewCard";
import { LexiconDuplicateCompare, RuleDuplicateCompare } from "../components/DuplicateCompare";
import { LexiconBadges } from "../components/LexiconBadges";
import { PendingLexiconForm } from "../components/PendingLexiconForm";
import { PronunciationGuide } from "../components/PronunciationGuide";
import { PendingRuleForm } from "../components/PendingRuleForm";
import { SourceCitation } from "../components/SourceCitation";
import { RuleBadges } from "../components/RuleBadges";
import { PageHeader, PillTabs } from "../components/ui";
import { LexiconTaxonomy } from "../lexiconTaxonomy";
import { Taxonomy } from "../taxonomy";

type Tab = "lexicon" | "rules" | "catawba" | "comparative_links" | "comparative_grammar";

const TABS = [
  { id: "rules" as const, label: "Rules" },
  { id: "lexicon" as const, label: "Woccon lexicon" },
  { id: "catawba" as const, label: "Catawba lexicon" },
  { id: "comparative_links" as const, label: "Comparative Links" },
  { id: "comparative_grammar" as const, label: "Comparative linguistics" },
];

const LINK_TYPE_LABELS: Record<ComparativeLinkType, string> = {
  new_cognate: "New cognate",
  seed_gap: "Seed gap",
  scholar_conflict: "Scholar conflict",
  crosscheck: "Crosscheck",
};

type LinkFilter = "all" | ComparativeLinkType | "open";

const SAME_WORD_STYLES: Record<
  SameWordConfidence,
  { panel: string; badge: string; label: string }
> = {
  high: {
    panel: "border-emerald-500/30 bg-emerald-500/5",
    badge: "border-emerald-500/30 text-emerald-200",
    label: "Likely same word",
  },
  medium: {
    panel: "border-amber-500/30 bg-amber-500/5",
    badge: "border-amber-500/30 text-amber-200",
    label: "Verify forms",
  },
  low: {
    panel: "border-amber-500/40 bg-amber-500/10",
    badge: "border-amber-500/40 text-amber-100",
    label: "Verify carefully",
  },
  risky: {
    panel: "border-red-500/30 bg-red-500/5",
    badge: "border-red-500/30 text-red-200",
    label: "Gloss collision risk",
  },
};

function needsSameWordConfirm(check?: SameWordCheck | null): boolean {
  return check?.same_word_confidence === "risky" || check?.same_word_confidence === "low";
}

function SameWordReviewPanel({
  check,
  acknowledged,
  onAckChange,
  showAck,
}: {
  check: SameWordCheck;
  acknowledged: boolean;
  onAckChange: (value: boolean) => void;
  showAck: boolean;
}) {
  const style = SAME_WORD_STYLES[check.same_word_confidence];
  return (
    <div className={`mt-3 rounded-lg border p-3 ${style.panel}`}>
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <span className="text-xs font-semibold text-white uppercase tracking-wide">Same word?</span>
        <span className={`badge ${style.badge}`}>{style.label}</span>
        <span className="text-xs text-render-muted">
          Form similarity: {(check.form_similarity * 100).toFixed(0)}%
          {check.comparison ? ` (${check.comparison.replace(/_/g, " ")})` : ""}
        </span>
      </div>
      <div className="flex flex-wrap gap-2 mb-2">
        {check.prefix_warning?.detected && (
          <span className="badge-warn text-[10px]">Prefix mismatch</span>
        )}
        {check.pos_warning?.detected && (
          <span className="badge border border-red-500/30 text-red-200 text-[10px]">POS clash</span>
        )}
        {check.gloss_only_risk && (
          <span className="badge border border-red-500/30 text-red-200 text-[10px]">
            Gloss-only collision
          </span>
        )}
        {check.same_word_confidence === "medium" && (
          <span className="badge-warn text-[10px]">Tentative match</span>
        )}
      </div>
      {check.source_gloss && (
        <p className="text-xs text-render-muted">
          Source gloss: <span className="text-render-text">{check.source_gloss}</span>
        </p>
      )}
      {check.source_excerpt && (
        <p className="text-xs text-render-subtle mt-1 italic line-clamp-2">{check.source_excerpt}</p>
      )}
      <p className="text-xs text-render-text mt-2">{check.review_prompt}</p>
      {showAck && needsSameWordConfirm(check) && (
        <label className="flex items-start gap-2 mt-3 cursor-pointer group">
          <input
            type="checkbox"
            checked={acknowledged}
            onChange={(e) => onAckChange(e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-render-border bg-render-surface accent-white"
          />
          <span className="text-xs text-render-muted group-hover:text-render-text transition-colors">
            I confirm these are the same word, not just the same English gloss
          </span>
        </label>
      )}
    </div>
  );
}

export default function Pending() {
  const [tab, setTab] = useState<Tab>("rules");
  const [lexicon, setLexicon] = useState<PendingLexicon[]>([]);
  const [lexTaxonomy, setLexTaxonomy] = useState<LexiconTaxonomy | null>(null);
  const [rules, setRules] = useState<PendingRule[]>([]);
  const [catawba, setCatawba] = useState<PendingCatawba[]>([]);
  const [catawbaStats, setCatawbaStats] = useState<PendingCatawbaStats | null>(null);
  const [catawbaDocFilter, setCatawbaDocFilter] = useState("");
  const [comparativeLinks, setComparativeLinks] = useState<ComparativeLink[]>([]);
  const [comparativeStats, setComparativeStats] = useState<ComparativeLinkStats | null>(null);
  const [grammarDrafts, setGrammarDrafts] = useState<CatawbaGrammarDraft[]>([]);
  const [grammarStats, setGrammarStats] = useState<CatawbaGrammarStats | null>(null);
  const [linkFilter, setLinkFilter] = useState<LinkFilter>("all");
  const [linkNoteId, setLinkNoteId] = useState<string | null>(null);
  const [linkNotes, setLinkNotes] = useState<Record<string, string>>({});
  const [sameWordAck, setSameWordAck] = useState<Record<string, boolean>>({});
  const [dupOnly, setDupOnly] = useState(false);
  const [unmatchedOnly, setUnmatchedOnly] = useState(false);
  const [linkLexiconId, setLinkLexiconId] = useState<string | null>(null);
  const [compareLexiconId, setCompareLexiconId] = useState<string | null>(null);
  const [compareRuleId, setCompareRuleId] = useState<string | null>(null);
  const [taxonomy, setTaxonomy] = useState<Taxonomy | null>(null);
  const [editLexiconId, setEditLexiconId] = useState<string | null>(null);
  const [editRuleId, setEditRuleId] = useState<string | null>(null);
  const [showAddLexicon, setShowAddLexicon] = useState(false);
  const [showAddRule, setShowAddRule] = useState(false);

  useEffect(() => {
    api<Taxonomy>("/rules/taxonomy").then(setTaxonomy);
    api<LexiconTaxonomy>("/lexicon/taxonomy").then(setLexTaxonomy);
  }, []);

  const load = () => {
    const params = new URLSearchParams({ status: "pending" });
    if (dupOnly) params.set("duplicate_only", "true");
    if (unmatchedOnly) params.set("unmatched_only", "true");
    api<PendingLexicon[]>(`/pending/lexicon?${params}`).then(setLexicon);
    api<PendingRule[]>(`/pending/rules?${params}`).then(setRules);
    const catawbaParams = new URLSearchParams({ status: "pending" });
    if (catawbaDocFilter) catawbaParams.set("document_id", catawbaDocFilter);
    api<PendingCatawba[]>(`/pending/catawba?${catawbaParams}`).then(setCatawba);
    api<PendingCatawbaStats>("/pending/catawba/stats").then(setCatawbaStats);
    const linkParams = new URLSearchParams();
    if (linkFilter === "open") {
      linkParams.set("status", "open");
    } else if (linkFilter !== "all") {
      linkParams.set("type", linkFilter);
    }
    const linkQuery = linkParams.toString();
    api<ComparativeLink[]>(`/pending/comparative-links${linkQuery ? `?${linkQuery}` : ""}`).then(
      setComparativeLinks
    );
    api<ComparativeLinkStats>("/pending/comparative-links/stats").then(setComparativeStats);
    api<CatawbaGrammarDraft[]>("/pending/catawba-grammar?status=pending").then(setGrammarDrafts);
    api<CatawbaGrammarStats>("/pending/catawba-grammar/stats").then(setGrammarStats);
  };

  useEffect(() => {
    load();
  }, [dupOnly, unmatchedOnly, tab, catawbaDocFilter, linkFilter]);

  const setStatus = async (type: Tab, id: string, status: string) => {
    const path =
      type === "catawba"
        ? `/pending/catawba/${id}`
        : type === "lexicon"
          ? `/pending/lexicon/${id}`
          : `/pending/rules/${id}`;
    await api(path, { method: "PATCH", body: JSON.stringify({ status }) });
    setEditLexiconId(null);
    setEditRuleId(null);
    load();
  };

  const bulk = async (type: Tab, status: string) => {
    const ids =
      type === "catawba"
        ? catawba.map((r) => r.id)
        : type === "lexicon"
          ? lexicon.map((r) => r.id)
          : rules.map((r) => r.id);
    const bulkPath = type === "catawba" ? "/pending/catawba/bulk" : `/pending/${type}/bulk`;
    await api(bulkPath, {
      method: "POST",
      body: JSON.stringify({ ids, status }),
    });
    load();
  };

  const onLexiconSaved = () => {
    setShowAddLexicon(false);
    setEditLexiconId(null);
    load();
  };

  const onRuleSaved = () => {
    setShowAddRule(false);
    setEditRuleId(null);
    load();
  };

  const linkToBase = async (pendingId: string, baseEntryId: string) => {
    await api(`/pending/lexicon/${pendingId}/link-base`, {
      method: "POST",
      body: JSON.stringify({ base_entry_id: baseEntryId }),
    });
    setLinkLexiconId(null);
    load();
  };

  const promoteToBase = async (pendingId: string) => {
    await api(`/pending/lexicon/${pendingId}/promote-base`, { method: "POST" });
    load();
  };

  const setLinkDecision = async (
    itemKey: string,
    decision: ComparativeLinkDecision,
    reviewerNote?: string,
    sameWordConfirmed?: boolean
  ) => {
    await api(`/pending/comparative-links/${encodeURIComponent(itemKey)}`, {
      method: "PATCH",
      body: JSON.stringify({
        decision,
        reviewer_note: reviewerNote || undefined,
        same_word_confirmed: sameWordConfirmed || undefined,
      }),
    });
    setLinkNoteId(null);
    setSameWordAck((prev) => {
      const next = { ...prev };
      delete next[itemKey];
      return next;
    });
    load();
  };

  const tabOptions = TABS.map((t) => ({
    ...t,
    label: `${t.label} (${
      t.id === "rules"
        ? rules.length
        : t.id === "catawba"
          ? catawba.length
          : t.id === "comparative_links"
            ? comparativeStats?.open ?? comparativeLinks.length
            : t.id === "comparative_grammar"
              ? grammarStats?.pending ?? grammarDrafts.length
              : lexicon.length
    })`,
  }));

  return (
    <div>
      <PageHeader
        title="Pending review"
        subtitle="Add, edit, approve, or reject Woccon lexicon, rules, Catawba vocabulary, and cognate link candidates."
      />

      <div className="flex flex-wrap gap-6 mb-6">
        {tab !== "catawba" && tab !== "comparative_links" && tab !== "comparative_grammar" && (
          <>
            <label className="flex items-center gap-3 cursor-pointer group">
          <input
            type="checkbox"
            checked={dupOnly}
            onChange={(e) => {
              setDupOnly(e.target.checked);
              if (e.target.checked) setUnmatchedOnly(false);
            }}
            className="h-4 w-4 rounded border-render-border bg-render-surface accent-white"
          />
          <span className="text-sm text-render-muted group-hover:text-render-text transition-colors">
            Show possible duplicates only
          </span>
        </label>
        <label className="flex items-center gap-3 cursor-pointer group">
          <input
            type="checkbox"
            checked={unmatchedOnly}
            onChange={(e) => {
              setUnmatchedOnly(e.target.checked);
              if (e.target.checked) setDupOnly(false);
            }}
            className="h-4 w-4 rounded border-render-border bg-render-surface accent-white"
          />
          <span className="text-sm text-render-muted group-hover:text-render-text transition-colors">
            Show unmatched to base vocabulary only
          </span>
        </label>
          </>
        )}
      </div>

      <div className="mb-6">
        <PillTabs options={tabOptions} value={tab} onChange={setTab} />
      </div>

      {tab === "rules" && (
        <>
          <div className="flex flex-wrap gap-2 mb-4">
            <button
              type="button"
              onClick={() => {
                setShowAddRule(true);
                setEditRuleId(null);
              }}
              className="btn-secondary text-xs"
            >
              Add rule
            </button>
            <button type="button" onClick={() => bulk("rules", "approved")} className="btn-primary">
              Approve all
            </button>
            <button type="button" onClick={() => bulk("rules", "rejected")} className="btn-danger">
              Reject all
            </button>
          </div>
          {showAddRule && taxonomy && (
            <div className="mb-4">
              <PendingRuleForm taxonomy={taxonomy} onSaved={onRuleSaved} onCancel={() => setShowAddRule(false)} />
            </div>
          )}
          <ul className="space-y-2">
            {rules.map((r) => (
              <li key={r.id} className="panel-card p-4">
                {editRuleId === r.id && taxonomy ? (
                  <PendingRuleForm
                    entry={r}
                    taxonomy={taxonomy}
                    onSaved={onRuleSaved}
                    onCancel={() => setEditRuleId(null)}
                  />
                ) : (
                  <>
                    <div className="flex flex-wrap items-center gap-2 mb-2">
                      <span className="text-[10px] uppercase tracking-wider text-render-subtle font-medium">
                        {r.category}
                      </span>
                      {r.status === "modified" && (
                        <span className="badge border border-amber-500/30 text-amber-200">Modified</span>
                      )}
                      {r.duplicate_of_id && (
                        <span className="badge-warn">
                          Duplicate {(r.duplicate_score ?? 0).toFixed(2)}
                        </span>
                      )}
                    </div>
                    <p className="text-sm text-render-text leading-relaxed">{r.content}</p>
                    <SourceCitation citation={r.citation} />
                    {taxonomy && (
                      <RuleBadges
                        taxonomy={taxonomy}
                        grammar_domain={r.grammar_domain}
                        pos_tag={r.pos_tag}
                        construction_type={r.construction_type}
                        grammar_lineage={r.grammar_lineage}
                      />
                    )}
                    {r.duplicate_of_id && (
                      <div className="mt-3">
                        <button
                          type="button"
                          onClick={() =>
                            setCompareRuleId(compareRuleId === r.id ? null : r.id)
                          }
                          className="btn-secondary text-xs"
                        >
                          {compareRuleId === r.id ? "Hide comparison" : "Compare duplicate"}
                        </button>
                      </div>
                    )}
                    {compareRuleId === r.id && (
                      <RuleDuplicateCompare
                        entry={r}
                        duplicateMatch={r.duplicate_match}
                        duplicateScore={r.duplicate_score}
                        taxonomy={taxonomy}
                        onClose={() => setCompareRuleId(null)}
                      />
                    )}
                    <div className="flex gap-2 mt-4">
                      <button
                        type="button"
                        onClick={() => {
                          setEditRuleId(r.id);
                          setShowAddRule(false);
                        }}
                        className="btn-secondary text-xs"
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        onClick={() => setStatus("rules", r.id, "approved")}
                        className="btn-success"
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        onClick={() => setStatus("rules", r.id, "rejected")}
                        className="btn-danger"
                      >
                        Reject
                      </button>
                    </div>
                  </>
                )}
              </li>
            ))}
          </ul>
        </>
      )}

      {tab === "lexicon" && (
        <>
          <div className="flex flex-wrap gap-2 mb-4">
            <button
              type="button"
              onClick={() => {
                setShowAddLexicon(true);
                setEditLexiconId(null);
              }}
              className="btn-secondary text-xs"
            >
              Add lexicon entry
            </button>
            <button type="button" onClick={() => bulk("lexicon", "approved")} className="btn-primary">
              Approve all
            </button>
          </div>
          {showAddLexicon && lexTaxonomy && (
            <div className="mb-4">
              <PendingLexiconForm
                taxonomy={lexTaxonomy}
                onSaved={onLexiconSaved}
                onCancel={() => setShowAddLexicon(false)}
              />
            </div>
          )}
          <ul className="space-y-2">
            {lexicon.map((r) => (
              <li key={r.id} className="panel-card p-4">
                {editLexiconId === r.id && lexTaxonomy ? (
                  <PendingLexiconForm
                    entry={r}
                    taxonomy={lexTaxonomy}
                    onSaved={onLexiconSaved}
                    onCancel={() => setEditLexiconId(null)}
                  />
                ) : (
                  <>
                    <p className="text-sm text-render-text">
                      <span className="font-semibold text-white">{r.woccon}</span>
                      <span className="text-render-muted"> — {r.english}</span>
                      {r.pos && (
                        <span className="text-render-subtle text-xs ml-1">({r.pos})</span>
                      )}
                    </p>
                    {r.pronunciation && (
                      <PronunciationGuide
                        pronunciation={r.pronunciation}
                        pronunciationAudioUrl={r.pronunciation_audio_url}
                      />
                    )}
                    {lexTaxonomy && (
                      <LexiconBadges
                        taxonomy={lexTaxonomy}
                        teaching_unit={r.teaching_unit}
                        word_class={r.word_class}
                        lesson_band={r.lesson_band}
                      />
                    )}
                    <SourceCitation citation={r.citation} />
                    {r.status === "modified" && (
                      <span className="badge border border-amber-500/30 text-amber-200 mt-2 inline-flex">
                        Modified
                      </span>
                    )}
                    {r.base_match && (
                      <span className="badge border border-emerald-500/30 text-emerald-200 mt-2 inline-flex text-xs">
                        → matches {r.base_match.woccon} ({r.base_match.english})
                        {r.base_match_score != null
                          ? ` · ${(r.base_match_score * 100).toFixed(0)}%`
                          : ""}
                      </span>
                    )}
                    {r.match_status === "unmatched" && (
                      <span className="badge-warn mt-2 inline-flex">Unmatched to base vocab</span>
                    )}
                    {r.duplicate_of_id && (
                      <span className="badge-warn mt-2 inline-flex">
                        Possible duplicate
                        {r.duplicate_score != null
                          ? ` (${(r.duplicate_score * 100).toFixed(0)}%)`
                          : ""}
                      </span>
                    )}
                    {r.duplicate_of_id && (
                      <div className="mt-3">
                        <button
                          type="button"
                          onClick={() =>
                            setCompareLexiconId(compareLexiconId === r.id ? null : r.id)
                          }
                          className="btn-secondary text-xs"
                        >
                          {compareLexiconId === r.id ? "Hide comparison" : "Compare duplicate"}
                        </button>
                      </div>
                    )}
                    {compareLexiconId === r.id && (
                      <LexiconDuplicateCompare
                        entry={r}
                        duplicateMatch={r.duplicate_match}
                        duplicateScore={r.duplicate_score}
                        taxonomy={lexTaxonomy}
                        onClose={() => setCompareLexiconId(null)}
                      />
                    )}
                    {r.match_status === "unmatched" && (
                      <div className="flex flex-wrap gap-2 mt-3">
                        <button
                          type="button"
                          onClick={() => setLinkLexiconId(linkLexiconId === r.id ? null : r.id)}
                          className="btn-secondary text-xs"
                        >
                          Link to existing word
                        </button>
                        <button
                          type="button"
                          onClick={() => promoteToBase(r.id)}
                          className="btn-primary text-xs"
                        >
                          Add to vocabulary
                        </button>
                      </div>
                    )}
                    {linkLexiconId === r.id && (
                      <BaseWordPicker
                        onSelect={(entry) => linkToBase(r.id, entry.id)}
                        onCancel={() => setLinkLexiconId(null)}
                      />
                    )}
                    <div className="flex gap-2 mt-4">
                      <button
                        type="button"
                        onClick={() => {
                          setEditLexiconId(r.id);
                          setShowAddLexicon(false);
                        }}
                        className="btn-secondary text-xs"
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        onClick={() => setStatus("lexicon", r.id, "approved")}
                        className="btn-success"
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        onClick={() => setStatus("lexicon", r.id, "rejected")}
                        className="btn-danger"
                      >
                        Reject
                      </button>
                    </div>
                  </>
                )}
              </li>
            ))}
          </ul>
        </>
      )}

      {tab === "catawba" && (
        <>
          <div className="panel-card p-4 mb-4 border-amber-500/20 bg-amber-500/5">
            <p className="text-sm text-render-text">
              Catawba comparative vocabulary from staged ingest files. These entries support
              cognate reconstruction only — they never enter the Woccon dictionary or Commit flow.
            </p>
            {catawbaStats && (
              <p className="text-xs text-render-muted mt-2">
                {catawbaStats.total_pending} pending across {catawbaStats.sources.length} sources
                {catawbaStats.link_review?.total != null &&
                  ` · ${catawbaStats.link_review.total} items in cognate link review queue`}
              </p>
            )}
            <div className="flex flex-wrap gap-2 mt-3">
              <Link to="/library" className="btn-secondary text-xs py-1.5 px-3">
                View sources in Library
              </Link>
              <Link to="/comparative" className="btn-secondary text-xs py-1.5 px-3">
                Comparative data
              </Link>
            </div>
          </div>

          <div className="flex flex-wrap gap-3 mb-4 items-end">
            <label className="text-sm text-render-muted">
              Source
              <select
                className="input-field text-sm ml-2 min-w-[220px]"
                value={catawbaDocFilter}
                onChange={(e) => setCatawbaDocFilter(e.target.value)}
              >
                <option value="">All Catawba sources</option>
                {(catawbaStats?.sources ?? []).map((s) => (
                  <option key={s.document_id} value={s.document_id}>
                    {s.title} ({s.pending_count} pending / {s.staging_vocabulary} staged)
                  </option>
                ))}
              </select>
            </label>
            <button type="button" onClick={() => bulk("catawba", "approved")} className="btn-primary">
              Approve all shown
            </button>
            <button type="button" onClick={() => bulk("catawba", "rejected")} className="btn-danger">
              Reject all shown
            </button>
          </div>

          <ul className="space-y-2">
            {catawba.map((r) => (
              <CatawbaReviewCard
                key={r.id}
                row={r}
                onStatus={(id, status) => setStatus("catawba", id, status)}
                onChanged={(u) => setCatawba((rows) => rows.map((x) => (x.id === u.id ? u : x)))}
              />
            ))}
          </ul>
        </>
      )}

      {tab === "comparative_links" && (
        <>
          <div className="panel-card p-4 mb-4 border-violet-500/20 bg-violet-500/5">
            <p className="text-sm text-render-text">
              Review proposed Woccon–Catawba cognate links from the linker queue. Use the{" "}
              <strong className="font-medium text-white">Same word?</strong> panel on each card to
              confirm the forms are cognates—not just English gloss matches—before approving.{" "}
              <strong className="font-medium text-white">Approve</strong> or{" "}
              <strong className="font-medium text-white">Alias</strong> commits immediately to the
              cognate seed; Reject records only and leaves the seed unchanged.
            </p>
            {comparativeStats && (
              <p className="text-xs text-render-muted mt-2">
                {comparativeStats.open} open · {comparativeStats.resolved} resolved · seed pool{" "}
                {comparativeStats.seed_pool_size ?? "—"} rows ·{" "}
                {comparativeStats.by_type?.new_cognate?.total ?? 0} new cognates ·{" "}
                {comparativeStats.by_type?.seed_gap?.total ?? 0} seed gaps ·{" "}
                {comparativeStats.by_type?.scholar_conflict?.total ?? 0} scholar conflicts
                {(comparativeStats.by_type?.crosscheck?.total ?? 0) > 0 &&
                  ` · ${comparativeStats.by_type.crosscheck.total} crosschecks`}
                {comparativeStats.same_word && (
                  <>
                    {" "}
                    · same-word: {comparativeStats.same_word.high ?? 0} likely ·{" "}
                    {comparativeStats.same_word.medium ?? 0} verify ·{" "}
                    {(comparativeStats.same_word.low ?? 0) + (comparativeStats.same_word.risky ?? 0)}{" "}
                    need careful review
                  </>
                )}
              </p>
            )}
            {comparativeStats?.instructions && (
              <p className="text-xs text-render-subtle mt-2 italic">{comparativeStats.instructions}</p>
            )}
          </div>

          <div className="flex flex-wrap gap-2 mb-4">
            {(
              [
                ["all", "All"],
                ["new_cognate", "New cognates"],
                ["seed_gap", "Seed gaps"],
                ["scholar_conflict", "Scholar conflicts"],
                ["open", "Open only"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setLinkFilter(id)}
                className={
                  linkFilter === id
                    ? "btn-primary text-xs py-1.5 px-3"
                    : "btn-secondary text-xs py-1.5 px-3"
                }
              >
                {label}
              </button>
            ))}
          </div>

          <ul className="space-y-2">
            {comparativeLinks.map((item) => {
              const resolved = item.status === "resolved";
              const check = item.same_word_check;
              const ackRequired = needsSameWordConfirm(check);
              const acked = sameWordAck[item.item_key] ?? false;
              const approveBlocked = ackRequired && !acked;
              const wocconDisplay =
                item.woccon_reconstituted && item.lawson_form
                  ? `${item.woccon_reconstituted} (Lawson: ${item.lawson_form})`
                  : item.woccon;
              return (
                <li key={item.item_key} className="panel-card p-4">
                  <div className="flex flex-wrap items-center gap-2 mb-2">
                    <span className="badge border border-violet-500/30 text-violet-200">
                      {LINK_TYPE_LABELS[item.item_type]}
                    </span>
                    {item.confidence && (
                      <span className="text-[10px] uppercase tracking-wider text-render-subtle">
                        {item.confidence}
                      </span>
                    )}
                    {item.recommended_action && (
                      <span className="badge border border-sky-500/30 text-sky-200 text-[10px]">
                        suggest: {item.recommended_action}
                      </span>
                    )}
                    {resolved && item.decision && (
                      <span className="badge border border-emerald-500/30 text-emerald-200">
                        {item.decision}
                      </span>
                    )}
                  </div>
                  <p className="text-sm text-render-text">
                    <span className="font-semibold text-white">{item.gloss}</span>
                  </p>
                  {wocconDisplay && (
                    <p className="text-xs text-render-muted mt-1">
                      Woccon: <span className="text-render-text">{wocconDisplay}</span>
                      {item.woccon_pos && (
                        <span className="text-render-subtle"> · POS {item.woccon_pos}</span>
                      )}
                    </p>
                  )}
                  {item.rudes_catawba && (
                    <p className="text-xs text-render-muted mt-1">
                      Rudes Catawba:{" "}
                      <span className="text-amber-100">{item.rudes_catawba}</span>
                    </p>
                  )}
                  {item.staging_catawba && (
                    <p className="text-xs text-render-muted mt-1">
                      Staging candidate:{" "}
                      <span className="text-amber-100">{item.staging_catawba}</span>
                      {item.catawba_pos && (
                        <span className="text-render-subtle"> · POS {item.catawba_pos}</span>
                      )}
                      {item.source && (
                        <span className="text-render-subtle"> · {item.source}</span>
                      )}
                    </p>
                  )}
                  <p className="text-xs text-render-subtle mt-2">
                    Linker form similarity:{" "}
                    {item.form_similarity != null
                      ? `${(item.form_similarity * 100).toFixed(0)}%`
                      : "—"}
                    {item.match_kind && ` · ${item.match_kind}`}
                    {item.action && ` · ${item.action.replace(/_/g, " ")}`}
                  </p>
                  {check && (
                    <SameWordReviewPanel
                      check={check}
                      acknowledged={acked}
                      onAckChange={(value) =>
                        setSameWordAck((prev) => ({ ...prev, [item.item_key]: value }))
                      }
                      showAck={!resolved}
                    />
                  )}
                  {item.reviewer_note && (
                    <p className="text-xs text-render-muted mt-2 italic">{item.reviewer_note}</p>
                  )}
                  {!resolved && (
                    <>
                      {linkNoteId === item.item_key && (
                        <textarea
                          className="input-field text-xs w-full mt-3 min-h-[60px]"
                          placeholder="Optional reviewer note"
                          value={linkNotes[item.item_key] ?? ""}
                          onChange={(e) =>
                            setLinkNotes((prev) => ({ ...prev, [item.item_key]: e.target.value }))
                          }
                        />
                      )}
                      <div className="flex flex-wrap gap-2 mt-4">
                        <button
                          type="button"
                          disabled={approveBlocked}
                          onClick={() =>
                            setLinkDecision(
                              item.item_key,
                              "approved",
                              linkNotes[item.item_key],
                              ackRequired ? acked : undefined
                            )
                          }
                          className="btn-success disabled:opacity-40 disabled:cursor-not-allowed"
                          title={
                            approveBlocked
                              ? "Confirm Same word? before approving"
                              : undefined
                          }
                        >
                          Approve (commits to seed)
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setLinkDecision(
                              item.item_key,
                              "rejected",
                              linkNotes[item.item_key]
                            )
                          }
                          className="btn-danger"
                        >
                          Reject
                        </button>
                        <button
                          type="button"
                          disabled={approveBlocked}
                          onClick={() =>
                            setLinkDecision(
                              item.item_key,
                              "alias",
                              linkNotes[item.item_key],
                              ackRequired ? acked : undefined
                            )
                          }
                          className="btn-secondary text-xs disabled:opacity-40 disabled:cursor-not-allowed"
                          title={
                            approveBlocked
                              ? "Confirm Same word? before aliasing"
                              : undefined
                          }
                        >
                          Alias
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setLinkDecision(item.item_key, "unsure", linkNotes[item.item_key])
                          }
                          className="btn-secondary text-xs"
                        >
                          Unsure
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setLinkNoteId(linkNoteId === item.item_key ? null : item.item_key)
                          }
                          className="btn-secondary text-xs"
                        >
                          {linkNoteId === item.item_key ? "Hide note" : "Add note"}
                        </button>
                      </div>
                    </>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}

      {tab === "comparative_grammar" && (
        <>
          <div className="panel-card p-4 mb-4 border-violet-500/20 bg-violet-500/5">
            <p className="text-sm text-render-text">
              Review morpheme, compound, and sense drafts extracted from Catawba grammar notes.
              Approved rows feed the comparative linker only — they never enter Woccon Commit or
              teaching rules.
            </p>
            {grammarStats && (
              <p className="text-xs text-render-muted mt-2">
                {grammarStats.pending} pending · {grammarStats.approved_morphemes} morphemes ·{" "}
                {grammarStats.approved_compounds} compounds · {grammarStats.approved_senses} senses
              </p>
            )}
          </div>
          <ul className="space-y-2">
            {grammarDrafts.map((draft) => (
              <li key={draft.id} className="panel-card p-4">
                <div className="flex flex-wrap items-center gap-2 mb-2">
                  <span className="badge border border-violet-500/30 text-violet-200">
                    {draft.draft_type}
                  </span>
                  <span className="text-[10px] uppercase tracking-wider text-render-subtle">
                    {draft.confidence}
                  </span>
                </div>
                {draft.source_path && (
                  <p className="text-xs text-render-subtle">{draft.source_path}</p>
                )}
                {draft.source_excerpt && (
                  <p className="text-xs text-render-muted mt-2 italic">{draft.source_excerpt}</p>
                )}
                <pre className="text-xs text-render-text mt-2 whitespace-pre-wrap font-mono bg-render-surface/50 p-2 rounded">
                  {JSON.stringify(draft.payload, null, 2)}
                </pre>
                <div className="flex flex-wrap gap-2 mt-4">
                  <button
                    type="button"
                    onClick={() =>
                      api(`/pending/catawba-grammar/${draft.id}`, {
                        method: "PATCH",
                        body: JSON.stringify({ decision: "approved" }),
                      }).then(load)
                    }
                    className="btn-success"
                  >
                    Approve
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      api(`/pending/catawba-grammar/${draft.id}`, {
                        method: "PATCH",
                        body: JSON.stringify({ decision: "rejected" }),
                      }).then(load)
                    }
                    className="btn-danger"
                  >
                    Reject
                  </button>
                </div>
              </li>
            ))}
            {grammarDrafts.length === 0 && (
              <li className="text-sm text-render-muted panel-card p-4">
                No pending grammar drafts. Run{" "}
                <code className="text-xs">scripts/extract_catawba_grammar.py</code> to populate.
              </li>
            )}
          </ul>
        </>
      )}
    </div>
  );
}
