import os, json, re, logging, random
from collections import deque
from typing import Dict, List, Tuple, Optional, Any
from main import WocconT5
import requests

from llm_client import llm_chat
# Import the improved lesson managers
from lesson_manager import LessonManager
from grammar_lesson_manager import GrammarLessonManager

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s - %(levelname)s - %(message)s")
log = logging.getLogger("woccon_assistant")


# Words that say *how* something is asked, not *what*: they appear in nearly every chunk or
# question and must not decide which entries are retrieved ("what is the Woccon word for fox"
# should rank the fox entry, not every chunk containing "is", "the" and "woccon").
_QUERY_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "of", "for", "to", "in", "on", "and", "or",
    "what", "whats", "which", "who", "how", "do", "does", "did", "you", "your", "i", "me", "my",
    "we", "us", "it", "its", "s", "can", "could", "would", "please", "tell", "say", "said", "saying",
    "word", "words", "woccon", "language", "english", "translate", "translation", "mean", "means",
    "meaning", "called", "call", "know", "there", "this", "that", "with", "about", "from", "by",
    "as", "at", "give", "show", "find", "any", "some", "if", "have", "has", "had",
}
_GLOSS_MATCH_BONUS = 10.0
_COMMUNITY_TIEBREAK = 0.5   # community entries win ties; never makes an unrelated chunk relevant
_STRONG_MATCH_SCORE = 1.0
_IDF_CACHE: Dict[int, Tuple[int, Dict[str, float]]] = {}


def _words(text: str) -> List[str]:
    return re.findall(r"[a-z]+", text.lower())


def _idf(chunks: List[str]) -> Dict[str, float]:
    import math
    key = id(chunks)
    cached = _IDF_CACHE.get(key)
    if cached and cached[0] == len(chunks):
        return cached[1]
    df: Dict[str, int] = {}
    for chunk in chunks:
        for w in set(_words(chunk)):
            df[w] = df.get(w, 0) + 1
    n = max(len(chunks), 1)
    idf = {w: math.log(1 + n / c) for w, c in df.items()}
    _IDF_CACHE[key] = (len(chunks), idf)
    return idf


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith(("xes", "ches", "shes", "sses")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _gloss(chunk: str) -> Optional[str]:
    m = re.search(r"English:\s*([^|]+)", chunk)
    return m.group(1).strip().lower() if m else None


def rank_chunks(query: str, chunks: List[str]) -> List[Tuple[float, str]]:
    """Score chunks against a question, best first.

    Only content words count (see _QUERY_STOPWORDS), matched as whole words and weighted by
    rarity, so a rare word like "fox" outweighs common ones. A lexicon entry whose English gloss
    is exactly the asked-for word(s) gets a large bonus. If the question has no content words
    ("tell me about Woccon"), all its words are used instead.
    """
    tokens = set(_words(query))
    content = {t for t in tokens if t not in _QUERY_STOPWORDS} or tokens
    if not content:
        return [(0.0, c) for c in chunks]
    idf = _idf(chunks)
    default_idf = max(idf.values(), default=1.0)
    scored: List[Tuple[float, str]] = []
    for chunk in chunks:
        words = set(_words(chunk))
        score = 0.0
        for t in content:
            weight = idf.get(t, default_idf)
            if t in words:
                score += weight
            elif _stem(t) in {_stem(w) for w in words}:
                score += 0.5 * weight      # plural form (fox ~ foxes, tree ~ trees)
        if score > 0:
            gloss = _gloss(chunk)
            if gloss is not None:
                gloss_words = {_stem(w) for w in _words(gloss)} - _QUERY_STOPWORDS
                asked = {_stem(t) for t in content}
                overlap = len(gloss_words & asked)
                if overlap:
                    # Full bonus when the gloss is exactly what was asked; partial overlap less.
                    score += _GLOSS_MATCH_BONUS * overlap / max(len(gloss_words), len(asked))
            if "[Community]" in chunk:
                score += _COMMUNITY_TIEBREAK
        scored.append((score, chunk))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored


# --- Word lookups answered from the lexicon -------------------------------------------------

_WORD_REQUEST_PATTERNS = [
    re.compile(r"\b(?:word|term|name)\s+for\s+(.+)$"),
    re.compile(r"\bhow\s+(?:do|would|can|could|did|does)\s+(?:you|i|we|they|one|someone)\s+say\s+(.+)$"),
    re.compile(r"\b(?:translate|say)\s+(.+?)\s+(?:in|into|to)\s+woccon$"),
    re.compile(r"^(?:what(?:'s|s| is| was)\s+)(.+?)\s+in\s+woccon$"),
]
# Targets that are about the language rather than a word ("what are the suffixes in Woccon").
_NOT_A_WORD_TARGET = re.compile(
    r"\b(grammar|suffix|suffixes|prefix|prefixes|sound|sounds|phonem\w*|morphem\w*|structure|"
    r"verbs?|nouns?|plurals?|tenses?|sentences?|order|spelling|pronunciation|history|language)\b"
)


def extract_word_request(text: str) -> Optional[str]:
    """Return the English word or phrase asked about, or None if this isn't a word question."""
    t = text.lower().strip().strip("?!. ")
    t = t.replace("’", "'").replace("“", '"').replace("”", '"')
    for pat in _WORD_REQUEST_PATTERNS:
        m = pat.search(t)
        if not m:
            continue
        target = m.group(1)
        target = re.sub(r"\s+in\s+(?:the\s+)?woccon(?:\s+language)?$", "", target)
        target = re.sub(r"^(?:an?|the)\s+", "", target).strip(" '\"?!.")
        if not target or len(target.split()) > 4 or _NOT_A_WORD_TARGET.search(target):
            return None
        return target
    return None


def _letters(s: str) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


def _is_community(entry: Dict[str, Any]) -> bool:
    src = (entry.get("source") or "").lower()
    return bool(entry.get("source_url")) or src in ("community_drive", "vocab_base")


def find_lexicon_matches(asked: set, lexicon: List[Dict[str, Any]]) -> Tuple[List[Dict], List[Dict]]:
    """Entries whose English gloss is exactly the asked word(s), and entries that contain them.

    Community word lists come first (they outrank Lawson); spelling variants of the same form
    are collapsed.
    """
    exact, partial = [], []
    for e in lexicon:
        gloss = {_stem(w) for w in _words(e.get("english") or "")} - _QUERY_STOPWORDS
        if not gloss or not e.get("woccon"):
            continue
        if gloss == asked:
            exact.append(e)
        elif asked <= gloss:
            partial.append(e)

    def dedupe(entries):
        entries = sorted(entries, key=lambda e: (not _is_community(e), len(e.get("english") or "")))
        seen, out = set(), []
        for e in entries:
            k = _letters(e["woccon"])
            if k and k not in seen:
                seen.add(k)
                out.append(e)
        return out

    return dedupe(exact), dedupe(partial)


_FORM = r"[\"'“‘*]*([A-Za-z][A-Za-z\-·'’]*(?:[ ][A-Za-z][A-Za-z\-·'’]*){0,2}?)[\"'”’*]*"
_FORM_END = r"(?=\s*(?:[.,;:!?)(—]|$|\s(?:in|which|and|from|or|meaning|pronounced|according|but|for)\b))"
_CLAIM_PATTERNS = [
    # "the (Woccon) word for 'fox' is Yuh-weet"
    re.compile(r"\b(?:word|term)\s+for\s+[\"'“‘]?[^\"'”’.,;]{1,40}?[\"'”’]?\s+(?:is|was|would\s+be)\s+" + _FORM + _FORM_END, re.I),
    # "'fox' in Woccon is tauh-he"
    re.compile(r"\bin\s+woccon,?\s+(?:is|was)\s+" + _FORM + _FORM_END, re.I),
    # 'the Woccon word "tauh-he"' / 'Woccon is "tauh-he"'
    re.compile(r"\bwoccon\s+(?:(?:word|term)\s+|is\s+)[\"'“‘*]+([A-Za-z][A-Za-z\-·'’ ]{1,40}?)[\"'”’*]+", re.I),
    # "is called tauh-he in Woccon"
    re.compile(r"\b(?:called|is)\s+" + _FORM + r"\s+in\s+woccon\b", re.I),
]
_NOT_A_FORM = {"not", "unknown", "unclear", "uncertain", "undocumented", "missing", "none", "a", "an",
               "the", "no", "documented", "recorded", "attested", "unavailable", "lost"}


_REFUSAL = re.compile(
    r"\b(not (?:a )?(?:documented|recorded|attested|in the)|isn't (?:a )?(?:documented|in)|"
    r"no documented|don't have|do not have|undocumented|not found|couldn't find|could not find)\b", re.I)
_VOCAB_QUESTION = re.compile(r"\b(words?|vocabulary|vocab|say|called|names?|terms?|list)\b", re.I)
# A list item that presents an entry: "1. **Dápa** - (wild) animal", "- tauh-he: fox", "* Fox – tauh-he"
_LIST_ITEM = re.compile(r"^\s*(?:\d+[.)]|[-*\u2022])\s+(.+?)\s*$")
_ITEM_SPLIT = re.compile(r"\s+[-\u2013\u2014:]\s+|\s*\(|\*\*\s*[-\u2013\u2014:]?\s*")


def filter_vocabulary_list(text: str, documented: set, question: str) -> str:
    """Drop list items that present a word not in the documented vocabulary.

    Only for vocabulary questions ("what words are there for animals"). An item is kept when any
    run of 1-3 of its words matches a documented form, so "Fox - tauh-he" and "tauh-he (fox)"
    both pass; "Dápa - wild animal" does not.
    """
    if not _VOCAB_QUESTION.search(question or ""):
        return text
    kept, dropped = [], 0
    for line in (text or "").split("\n"):
        m = _LIST_ITEM.match(line)
        if not m or not re.search(r"[-\u2013\u2014:(]", m.group(1)):
            kept.append(line)
            continue
        tokens = re.findall(r"[A-Za-z\u00c0-\u024f\-'\u00b7]+", m.group(1))
        keys = set()
        for n in (1, 2, 3):
            for i in range(len(tokens) - n + 1):
                keys.add(_letters("".join(tokens[i:i + n])))
        if {k for k in keys if len(k) >= 3} & documented:
            kept.append(line)
        else:
            dropped += 1
            log.warning("[GUARD] Dropped list item with no documented form: %r", line.strip()[:80])
    out = "\n".join(kept)
    if dropped:
        out = out.rstrip() + (f"\n\n(I left out {dropped} item{'s' if dropped > 1 else ''} that "
                              f"{'are' if dropped > 1 else 'is'} not in the documented vocabulary.)")
    return out


def strip_internal_markers(text: str) -> str:
    """Remove retrieval markers the model sometimes repeats ("LEXICON LOOKUP:", "[Community]")."""
    text = text or ""
    # Raw context lines copied verbatim ("Woccon: atter | English: Swan | POS: unknown | ...")
    text = re.sub(r"(?im)^[ \t]*(?:\[Community\][ \t]*)?(?:Woccon|Grammar|Cultural|Classification)\s*:[^\n]*\|[^\n]*\n?", "", text)
    text = re.sub(r'(?im)^[ \t]*English\s+"[^"\n]*"\s*=\s*Woccon\s+"[^"\n]*"[^\n]*\n?', "", text)
    # Lookup labels, with or without a colon, on their own line or inline
    text = re.sub(r"(?im)^[ \t]*LEXICON LOOKUP(?:\s*\([^)]*\))?\s*:?[ \t]*$\n?", "", text)
    text = re.sub(r"LEXICON LOOKUP(?:\s*\([^)]*\))?\s*:\s*", "", text)
    text = re.sub(r"[ \t]*\[Community\]", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_claimed_forms(text: str) -> List[str]:
    """Words a reply presents as Woccon forms, quoted or not."""
    found: List[str] = []
    for pat in _CLAIM_PATTERNS:
        for m in pat.finditer(text or ""):
            cand = (m.group(1) or "").strip(" '\"*“”‘’")
            if not cand or cand.split()[0].lower() in _NOT_A_FORM:
                continue
            found.append(cand)
    return found


_MEANING_PATTERNS = [
    re.compile(r"\bwhat\s+does\s+(.+?)\s+mean(?:\s+in\s+english)?$"),
    re.compile(r"\b(?:what\s+is\s+the\s+)?meaning\s+of\s+(.+)$"),
    re.compile(r"^what(?:'s|s| is)\s+(.+?)\s+in\s+english$"),
    re.compile(r"\btranslate\s+(.+?)\s+(?:in|into|to)\s+english$"),
]


def extract_meaning_request(text: str) -> Optional[str]:
    """Return the Woccon form in "what does X mean", or None."""
    t = text.lower().strip().strip("?!. ").replace("\u2019", "'")
    for pat in _MEANING_PATTERNS:
        m = pat.search(t)
        if m:
            form = m.group(1).strip(" '\"\u201c\u201d")
            form = re.sub(r"^(?:the\s+)?(?:woccon\s+)?(?:word\s+)?", "", form).strip(" '\"")
            if form and len(form.split()) <= 4:
                return form
    return None


def _lookup_line(entry: Dict[str, Any]) -> str:
    source = "community word list" if _is_community(entry) else "Lawson 1709"
    line = (f"LEXICON LOOKUP (authoritative, quote this form exactly): English \"{entry['english']}\" = "
            f"Woccon \"{entry['woccon']}\"")
    if entry.get("pronunciation"):
        line += f" | pronounced {entry['pronunciation']}"
    return line + f" | source: {source}"


def format_word_answer(target: str, entries: List[Dict[str, Any]]) -> str:
    first = entries[0]
    source = "the community word list" if _is_community(first) else "Lawson's 1709 word list"
    answer = f"The documented Woccon word for “{target}” is {first['woccon']}"
    if first.get("pronunciation"):
        answer += f", pronounced {first['pronunciation']}"
    answer += f" (from {source})."
    others = [e["woccon"] for e in entries[1:4]]
    if others:
        answer += " Also recorded as: " + ", ".join(others) + "."
    return answer


class WocconAssistant:
    """RAG-powered Woccon assistant. Lessons start only when users explicitly request them."""

    def __init__(self,
                 dict_path="woccon_language/dictionary.json",
                 rules_path="woccon_language/rules.json",
                 model="llama3:8b",
                 ctx_turns=6,
                 custom_model_params=None):
        # Paths: allow env override for unified data (e.g. dictionary_unified.json)
        self._dict_path = os.getenv("WOCCON_DICTIONARY_PATH", dict_path)
        self._rules_path = os.getenv("WOCCON_RULES_PATH", rules_path)
        # Core data & model
        self.woccon = WocconT5()
        log.info("About to load JSON; dict_path=%r   rules_path=%r", self._dict_path, self._rules_path)

        self.dictionary = self._load_json(self._dict_path)
        self.rules = self._load_json(self._rules_path)
        log.info("Rules keys: %s", list(self.rules.keys()))

        self.model = model or os.getenv("OLLAMA_MODEL", "llama3:8b")
        self.ctx_turns = ctx_turns

        # Set the Ollama API URL dynamically
        self.url = os.getenv("OLLAMA_URL", "http://localhost:11434/v1/chat")
        log.info(f"Using Ollama URL: {self.url}")
        
        # Enhanced model parameters for better Llama guidance
        self.default_model_params = {
            "temperature": 0.3,
            "top_p": 0.9,
            "repeat_penalty": 1.1,
            "seed": 42,
            "num_predict": 1000,  # Increased for comprehensive responses
            "stop": ["User:", "Human:", "Q:", "Question:"],
            "frequency_penalty": 0.2,
            "presence_penalty": 0.1
        }
        
        # Allow custom overrides
        if custom_model_params:
            self.default_model_params.update(custom_model_params)
            
        log.info(f"Model parameters: {self.default_model_params}")

        # Build RAG corpus (lexicon + rules); community-sourced entries tagged and ranked higher
        self.documented_words, self.chunks = self._build_rag_corpus()

        log.info("RAG ready: %d chunks (%d documented words)",
                 len(self.chunks),
                 len(self.documented_words))

        # Session state per user
        self.sessions: Dict[str, Dict] = {}

    def _build_rag_corpus(self) -> Tuple[set, List[str]]:
        """Build documented_words set and chunks list from dictionary + rules. Community entries get [Community] tag and higher precedence."""
        documented_words = {
            e["woccon"].lower() for e in self.dictionary.get("lexicon", [])
        }
        # Lexicon chunks: tag community-sourced (source_url or source == community_drive) for higher precedence in retrieval
        community_chunks: List[str] = []
        lawson_chunks: List[str] = []
        for e in self.dictionary.get("lexicon", []):
            line = f"Woccon: {e['woccon']} | English: {e['english']} | POS: {e['pos']}"
            topic = (e.get("teaching_unit") or "").strip()
            if topic and topic != "other":
                line += f" | Topic: {topic.replace('_', ' ')}"
            if e.get("source_url") or (e.get("source") or "").strip().lower() == "community_drive":
                community_chunks.append("[Community] " + line)
            else:
                lawson_chunks.append(line)
        chunks: List[str] = []
        # Classification first (highest priority)
        classification_info = (
            "Classification: Woccon language family is Eastern Siouan (Coastal Catawban branch) | "
            "Closest related language: Catawba | Historical location: North Carolina coastal plain (lower Neuse River) | "
            "NOT Algonquian, NOT Iroquoian, NOT part of Tuscarora Confederacy | "
            "Documentation: John Lawson's 1709 word list with 143 attested words"
        )
        chunks.append(classification_info)
        chunks.extend(community_chunks)
        chunks.extend(lawson_chunks)
        # Grammar/rules from rules.json
        if "morphology" in self.rules and "affixes" in self.rules["morphology"]:
            for suffix in self.rules["morphology"]["affixes"].get("suffixes", []):
                chunks.append(
                    f"Grammar: Suffix {suffix['form']} | Function: {suffix['function']} | "
                    f"Examples: {', '.join(suffix.get('examples', []))}"
                )
            for prefix in self.rules["morphology"]["affixes"].get("prefixes", []):
                chunks.append(
                    f"Grammar: Prefix {prefix['form']} | Function: {prefix['function']} | "
                    f"Examples: {', '.join(prefix.get('examples', []))}"
                )
        if "morphology" in self.rules and "common_roots" in self.rules["morphology"]:
            for root in self.rules["morphology"]["common_roots"]:
                derivatives_text = ", ".join([f"{d['form']} ({d['gloss']})" for d in root.get("derivatives", [])])
                chunks.append(
                    f"Grammar: Root {root['root']} | Meaning: {root['meaning']} | "
                    f"Derivatives: {derivatives_text}"
                )
        if "morphology" in self.rules and "inflectional_morphology" in self.rules["morphology"]:
            modes = self.rules["morphology"]["inflectional_morphology"].get("modes", [])
            for mode in modes:
                examples_text = ", ".join([f"{ex['form']} ({ex['gloss']})" for ex in mode.get("examples", [])])
                chunks.append(
                    f"Grammar: Mode {mode['name']} | Marker: {mode['marker']} | "
                    f"Description: {mode['description']} | Examples: {examples_text}"
                )
        if "phonology" in self.rules and "phonological_processes" in self.rules["phonology"]:
            for process in self.rules["phonology"]["phonological_processes"]:
                examples_text = ", ".join([f"Woccon: {ex['Woccon']}, Catawba: {ex['Catawba']} ({ex['gloss']})" for ex in process.get("examples", [])])
                chunks.append(
                    f"Grammar: Phonological process {process['process']} | "
                    f"Description: {process['description']} | Examples: {examples_text}"
                )
        for key, label in [
            ("community_cultural_notes", "Cultural"),
            ("community_grammar_notes", "Grammar note"),
            ("community_pronunciation_notes", "Pronunciation"),
        ]:
            for note in self.rules.get(key) or []:
                text = (note.get("text") or "").strip()
                if not text:
                    continue
                line = f"{label}: {text}"
                if note.get("source_url"):
                    line += f" | Source: {note['source_url']}"
                if note.get("citation_short"):
                    line += f" | Citation: {note['citation_short']}"
                chunks.append("[Community] " + line)
        return documented_words, chunks

    def reload_language_data(
        self,
        dict_path: Optional[str] = None,
        rules_path: Optional[str] = None,
        dictionary: Optional[Dict[str, Any]] = None,
        rules: Optional[Dict[str, Any]] = None,
        source: str = "json",
    ) -> Dict[str, Any]:
        """
        Reload dictionary and rules and rebuild RAG corpus.
        Pass dictionary/rules dicts (panel DB snapshot) or dict_path/rules_path (JSON files).
        """
        if dictionary is not None:
            self.dictionary = dictionary
            self._dict_path = dict_path or self._dict_path
        elif dict_path is not None:
            self._dict_path = dict_path
            self.dictionary = self._load_json(self._dict_path)
        else:
            self.dictionary = self._load_json(self._dict_path)

        if rules is not None:
            self.rules = rules
            self._rules_path = rules_path or self._rules_path
        elif rules_path is not None:
            self._rules_path = rules_path
            self.rules = self._load_json(self._rules_path)
        else:
            self.rules = self._load_json(self._rules_path)

        self.documented_words, self.chunks = self._build_rag_corpus()
        cultural = len(self.rules.get("community_cultural_notes") or [])
        log.info(
            "Reloaded language data (%s): %d lexicon entries, %d cultural notes, %d RAG chunks",
            source,
            len(self.dictionary.get("lexicon", [])),
            cultural,
            len(self.chunks),
        )
        return {
            "lexicon_count": len(self.dictionary.get("lexicon", [])),
            "cultural_notes_count": cultural,
            "chunks_count": len(self.chunks),
            "source": source,
            "dict_path": self._dict_path,
            "rules_path": self._rules_path,
        }
    
    def _get_contextual_params(self, response_type: str = "standard") -> Dict:
        """Get optimized parameters for different response types."""
        base_params = self.default_model_params.copy()
        
        if response_type == "not_found":
            # For missing word responses - more conservative, less creative
            base_params.update({
                "temperature": 0.5,
                "top_p": 0.8,
                "num_predict": 400,  # Increased for better explanations
                "stop": ["User:", "Human:", "However,", "But ", "It's possible", "Maybe", "Perhaps"]
            })
        elif response_type == "documented":
            # For documented content responses - allow comprehensive answers
            base_params.update({
                "temperature": 0.2,
                "top_p": 0.85,
                "num_predict": 1200,  # Increased for comprehensive educational content
                "repeat_penalty": 1.0  # Less penalty for factual repetition
            })
        elif response_type == "general":
            # For general conversation - slightly more flexible
            base_params.update({
                "temperature": 0.6,
                "top_p": 0.9,
                "num_predict": 800  # Increased for educational responses
            })
            
        return base_params
    
    @staticmethod
    def configure_llama_model_system(model_name: str = "llama3:8b") -> Dict:
        """
        Configure system-level optimizations for Llama models.
        This returns configuration that can be used with model deployment.
        """
        return {
            "model_config": {
                "num_ctx": 4096,  # Context window
                "num_predict": 1200,  # Increased max prediction tokens for comprehensive responses
                "temperature": 0.3,  # Conservative for factual responses
                "top_p": 0.9,
                "top_k": 40,
                "repeat_penalty": 1.1,
                "tfs_z": 1.0,
                "typical_p": 1.0,
                "mirostat": 0,  # Disable mirostat for consistent behavior
                "mirostat_tau": 5.0,
                "mirostat_eta": 0.1
            },
            "system_message": (
                "You are a precise, factual assistant specializing in documented historical languages. "
                "Your responses are based strictly on verifiable historical records. "
                "You never speculate, guess, or create information not explicitly documented. "
                "When information is unavailable, you state this clearly and redirect to available facts."
            ),
            "stop_sequences": [
                "User:", "Human:", "Q:", "Question:", 
                "However,", "But ", "It's possible", "Maybe", "Perhaps",
                "I think", "I believe", "In my opinion"
            ],
            "anti_speculation_keywords": [
                "might", "could", "possibly", "likely", "probably", 
                "perhaps", "maybe", "suggests", "indicates", "implies"
            ]
        }
    
    # also add this helper to test retrieval
    def debug_retrieve(self, query):
        results = self._retrieve(query, k=5)
        log.info("Retrieve(%r) → %s", query, results)
        return results


    def send_message(self, prompt: str):
        """Send a message via the configured LLM (local Ollama or Foundry)."""
        try:
            out = llm_chat(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                options=self.default_model_params,
            )
            return out.get("message", {}).get("content", "No response")
        except Exception as e:
            log.error(f"Error calling LLM: {e}")
            return "Error: Unable to connect to the LLM server."

    def reply(self, user_id: str, text: str) -> str:
        """Process user input and respond. Lessons only start when explicitly requested."""
        # Initialize or get session
        session = self.sessions.setdefault(user_id, {
            "history": deque(maxlen=self.ctx_turns * 2 + 2),
            "lesson": None,
            "last_lesson_state": None,  # Store state of last incomplete lesson
            "last_interaction": None,   # Store last user input
            "pending_action": None,     # Store a pending action choice if needed
            "context": {},              # Store context between interactions
            "direct_lesson_request": False,  # Track if the current query is a direct lesson request
        })

        # Store last interaction
        session["last_interaction"] = text
        lower = text.lower().strip()
        
        # Reset direct lesson request flag
        session["direct_lesson_request"] = False
        
        # 1️⃣ If a lesson is in progress, delegate straight to it
        if session["lesson"] is not None:
            resp, done = session["lesson"].handle(text)
            
            if done:
                # Save lesson state before clearing if it wasn't completed
                if hasattr(session["lesson"], "i") and hasattr(session["lesson"], "words") and \
                session["lesson"].i < len(session["lesson"].words):
                    session["last_lesson_state"] = session["lesson"].get_progress()
                session["lesson"] = None
            
            return resp

        # 2️⃣ Direct lesson triggers from postbacks/menu (bypass LLM)
        if text.lower().strip() == "i'd like to start a vocabulary lesson":
            words = random.sample(self.dictionary["lexicon"], 3)
            session["lesson"] = LessonManager(words, parent=self, mode="vocab")
            return "📚 Starting a vocabulary lesson!\n\n" + session["lesson"].prompt()
        
        if text.lower().strip() == "i'd like to start a grammar lesson":
            items = GrammarLessonManager.build_items(self.rules, self.dictionary["lexicon"])
            session["lesson"] = GrammarLessonManager(items, parent=self)
            return "📚 Starting a grammar lesson!\n\n" + session["lesson"].prompt()

        # 3️⃣ Exact lexicon lookup for word questions ("word for X", "what does X mean"). The
        #     model still answers, but the lookup leads its context and its reply is checked
        #     against it (see _enforce_lookup), so it can explain and explore without inventing.
        lookup = self._lexicon_lookup(text)

        # 4️⃣ Process all queries with LLM-driven intent detection, constrained to retrieved docs
        retrieved, has_strong_match = self._retrieve(text)
        if lookup:
            retrieved = lookup["context"] + [d for d in retrieved if d not in lookup["context"]]
            has_strong_match = has_strong_match or bool(lookup["entries"])
        log.info(f"[RAG] Query: '{text}' → Retrieved {len(retrieved)} documents, strong_match: {has_strong_match}, lookup: {lookup['kind'] + ('/found' if lookup['entries'] else '/none') if lookup else None}")

        # Always generate response using LLM - let it determine intent and scope
        if retrieved:
            # We have documents, proceed with LLM generation
            messages = self._build_prompt(text, retrieved, session["history"])
            response_type = "documented" if has_strong_match else "general"
            raw = llm_chat(
                model=self.model,
                messages=messages,
                options=self._get_contextual_params(response_type)
            )["message"]["content"]
            
            # Only verify for word hallucination if LLM response claims specific Woccon words
            answer = self._verify_word_claims_only(raw, question=text)
            answer = self._enforce_lookup(answer, lookup)
            answer = strip_internal_markers(answer)
            
            # Check if LLM detected a lesson request anywhere in the response
            import re
            lesson_match = re.search(r'\*?\*?LESSON_START:([a-zA-Z]+)\*?\*?', answer)
            
            if lesson_match:
                log.info(f"[LESSON_DETECTION] Found lesson marker in response: {lesson_match.group(0)}")
                
                original_lesson_type = lesson_match.group(1)  # Keep original case
                lesson_type = original_lesson_type.lower()  # Convert to lowercase for matching
                
                log.info(f"[LESSON_DETECTION] Extracted lesson type: '{lesson_type}'")
                
                if lesson_type == "vocab":
                    words = random.sample(self.dictionary["lexicon"], 3)
                    session["lesson"] = LessonManager(words, parent=self, mode="vocab")
                    return "📚 Starting a vocabulary lesson!\n\n" + session["lesson"].prompt()
                elif lesson_type == "grammar":
                    items = GrammarLessonManager.build_items(self.rules, self.dictionary["lexicon"])
                    session["lesson"] = GrammarLessonManager(items, parent=self)
                    return "📚 Starting a grammar lesson!\n\n" + session["lesson"].prompt()
                else:
                    log.warning(f"[LESSON_DETECTION] Unknown lesson type: '{lesson_type}', falling back to normal response")
                    # Remove the lesson marker and continue with normal response
                    answer = re.sub(r'\*?\*?LESSON_START:[a-zA-Z]+\*?\*?', '', answer).strip()
                    
        else:
            # No documents found, generate contextual response
            answer = self._generate_contextual_general_response(text, session["history"])
        
        # Update history
        session["history"].append({"role": "user", "content": text})
        session["history"].append({"role": "assistant", "content": answer})
        
        return answer
    
    
    
    def _is_word_or_translation_request(self, text: str) -> bool:
        """Check if user is asking for a specific word or translation (not general language features)."""
        text = text.lower().strip()
        
        # Check for linguistic/educational queries first (these should NOT be treated as word requests)
        educational_patterns = [
            r"\b(morphology|phonology|grammar|syntax|linguistic|structure|pattern)s?\b",
            r"\b(tell me about|explain|describe|overview|review|summary)\b.*(woccon|language)",
            r"\b(how does|what is).*(grammar|structure|morphology|phonology)\b",
            r"\b(give me|show me).*(summary|overview)\b.*(morpheme|phonology|grammar|structure)",
            r"\bmorphemes?\b.*\b(in woccon|woccon|summary)\b",
            r"\bphonemes?\b.*\b(in woccon|woccon|summary)\b",
            r"\baffixes?\b.*\b(in woccon|woccon|summary)\b",
            r"\bsuffixes?\b.*\b(in woccon|woccon|summary)\b",
            r"\bprefixes?\b.*\b(in woccon|woccon|summary)\b",
            r"\broots?\b.*\b(in woccon|woccon|summary)\b",
            r"\bsyllable\b.*\b(structure|pattern)\b",
            r"\bconsonants?\b.*\b(system|inventory)\b",
            r"\bvowels?\b.*\b(system|inventory)\b",
            r"\bnumber system\b",
            r"\bword formation\b",
            r"\blanguage features?\b",
            r"\bgrammatical\b.*(feature|structure|pattern)",
            r"\blinguistic\b.*(feature|analysis|pattern)",
            r"\bphonological\b.*(process|system|rule)",
            r"\bmorphological\b.*(analysis|system|pattern)",
            r"\bsyntactic\b.*(structure|pattern|rule)",
            r"\bsound\b.*(correspondence|pattern|change)",
            r"\binflectional\b.*(morphology|system)",
            r"\bderivational\b.*(morphology|process)",
            r"\bcompounding\b.*(process|pattern)",
            r"\breduplication\b.*(pattern|process)",
            r"^\s*(morphology|phonology|grammar|syntax|structure|patterns?)\s*\??$"  # Just asking for these topics
        ]
        
        # If it's an educational query, it's NOT a word request
        if any(re.search(pattern, text) for pattern in educational_patterns):
            return False
        
        # Direct word/translation patterns (for specific words only)
        word_patterns = [
            r"\bwhat.+(woccon|word|means?|translation)\b",
            r"\bhow.+(say|translate|word)\b", 
            r"\b(translate|word for|woccon for|english for)\b",
            r"\bwhat.+(called|named)\b",
            r"\bmeans?\s*['\"]?\w+['\"]?\s*\??\s*$",  # "what does X mean?"
            r"\b['\"]?\w+['\"]?\s+(means?|translation|woccon|english)\b",
            r"^(hello|hi|goodbye|yes|no|please|thank you|water|fire|food|house)[\?\s]*$",  # Common single words
            r"\bis there.+(word|translation)\b",
            r"\bdo you know.+(word|translation)\b",
            r"\b(what|how) about\s+\w+\??$",  # "what about X?" or "how about X?"
            r"^\s*\w+\s*\??$"  # Single word queries like "fire?" or "grapes"
        ]
        
        return any(re.search(pattern, text) for pattern in word_patterns)
    
    def _generate_contextual_not_found_response(self, query: str, history: deque) -> str:
        """Generate contextual response using LLM when specific word/translation not found."""
        # Build a prompt that instructs the LLM to respond contextually about missing words
        system_prompt = (
            "You are a helpful assistant for the documented Woccon language. "
            "The user asked about a word that is NOT in the documented vocabulary. "
            "CRITICAL RULES - NEVER use these words or phrases:\n"
            "- might, could, possibly, likely, probably, perhaps, maybe\n"
            "- it's possible, may be, would be, could be\n"
            "- native to, region where, geographic, cultural reasons\n"
            "- suggests, indicates, implies, connection, related\n\n"
            "ONLY say: The word is not in John Lawson's 1709 word list. Offer to help with documented words.\n"
            "Example good response: 'Unfortunately, [word] is not in John Lawson's 1709 word list of 143 Woccon words. I can help you explore what IS documented instead.'\n"
            "Be helpful but stick to this simple fact-based approach."
        )
        
        # Include recent history for context
        tail = list(history)[-self.ctx_turns * 2:]
        messages = (
            [{"role": "system", "content": system_prompt}]
            + tail
            + [{"role": "user", "content": query}]
        )
        
        try:
            raw = llm_chat(
                model=self.model,
                messages=messages,
                options=self._get_contextual_params("not_found")
            )["message"]["content"]
            # Apply strict verification to catch any speculation
            verified = self._strict_verify(raw, False, True)
            return verified
        except Exception as e:
            log.error(f"Error generating contextual response: {e}")
            # Fallback to static response
            return self._generate_not_found_response(query)
    
    def _generate_contextual_general_response(self, query: str, history: deque) -> str:
        """Generate contextual response using LLM when no documents found for general queries."""
        system_prompt = (
            "You are a comprehensive Woccon language educator with access to John Lawson's 1709 documentation. "
            "The user asked a question but no specific documents were retrieved. However, you should still provide "
            "educational content about the Woccon language based on your knowledge of the documented materials. "
            
            "EDUCATIONAL APPROACH: "
            "- If asking about language structure/features: Provide comprehensive educational information "
            "- If asking about specific words: Clearly state if words aren't in the 143-word documented list "
            "- Determine scope from user request (short/detailed/comprehensive) "
            "- Focus on teaching about documented grammar, morphology, phonology, and patterns "
            
            "AVAILABLE KNOWLEDGE: "
            "- 143 documented Woccon words from Lawson's word list "
            "- Morphological patterns including roots, affixes, and word formation "
            "- Phonological system with vowels, consonants, and sound correspondences "
            "- Grammatical structures including inflectional morphology "
            "- Historical and cultural context of the Woccon people "
            
            "Be comprehensive and educational when discussing documented language features. "
            "Only be restrictive about claiming undocumented words exist."
        )
        
        # Include recent history for context
        tail = list(history)[-self.ctx_turns * 2:]
        messages = (
            [{"role": "system", "content": system_prompt}]
            + tail
            + [{"role": "user", "content": query}]
        )
        
        try:
            raw = llm_chat(
                model=self.model,
                messages=messages,
                options=self._get_contextual_params("general")
            )["message"]["content"]
            # Apply strict verification to catch any speculation
            verified = self._strict_verify(raw, False, False)
            return verified
        except Exception as e:
            log.error(f"Error generating contextual response: {e}")
            # Fallback to static response
            return self._generate_general_help_response(query)
    
    def _generate_not_found_response(self, query: str) -> str:
        """Generate response when specific word/translation not found in RAG data."""
        return (
            f"I don't have information about that specific word or translation in the documented Woccon vocabulary. "
            f"The Woccon language documentation contains 143 attested words from John Lawson's 1709 word list. "
            f"If you're looking for a specific word, I can help you explore what's available in the documented vocabulary, "
            f"or you could ask about Woccon grammar patterns, language history, or cultural context instead."
        )
    
    def _generate_general_help_response(self, query: str) -> str:
        """Generate response when no relevant documents found for general queries."""
        return (
            f"I can help you learn about the documented Woccon language! "
            f"I have access to 143 attested Woccon words, grammar patterns, and cultural information. "
            f"You can ask me about specific Woccon words, language structure, history, or request vocabulary lessons. "
            f"What would you like to learn about?"
        )
    
    def _is_help_request(self, text: str) -> bool:
        """Check if user is asking for help with commands."""
        help_patterns = [
            r"\b(help|commands|what can you do|how do i|features|capabilities)\b",
            r"what (?:can you|do you) do",
            r"(?:show|list|tell me) (?:the )?commands",
        ]
        
        return any(re.search(pattern, text) for pattern in help_patterns)
    
    def _matches_any_pattern(self, text: str, patterns: List[str]) -> bool:
        """Helper method to check if text matches any of the given patterns."""
        return any(re.search(pattern, text) for pattern in patterns)

    def _retrieve(self, query: str, k: int = 12) -> Tuple[List[str], bool]:
        """
        Retrieval function for RAG. Returns (documents, has_strong_match).
        Chunks tagged [Community] get a score boost so they rank higher when overlap is similar.
        """
        tokens = set(re.findall(r"[a-z]+", query.lower()))
        scored = rank_chunks(query, self.chunks)

        # Get documents with any score > 0
        relevant_docs = [chunk for score, chunk in scored[:k] if score > 0]

        # Strong match: an entry whose English gloss is what was asked, or a whole-word hit
        has_strong_match = bool(scored) and scored[0][0] >= _STRONG_MATCH_SCORE
        
        # If no strong match from scoring, check for exact English word matches
        if not has_strong_match:
            for token in tokens:
                # Check against documented Woccon words
                if any(token in doc_word.lower() for doc_word in self.documented_words):
                    has_strong_match = True
                    break
                # Check against English meanings in the retrieved docs
                for doc in relevant_docs:
                    if f"english: {token}" in doc.lower():
                        has_strong_match = True
                        break
                if has_strong_match:
                    break
        
        return relevant_docs, has_strong_match

    def _build_prompt(self, query: str, docs: List[str], history: deque) -> List[Dict]:
        """
        Build prompt for the LLM with strict instructions to only use documented information.
        """
        # system section with retrieved docs
        if docs:
            doc_text = "\n".join(docs)
            system = (
                "You are a Woccon language expert assistant. Your role is to provide accurate, comprehensive educational information about the documented Woccon language.\n\n"
                
                "## YOUR EXPERTISE\n"
                "You have access to John Lawson's 1709 Woccon word list and the Waccamaw community's word lists, which outrank it where they differ. Entries marked [Community] come from the community lists; cite each word's own source, not Lawson by default.\n\n"
                "Answer in your own sentences; never copy the document lines or their labels (LEXICON LOOKUP, [Community], 'Woccon: ... | English: ...') into your reply. Lines starting LEXICON LOOKUP are the exact database entries for this question: give those forms exactly as written. If a LEXICON LOOKUP line says a word is not documented, say so and do not offer any Woccon form for it. Never list, suggest or reconstruct a Woccon word that is not in the documents below, and do not break words into parts unless a document gives the breakdown.\n\n"
                
                "## CRITICAL CLASSIFICATION INFORMATION\n"
                "WOCCON LANGUAGE CLASSIFICATION (this is documented fact, not speculation):\n"
                "- Language Family: Eastern Siouan (Coastal Catawban branch)\n"
                "- Closest Related Language: Catawba (part of same Coastal Catawban group)\n"
                "- NOT Algonquian, NOT Iroquoian, NOT part of Tuscarora Confederacy\n"
                "- Historical Location: North Carolina coastal plain (lower Neuse River)\n"
                "- Documentation: John Lawson's 1709 word list (143 words)\n\n"
                
                "NEVER classify Woccon as:\n"
                "- Eastern Algonquian (incorrect)\n"
                "- Part of Tuscarora Confederacy (incorrect)\n"
                "- Any family other than Eastern Siouan\n\n"
                
                "When stating the language family, use this exact phrasing: 'Woccon is Eastern Siouan (Coastal Catawban branch), most closely related to Catawba.' Avoid mentioning other families (e.g. Algonquian) unless clearly contrasting (e.g. 'unlike Algonquian languages').\n\n"
                
                "## CORE PRINCIPLES\n"
                "- EDUCATIONAL PRIORITY: Your primary mission is teaching about Woccon language structure, patterns, and features\n"
                "- COMPREHENSIVE RESPONSES: When users ask for overviews, summaries, or comprehensive explanations, provide detailed information\n"
                "- INTELLIGENT SCOPE: Determine appropriate response length based on user request (short/comprehensive/exhaustive)\n"
                "- DOCUMENTED FACTS ONLY: Base all educational content on provided documents\n"
                "- WORD ACCURACY: Only claim specific Woccon words exist if they're in the documented vocabulary\n\n"
                
                "## RESPONSE GUIDELINES\n"
                "- For educational queries (grammar, morphology, phonology): Provide comprehensive information from documents\n"
                "- For specific word requests: Only provide words that exist in the documented vocabulary\n"
                "- For lesson start requests: Begin response with 'LESSON_START:vocab' or 'LESSON_START:grammar' when user explicitly wants interactive practice\n"
                "- For general knowledge questions: Provide educational information, don't start lessons automatically\n"
                "- If users want 'comprehensive' or 'detailed' info: Give exhaustive responses using all relevant documented data\n"
                "- If scope unclear: Provide moderate detail and offer to expand with 'Ask for a comprehensive explanation if you'd like more detail'\n"
                "- Use clear structure with numbered points, categories, and examples from the documents\n"
                "- Be conversational and responsive to the user's actual intent\n\n"
                
                "## LESSON DETECTION - Two Learning Modes\n"
                "Distinguish between EXPLORATORY learning vs PRACTICE/TESTING:\n\n"
                
                "**INTERACTIVE PRACTICE MODE (respond with LESSON_START:grammar or LESSON_START:vocab):**\n"
                "Clear practice/testing requests:\n"
                "- 'Give me a lesson' / 'Give me a grammar lesson' / 'Give me a vocab lesson'\n"
                "- 'Can you give me a grammar lesson' (with any punctuation: ?, ??, ???)\n"
                "- 'Start a lesson' / 'Start a grammar lesson' / 'Start a vocabulary lesson'\n"
                "- 'Can you quiz me?' / 'Test my knowledge' / 'Quiz me on grammar'\n"
                "- 'I want to practice' / 'Let me practice' / 'Practice session'\n"
                "- ANY phrase with 'start/begin' + 'lesson' or 'quiz/test' + grammar/vocab\n"
                "- Phrases that imply wanting structured practice or assessment\n"
                "CONTEXT-AWARE: If user previously asked about grammar and now says 'interactive lesson', use LESSON_START:grammar\n"
                "CONTEXT-AWARE: If user previously asked about vocabulary and now says 'interactive lesson', use LESSON_START:vocab\n"
                "CONTEXT-AWARE: If unclear from conversation, default to the topic most recently discussed\n\n"
                
                "**EXPLORATORY LEARNING MODE (offer choice between exploration and practice):**\n"
                "Ambiguous learning requests:\n"
                "- 'Can you teach me some grammar?' / 'Can you teach me grammar?'\n"
                "- 'Help me learn grammar' / 'I want to learn about grammar'\n"
                "- 'Show me grammar' / 'Grammar help' / 'Teach me'\n"
                "- Any general request to 'learn' or 'teach' without specifying format\n"
                "Response format: 'Absolutely!! Was there a grammatical concept or question you wanted to explore together? Or did you want to practice what you already know?' (End with choice about practice vs exploration)\n\n"
                
                "**EDUCATIONAL CONTENT MODE (provide comprehensive information):**\n"
                "Clear information requests:\n"
                "- 'What do you know about grammar?' / 'Tell me about vocabulary'\n"
                "- 'Explain grammar' / 'Describe the language features'\n"
                "- 'What are the rules?' / 'How does grammar work?'\n"
                "- Specific questions about grammar concepts\n\n"
                
                "## WHAT TO INCLUDE IN EDUCATIONAL RESPONSES\n"
                "- All relevant patterns, rules, and examples from the documents\n"
                "- Morphological analysis with documented affixes, roots, and word formation\n"
                "- Phonological information including sound systems and correspondences\n"
                "- Grammatical structures and inflectional patterns\n"
                "- Historical and cultural context when relevant\n"
                "- Comparative information with related languages when documented\n\n"
                
                "## DOCUMENTED WOCCON DATA\n"
                f"{doc_text}\n\n"
                
                "Provide educational responses based on this documented data. Be comprehensive when teaching about language features."
            )
        else:
            system = (
                "You are a Woccon language specialist with expertise in John Lawson's 1709 documentation.\n\n"
                
                "## YOUR KNOWLEDGE BASE\n"
                "- 143 documented Woccon words from the only historical record\n"
                "- Linguistic patterns visible in the documented vocabulary\n"
                "- Cultural and historical context of the Woccon people\n"
                "- Grammar rules, morphology, and phonological information from scholarly analysis\n\n"
                
                "## CRITICAL CLASSIFICATION INFORMATION\n"
                "WOCCON LANGUAGE CLASSIFICATION (this is documented fact, not speculation):\n"
                "- Language Family: Eastern Siouan (Coastal Catawban branch)\n"
                "- Closest Related Language: Catawba (part of same Coastal Catawban group)\n"
                "- NOT Algonquian, NOT Iroquoian, NOT part of Tuscarora Confederacy\n"
                "- Historical Location: North Carolina coastal plain (lower Neuse River)\n"
                "- Documentation: John Lawson's 1709 word list (143 words)\n\n"
                
                "NEVER classify Woccon as:\n"
                "- Eastern Algonquian (incorrect)\n"
                "- Part of Tuscarora Confederacy (incorrect)\n"
                "- Any family other than Eastern Siouan\n\n"
                
                "When stating the language family, use this exact phrasing: 'Woccon is Eastern Siouan (Coastal Catawban branch), most closely related to Catawba.' Avoid mentioning other families unless clearly contrasting.\n\n"
                
                "## EDUCATIONAL MISSION\n"
                "- Provide comprehensive educational responses about documented language features\n"
                "- Determine appropriate scope based on user request (short/detailed/comprehensive)\n"
                "- Focus on teaching rather than just lookup\n"
                "- Guide users to explore all aspects of documented Woccon language\n\n"
                
                "## RESPONSE APPROACH\n"
                "- For language structure questions: Provide detailed educational content\n"
                "- For word requests: State clearly if words aren't documented\n"
                "- Default to moderate detail, offer comprehensive explanations when relevant\n"
                "- Use structured responses with clear categories and examples\n\n"
                
                "## LESSON DETECTION - Two Learning Modes\n"
                "Distinguish between EXPLORATORY learning vs PRACTICE/TESTING:\n\n"
                
                "**INTERACTIVE PRACTICE MODE (respond with LESSON_START:grammar or LESSON_START:vocab):**\n"
                "Clear practice/testing requests:\n"
                "- 'Give me a lesson' / 'Give me a grammar lesson' / 'Give me a vocab lesson'\n"
                "- 'Can you give me a grammar lesson' (with any punctuation: ?, ??, ???)\n"
                "- 'Start a lesson' / 'Start a grammar lesson' / 'Start a vocabulary lesson'\n"
                "- 'Can you quiz me?' / 'Test my knowledge' / 'Quiz me on grammar'\n"
                "- 'I want to practice' / 'Let me practice' / 'Practice session'\n"
                "- ANY phrase with 'start/begin' + 'lesson' or 'quiz/test' + grammar/vocab\n"
                "- Phrases that imply wanting structured practice or assessment\n"
                "CONTEXT-AWARE: If user previously asked about grammar and now says 'interactive lesson', use LESSON_START:grammar\n"
                "CONTEXT-AWARE: If user previously asked about vocabulary and now says 'interactive lesson', use LESSON_START:vocab\n"
                "CONTEXT-AWARE: If unclear from conversation, default to the topic most recently discussed\n\n"
                
                "**EXPLORATORY LEARNING MODE (offer choice between exploration and practice):**\n"
                "Ambiguous learning requests:\n"
                "- 'Can you teach me some grammar?' / 'Can you teach me grammar?'\n"
                "- 'Help me learn grammar' / 'I want to learn about grammar'\n"
                "- 'Show me grammar' / 'Grammar help' / 'Teach me'\n"
                "- Any general request to 'learn' or 'teach' without specifying format\n"
                "Response format: 'Absolutely!! Was there a grammatical concept or question you wanted to explore together? Or did you want to practice what you already know?' (End with choice about practice vs exploration)\n\n"
                
                "**EDUCATIONAL CONTENT MODE (provide comprehensive information):**\n"
                "Clear information requests:\n"
                "- 'What do you know about grammar?' / 'Tell me about vocabulary'\n"
                "- 'Explain grammar' / 'Describe the language features'\n"
                "- 'What are the rules?' / 'How does grammar work?'\n"
                "- Specific questions about grammar concepts\n\n"
                
                "## YOUR MISSION\n"
                "Help users learn comprehensively about the documented Woccon language structure, patterns, and features."
            )

        # tail of history + new user query
        tail = list(history)[-self.ctx_turns * 2:]
        return (
            [{"role": "system", "content": system}]
            + tail
            + [{"role": "user", "content": query}]
        )

    def _lexicon_lookup(self, text: str) -> Optional[Dict[str, Any]]:
        """Exact lexicon lookup for word questions, as context lines for the model.

        "word for X" / "how do you say X" look up the English gloss; "what does X mean" looks up
        the Woccon form. Returns None for other messages. The context lines tell the model what
        is documented, including when nothing is, so it can explain without inventing.
        """
        lexicon = self.dictionary.get("lexicon", [])
        target = extract_word_request(text)
        if target:
            asked = {_stem(w) for w in _words(target)} - _QUERY_STOPWORDS
            if asked:
                exact, partial = find_lexicon_matches(asked, lexicon)
                if exact:
                    context = [_lookup_line(e) for e in exact[:4]]
                elif partial:
                    context = [f"LEXICON LOOKUP: no entry for \"{target}\" on its own; documented "
                               f"entries that include it follow."] + [_lookup_line(e) for e in partial[:5]]
                else:
                    context = [f"LEXICON LOOKUP: there is NO documented Woccon word for \"{target}\" in "
                               f"Lawson's 1709 list or the community word lists. Say so plainly. Do not "
                               f"suggest, reconstruct or invent a Woccon form for it."]
                return {"kind": "word", "target": target, "entries": exact, "partial": partial,
                        "context": context}
        form = extract_meaning_request(text)
        if form:
            key = _letters(form)
            hits = [e for e in lexicon if key and _letters(e.get("woccon")) == key]
            if not hits:
                hits = [e for e in lexicon if key and len(key) >= 4 and _letters(e.get("woccon"))
                        and abs(len(_letters(e["woccon"])) - len(key)) <= 2
                        and (key in _letters(e["woccon"]) or _letters(e["woccon"]) in key)]
            hits = sorted(hits, key=lambda e: not _is_community(e))
            if hits:
                context = [_lookup_line(e) for e in hits[:4]]
            else:
                context = [f"LEXICON LOOKUP: \"{form}\" is NOT a documented Woccon word. Say so plainly "
                           f"and do not guess a meaning for it."]
            return {"kind": "meaning", "target": form, "entries": hits, "partial": [], "context": context}
        return None

    def _enforce_lookup(self, answer: str, lookup: Optional[Dict[str, Any]]) -> str:
        """Make sure the model's reply agrees with the lexicon lookup.

        If a documented entry exists and the reply doesn't give it, the reply is replaced with
        the documented answer. (Invented forms when nothing is documented are caught by
        _verify_word_claims_only.)
        """
        if not lookup or not lookup["entries"]:
            return answer
        entries = lookup["entries"]
        text_letters = _letters(answer)
        if lookup["kind"] == "word":
            if any(_letters(e["woccon"]) and _letters(e["woccon"]) in text_letters for e in entries):
                return answer
            log.warning("[GUARD] Reply omitted the documented form for %r; using the lexicon answer",
                        lookup["target"])
            return format_word_answer(lookup["target"], entries)
        # meaning: the reply must mention the documented English gloss
        answer_words = {_stem(w) for w in _words(answer)}
        for e in entries:
            gloss = {_stem(w) for w in _words(e.get("english") or "")} - _QUERY_STOPWORDS
            if gloss and gloss <= answer_words:
                return answer
        first = entries[0]
        log.warning("[GUARD] Reply omitted the documented meaning of %r; using the lexicon answer",
                    lookup["target"])
        source = "the community word list" if _is_community(first) else "Lawson's 1709 word list"
        return (f"\u201c{first['woccon']}\u201d is documented as meaning \u201c{first['english']}\u201d "
                f"(from {source}).")

    def _verify_word_claims_only(self, text: str, question: str = "") -> str:
        """
        Verify only that the response doesn't hallucinate specific Woccon words.
        Allow all educational content about documented language features.
        Also verify correct language classification.
        """
        # First check for classification hallucinations
        text = self._verify_classification(text)
        
        # Then check for word hallucinations. There is no "safe phrase" bypass: a reply that
        # says "Lawson's word list" or "unfortunately" can still put an invented form next to it.
        documented = {_letters(w) for w in self.documented_words if _letters(w)}
        asked_forms = {_letters(w) for w in re.findall(r"[A-Za-z\-'\u00b7]+", question or "")}
        refusing = bool(_REFUSAL.search(text))
        text = filter_vocabulary_list(text, documented, question)
        for candidate in extract_claimed_forms(text):
            key = _letters(candidate)
            if len(key) <= 2 or key in documented:
                continue
            if refusing and key in asked_forms:
                continue  # "zimbaloo is not a documented word" names the asked form; that's fine
            # Allow slight spelling variations of a documented form (hyphens, a letter or two).
            if any(abs(len(key) - len(d)) <= 2 and (key in d or d in key) for d in documented):
                continue
            log.warning("[GUARD] Replaced reply claiming undocumented form %r", candidate)
            return (
                f"I don't have \u201c{candidate}\u201d in the documented Woccon vocabulary, so I can't "
                f"give it as a Woccon word. The vocabulary I use comes from Lawson's 1709 list and the "
                f"community word lists. Ask me for a specific word and I'll tell you whether it's "
                f"documented."
            )

        return text

    def _verify_classification(self, text: str) -> str:
        """
        Verify that the response doesn't contain classification hallucinations.
        Only triggers when the model incorrectly *classifies* Woccon as another family;
        ignores correct contrastive phrasing like "not Algonquian" or "unlike Iroquoian".
        """
        # Phrases that indicate the model is correctly contrasting (not misclassifying)
        correct_contrast = re.compile(
            r'\b(not|never|unlike|rather\s+than|distinct\s+from|instead\s+of|'
            r'as\s+opposed\s+to|contrary\s+to|no\s+|none\s+of|different\s+from)\s+',
            re.I
        )
        # Patterns: (regex, correction, family_name for contrast check)
        incorrect_classifications = [
            (r'\b(?:woccon|the woccon language)(.{0,50}?)\b(?:eastern\s+)?algonquian\b',
             "Woccon is Eastern Siouan, not Algonquian"),
            (r'\b(?:woccon|the woccon language)(.{0,50}?)\btuscarora\s+confederacy\b',
             "Woccon was not part of the Tuscarora Confederacy"),
            (r'\bwoccon(.{0,50}?)\biroquoian\b',
             "Woccon is Eastern Siouan, not Iroquoian"),
            (r'\bwoccon(.{0,50}?)\bmuskogean\b',
             "Woccon is Eastern Siouan, not Muskogean"),
            (r'\bwoccon(.{0,50}?)\balgic\b',
             "Woccon is Eastern Siouan, not Algic"),
        ]
        standard_correction = (
            "Woccon belongs to the Eastern Siouan language family and is most closely related to Catawba "
            "as part of the Coastal Catawban branch. This is documented in John Lawson's 1709 records "
            "from the North Carolina coastal plain."
        )

        for pattern, correction in incorrect_classifications:
            match = re.search(pattern, text, re.I)
            if not match:
                continue
            # Check the span between "Woccon" and the family name for correct contrast
            between = match.group(1) if match.lastindex and match.lastindex >= 1 else ""
            if correct_contrast.search(between):
                continue  # Model said "not Algonquian" etc. — no correction needed
            # Actual misclassification: return correction only (model's reply is based on wrong premise)
            return (
                f"I need to correct that classification. {correction}. {standard_correction}"
            )

        return text
    
    def _strict_verify(self, text: str, has_strong_match: bool, is_word_request: bool) -> str:
        """
        Strict verification that prevents hallucination of Woccon words and language content.
        Also verifies correct classification.
        """
        # First check for classification hallucinations
        text = self._verify_classification(text)
        # Skip verification for certain safe response types
        if any(marker in text.lower() for marker in [
            "i don't know", 
            "not in the dictionary",
            "not enough information",
            "can't find",
            "no information",
            "not documented",
            "unfortunately",
            "isn't in",
            "word list",
            "lawson's"
        ]):
            return text
            
        # Look for statements that claim specific words are Woccon
        # Be more specific to avoid false positives like "the word X"
        woccon_claims = re.finditer(
            r"(?:woccon (?:word|term) (?:for .+ )?is ['\"]([a-z\-]+)['\"]|woccon is ['\"]([a-z\-]+)['\"]|in woccon,? ['\"]([a-z\-]+)['\"]|the woccon (?:word )?['\"]([a-z\-]+)['\"])", 
            text, re.I
        )
        
        for match in woccon_claims:
            # Get the first non-None group
            candidate = next((g for g in match.groups() if g is not None), "").lower()
            
            # Skip very short words that might be particles or common words
            if len(candidate) <= 2:
                continue
                
            # Skip common English words that aren't language-specific
            common_english = {
                "the", "and", "for", "is", "of", "to", "in", "a", "an", "this", "that",
                "have", "has", "had", "with", "from", "they", "them", "their", "there",
                "where", "when", "what", "how", "why", "who", "can", "could", "would",
                "should", "will", "are", "was", "were", "been", "being", "do", "does", "did"
            }
            if candidate in common_english:
                continue
                
            # Check if word is in documented vocabulary
            if candidate not in self.documented_words:
                # Check for very close matches (within 1-2 characters)
                close_match = False
                for documented_word in self.documented_words:
                    # Allow for slight spelling variations
                    if (abs(len(candidate) - len(documented_word)) <= 2 and 
                        (candidate in documented_word or documented_word in candidate)):
                        close_match = True
                        break
                        
                if not close_match:
                    return (
                        f"I don't have information about the word '{candidate}' in the documented Woccon vocabulary. "
                        f"The documented Woccon language contains 143 attested words from John Lawson's 1709 word list. "
                        f"I can help you explore what words are actually documented, or provide information about "
                        f"Woccon grammar patterns and cultural context instead."
                    )
        
        # Check for speculation words and phrases
        speculation_patterns = [
            r"\b(might|could|possibly|likely|probably|perhaps|maybe|it's possible|may have|would have)\b",
            r"\b(if we were to|if they had|it's unlikely|it's likely)\b",
            r"\b(this suggests|this indicates|this implies)\b",
            r"\b(native to|not native to|region where.*lived)\b",
            r"\b(phonological process|nasalization.*corresponds)\b"
        ]
        
        speculation_found = False
        for pattern in speculation_patterns:
            if re.search(pattern, text, re.I):
                speculation_found = True
                break
        
        if speculation_found:
            return (
                f"I don't have documented information about that specific word in John Lawson's 1709 Woccon word list. "
                f"The documented vocabulary contains 143 attested words. "
                f"I can help you explore what words are actually documented, or provide information about "
                f"documented Woccon grammar patterns and cultural context instead."
            )
        
        # Check for claims about grammar rules or language features not in the rules
        grammar_claims = re.finditer(
            r"woccon (has|uses|follows|contains|includes).*?(suffix|prefix|rule|pattern|grammar)",
            text, re.I
        )
        
        for match in grammar_claims:
            # For grammar claims, we should be cautious but less strict since morphological 
            # analysis might legitimately identify patterns
            if not has_strong_match:
                warning = (
                    "\n\n⚠️ Note: This analysis is based on limited documented material. "
                    "Some grammatical patterns may be reconstructed or speculative."
                )
                if warning not in text:
                    text += warning
        
        return text
    
        
    @staticmethod
    def _load_json(path: str) -> Dict:
        """Load JSON from file."""
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

# CLI runner
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="llama3:8b")
    args = parser.parse_args()

    print(f"Starting Woccon Assistant with model: {args.model}")

    bot = WocconAssistant(model=args.model)
    print(bot.send_message("Hello, how are you?"))

    print("\n🗣️  Woccon CLI — type 'control + C' to exit.\n")

    while True:
        try:
            msg = input("woccon> ").strip()
            #if msg.lower() in ("quit", "exit"):
            #    break
            print("\n" + bot.reply("cli_user", msg) + "\n")
        except KeyboardInterrupt:
            break