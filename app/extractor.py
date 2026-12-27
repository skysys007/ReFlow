import io
import json
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field

from .academic_api import clean_doi, search_crossref, search_openalex_work
from .config import load_config


class EvidenceItem(BaseModel):
    field: Literal["methodology", "result", "limitations", "relevance"]
    quote: str
    section: Optional[str] = None
    page: Optional[int] = None
    source_type: Optional[Literal["author_reported", "inferred"]] = None


class LimitationsDetails(BaseModel):
    status: Literal[
        "author_reported",
        "author_and_inferred",
        "inferred_only",
        "none_reported",
        "source_unavailable",
    ] = "none_reported"
    author_reported: Optional[str] = None
    inferred_observations: Optional[str] = None


class MethodologyDetails(BaseModel):
    study_design: Optional[str] = None
    dataset_and_source: Optional[str] = None
    sample_size: Optional[str] = None
    input_features: Optional[str] = None
    preprocessing: Optional[str] = None
    algorithms_or_methods: Optional[str] = None
    training_and_validation: Optional[str] = None
    evaluation_metrics: Optional[str] = None


class StructuredExtraction(BaseModel):
    source_scope: Literal["full_text", "abstract", "partial_text", "image_ocr", "metadata_only"]
    extraction_method: Literal["gemini", "heuristic", "hybrid"]
    page_count: Optional[int] = None
    methodology_details: MethodologyDetails = Field(default_factory=MethodologyDetails)
    limitations_details: LimitationsDetails = Field(default_factory=LimitationsDetails)
    methodology: str = ""
    result: str = ""
    limitations: str = ""
    relevance: str = ""
    evidence: list[EvidenceItem] = Field(default_factory=list)


_SECTION_HEADING_MAP = {
    "abstract": "abstract",
    "summary": "abstract",
    "background": "background",
    "context": "background",
    "introduction": "background",
    "purpose": "aim",
    "objective": "aim",
    "objectives": "aim",
    "aim": "aim",
    "aims": "aim",
    "method": "methods",
    "methods": "methods",
    "methodology": "methods",
    "materials and methods": "methods",
    "material and methods": "methods",
    "patients and methods": "methods",
    "subjects and methods": "methods",
    "study design": "methods",
    "design/methodology/approach": "methods",
    "design": "methods",
    "experimental": "methods",
    "experimental setup": "methods",
    "experimental procedures": "methods",
    "data and methods": "methods",
    "participants and methods": "methods",
    "statistical analysis": "methods",
    "result": "results",
    "results": "results",
    "finding": "results",
    "findings": "results",
    "main results": "results",
    "outcomes": "results",
    "limitation": "limitations",
    "limitations": "limitations",
    "study limitations": "limitations",
    "methodological limitations": "limitations",
    "strengths and limitations": "limitations",
    "limitations and strengths": "limitations",
    "limitations and future work": "limitations",
    "research limitations/implications": "limitations",
    "threats to validity": "limitations",
    "discussion": "discussion",
    "discussion and limitations": "discussion",
    "discussion and conclusions": "discussion",
    "interpretation": "discussion",
    "conclusion": "conclusion",
    "conclusions": "conclusion",
    "conclusion and future work": "conclusion",
    "conclusions and future work": "conclusion",
    "practical implications": "conclusion",
    "implications": "conclusion",
    "significance": "conclusion",
    "originality/value": "conclusion",
    "references": "ignore",
    "bibliography": "ignore",
    "acknowledgments": "ignore",
    "acknowledgements": "ignore",
    "funding": "ignore",
    "conflict of interest": "ignore",
    "conflicts of interest": "ignore",
    "declarations": "ignore",
    "ethics statement": "ignore",
}

_HEADING_NAMES_PATTERN = "|".join(
    sorted((re.escape(k) for k in _SECTION_HEADING_MAP.keys()), key=len, reverse=True)
)
_INLINE_HEADING_RE = re.compile(
    rf"(?:(?<=^)|(?<=[\n\r])|(?<=[.!?]\s))(?P<label>{_HEADING_NAMES_PATTERN})\s*[:\-]\s+",
    re.IGNORECASE,
)
_STANDALONE_HEADING_RE = re.compile(
    rf"^\s*(?:\d+(?:\.\d+)*\.?\s+)?(?P<label>{_HEADING_NAMES_PATTERN})\s*:?\s*$",
    re.IGNORECASE,
)

# Outcome / measured result patterns (must NOT leak into methodology)
_METRIC_WITH_VALUE_RE = re.compile(
    r"(?:"
    r"\b(?:accuracy|acc|auc|auroc|roc[\s\-]?auc|auprc|f1[\-\s]?score|f1|precision|recall|"
    r"sensitivity|specificity|mae|rmse|mse|r2|r\^2|r²|bleu|rouge|map|ndcg|dice|iou|"
    r"kappa|c[\-\s]?index|concordance|odds ratio|hazard ratio|risk ratio|effect size|"
    r"correlation|pearson|spearman)\b"
    r"\s*(?:of|was|were|is|are|reached|achieved|attained|exceeded|improved\s+to|[=:≈<>≤≥])?\s*"
    r"[\(\[]?\s*(?:[=:]\s*)?\d+(?:\.\d+)?\s*%?"
    r"|\(\s*(?:auc|auroc|f1|acc|accuracy|sensitivity|specificity|r2|hr|or|rr|p)\s*[=:<>≤≥]\s*[^)]{1,24}\)"
    r"|\bp\s*[<≤=>]\s*0?\.\d+"
    r"|\b95%\s*(?:ci|confidence interval)\b"
    r")",
    re.IGNORECASE,
)
_OUTCOME_VERB_RE = re.compile(
    r"\b(?:achieved|attained|reached|yielded|obtained|outperformed|surpassed|"
    r"emerged as the best|highest performance|superior predictive accuracy|"
    r"reduced by|increased by|improved by|statistically significant|"
    r"findings indicate|results show|results demonstrate|results reveal|"
    r"evaluation of .* reveals|was significantly higher|was significantly lower|"
    r"identified key predictors)\b",
    re.IGNORECASE,
)
_METRIC_DEF_CUE_RE = re.compile(
    r"\b(?:assessed using|evaluated using|evaluated with|measured using|measured by|"
    r"evaluated in terms of|evaluation metrics|performance metrics|primary outcome|"
    r"secondary outcome|endpoints? (?:were|included)|assessed via|quantified using)\b",
    re.IGNORECASE,
)
_AIM_START_RE = re.compile(
    r"^\s*(?:(?:this|the) (?:study|paper|work|article|research) (?:aims?|seeks?|investigates?|examines?|explores?|evaluates?|focuses?)|"
    r"the (?:aim|objective|purpose|goal) of (?:this|the) (?:study|paper|research)|"
    r"we (?:aim(?:ed)?|seek|sought|investigate[d]?|examine[d]?) to|"
    r"here,?\s+we (?:investigate|examine|explore))\b",
    re.IGNORECASE,
)
_LIMITATION_RE = re.compile(
    r"\b(?:"
    r"limitations?\s+(?:of\s+(?:this|our|the)\s+(?:study|work|paper|analysis|review|method|approach|model)|"
    r"include|remain|are|were|is|was|should be noted)"
    r"|(?:this|our|the)\s+(?:study|work|analysis|review|trial|cohort)\s+(?:has|had|is|was|remains?)?\s*"
    r"(?:several|some|certain|a\s+few|notable|key|main|major)?\s*(?:limitations?|limited|constrained|subject\s+to)"
    r"|(?:notable|major|main|key|primary|potential|important|acknowledged|several|some)\s+limitations?"
    r"|(?:was|were|is|are|remains?)\s+limited\s+(?:by|to)\b"
    r"|\bdrawbacks?\b|\bshortcomings?\b|\bweaknesses?\b|\bcaveats?\b"
    r"|(?:subject|prone|vulnerable)\s+to\s+(?:[a-z]+\s+)?bias"
    r"|\b(?:selection|recall|information|reporting|measurement|observer|publication|attrition)\s+bias\b"
    r"|\b(?:small\s+sample(?:\s+size)?|small\s+cohort|underpowered|insufficient\s+power)\b"
    r"|\b(?:single[\-\s]?(?:center|centre|institution|region|site))\b"
    r"|\b(?:retrospective\s+(?:nature|design)|cross[\-\s]sectional\s+(?:nature|design))\b"
    r"|\b(?:cannot\s+establish\s+causality|precludes?\s+causal\s+inference|causal\s+inference\s+cannot\s+be)\b"
    r"|\b(?:unmeasured|residual)\s+confounding\b"
    r"|\b(?:missing\s+data|incomplete\s+records|loss\s+to\s+follow[\-\s]up)\b.*?\b(?:limit|bias|affect|constraint|challenge)"
    r"|\b(?:lacks?|lack\s+of|absence\s+of)\s+(?:external|prospective|long[\-\s]term)\s+validation\b"
    r"|\b(?:requires?|warrants?|needs?)\s+(?:further|external|prospective|independent)\s+validation\b"
    r"|\b(?:limits?|limited|restricts?)\s+(?:the\s+)?(?:generalizability|external\s+validity|transferability)\b"
    r"|\b(?:may\s+not\s+generalize|cannot\s+be\s+generalized|limited\s+generalizability)\b"
    r"|\bheterogeneity\s+across\s+studies\b"
    r"|\bthreats?\s+to\s+(?:internal|external|construct|conclusion)?\s*validity\b"
    r")\b",
    re.IGNORECASE,
)
_PRIOR_WORK_LIMITATION_RE = re.compile(
    r"^\s*(?:previous|prior|existing|earlier|traditional|conventional|past|many|most)\s+"
    r"(?:studies|work|works|research|methods|models|approaches|literature|efforts)\b",
    re.IGNORECASE,
)
_MITIGATION_STEP_RE = re.compile(
    r"^\s*to\s+(?:mitigate|address|overcome|reduce|prevent|avoid|control|account\s+for|handle|minimize)\b",
    re.IGNORECASE,
)
_AMBIGUOUS_LIMITATION_PHRASE_RE = re.compile(
    r"\b(?:seeking\s+to\s+understand\s+how\s+data\s+limitations|"
    r"(?:address|addresses|addressing|overcome|overcomes|overcoming|mitigate|mitigating)\s+(?:the\s+)?limitations?\s+of)\b",
    re.IGNORECASE,
)
_PURE_STRENGTH_RE = re.compile(
    r"^\s*(?:a\s+(?:major|key|main|important|notable)|the\s+(?:major|key|main))\s+strengths?\b",
    re.IGNORECASE,
)
_SELF_REF_LIMITATION_RE = re.compile(
    r"\b(?:this|our)\s+(?:study|work|analysis|paper|trial|cohort|review)(?:'s)?\b",
    re.IGNORECASE,
)
_FABRICATED_BOILERPLATE_RE = re.compile(
    r"(?:evaluation scope constrained to tested benchmark datasets|"
    r"requires domain generalization|"
    r"experimental framework and computational methodology detailed in the manuscript|"
    r"demonstrated performance gains and empirical validation on standard benchmarks)",
    re.IGNORECASE,
)
_RELEVANCE_RE = re.compile(
    r"\b(?:offers? a (?:valuable|promising|generalizable|practical|scalable)|"
    r"provides? insights?|implications for|contributes? to|clinical (?:utility|practice|screening)|"
    r"policy implications|broader (?:risk )?screening|valuable for|supports? clinical decision|"
    r"in conclusion|conclude that|significance|practical application)\b",
    re.IGNORECASE,
)

# Methodology slot patterns across disciplines (not ML-only)
_STUDY_DESIGN_RE = re.compile(
    r"\b(?:randomized controlled trial|randomised controlled trial|double[\-\s]blind|"
    r"single[\-\s]blind|placebo[\-\s]controlled|cohort study|retrospective(?:ly)?|"
    r"prospective(?:ly)?|cross[\-\s]sectional|case[\-\s]control|quasi[\-\s]experimental|"
    r"difference[\-\s]in[\-\s]differences|systematic review|meta[\-\s]analysis|prisma|"
    r"longitudinal|mixed[\-\s]methods?|qualitative (?:study|design|analysis)|"
    r"ethnograph(?:y|ic)|case study|observational study|ablation study|"
    r"comparative (?:study|evaluation|analysis)|two primary model variations were compared|"
    r"in vitro|in vivo|simulation study|factorial design|crossover trial)\b",
    re.IGNORECASE,
)
_DATASET_SOURCE_RE = re.compile(
    r"(?:"
    r"\b(?:data from|dataset from|records from|obtained from|extracted from|retrieved from|"
    r"collected from|drawn from|sourced from|databases? searched|searched)\s+(?P<source>[^.;]{3,80}?)(?=\s+(?:were|was|are|is|to|and\s+(?:filtered|preprocessed|analyzed|analysed))|[.;,]|$)"
    r"|\b(?P<named>uk biobank|mimic[\-\s]?(?:iii|iv)|nhanes|seer|pubmed|medline|scopus|"
    r"web of science|embase|cochrane|imagenet|cifar|satusehat[^,.;]*)\b"
    r")",
    re.IGNORECASE,
)
_SAMPLE_SIZE_RE = re.compile(
    r"\b(?:"
    r"\d+(?:[.,]\d+)?\s*(?:million|thousand|billion)?\s+"
    r"(?:adult\s+health\s+records|health\s+records|electronic\s+health\s+records|patients|"
    r"participants|subjects|individuals|respondents|adults|children|samples|specimens|"
    r"records|studies|articles|trials|hospitals|centers|centres|clinics|counties|"
    r"interviews|images|scans|observations|cases|controls|documents)"
    r"|n\s*=\s*\d+(?:,\d{3})*"
    r")\b",
    re.IGNORECASE,
)
_FEATURES_RE = re.compile(
    r"\b(?:features?|predictors?|variables?|covariates?|biomarkers?|demographics?|"
    r"incorporating [^.;,]{3,60}|excluding [^.;,]{3,60}|inputs?|exposures?|"
    r"anthropometric|clinical|lifestyle|socioeconomic|imaging|electrocardiogram|genomic)\b",
    re.IGNORECASE,
)
_PREPROCESSING_RE = re.compile(
    r"\b(?:preprocess(?:ed|ing)|filtered|cleaning|cleaned|imput(?:ed|ation)|"
    r"normaliz(?:ed|ation)|standardiz(?:ed|ation)|smote|oversampl(?:ed|ing)|"
    r"undersampl(?:ed|ing)|resampl(?:ed|ing)|tokeniz(?:ed|ation)|"
    r"feature selection|dimensionality reduction|outlier removal|artifact removal|"
    r"bandpass|missing[\-\s]value|encoded|one[\-\s]hot)\b",
    re.IGNORECASE,
)
_ALGORITHMS_METHODS_RE = re.compile(
    r"\b(?:xgboost|lightgbm|catboost|random forest|logistic regression|linear regression|"
    r"support vector machine|svm|neural network|deep learning|convolutional|cnn|lstm|"
    r"transformer|bert|gpt|decision tree|gradient boosting|naive bayes|k[\-\s]nearest|"
    r"cox proportional hazards|kaplan[\-\s]meier|anova|manova|t[\-\s]test|chi[\-\s]square|"
    r"mixed[\-\s]effects|propensity score|panel regression|instrumental variable|"
    r"shap(?:ley)? analysis|lime|pca|principal component|clustering|k[\-\s]means|"
    r"random[\-\s]effects meta[\-\s]analysis|thematic analysis|thematic coding|"
    r"grounded theory|content analysis|semi[\-\s]structured interviews?|focus groups?|"
    r"archival analysis|textual analysis|spectroscopy|chromatography|x[\-\s]ray diffraction|xrd|"
    r"scanning electron microscopy|sem|pcr|rt[\-\s]pcr|elisa|western blot|flow cytometry|"
    r"mri|fmri|finite element|molecular dynamics|density functional theory|dft)\b",
    re.IGNORECASE,
)
_VALIDATION_RE = re.compile(
    r"\b(?:\d+[\-\s]fold cross[\-\s]validation|k[\-\s]fold|cross[\-\s]validation|"
    r"train[\-\s]?test split|training and (?:test|validation)|external validation|"
    r"internal validation|hold[\-\s]?out|stratified split|bootstrapp?(?:ing|ed)?|"
    r"leave[\-\s]one[\-\s]out|hyperparameter tuning|grid search|bayesian optimization|"
    r"sensitivity analysis|triangulation|inter[\-\s]rater reliability|member checking)\b",
    re.IGNORECASE,
)
_METRICS_NAMES_RE = re.compile(
    r"\b(?:area under the (?:receiver operating characteristic )?curve|roc[\-\s]?auc|auc|"
    r"auprc|sensitivity|specificity|accuracy|f1[\-\s]?score|precision|recall|"
    r"rmse|mae|mse|r[\-\s]?squared|r²|c[\-\s]?index|cohen'?s kappa|i²|"
    r"hazard ratio|odds ratio|bleu|rouge|perplexity|dice similarity|iou|"
    r"positive predictive value|negative predictive value|calibration|brier score)\b",
    re.IGNORECASE,
)

_GENERIC_METHODOLOGY_CUES = re.compile(
    r"\b(?:we propose|we developed|we develop|we used|we use|we applied|we apply|"
    r"we conducted|we performed|we implemented|we trained|we evaluated|assessed using|"
    r"measured using|was conducted|were analyzed|were analysed|were collected|"
    r"selected for (?:further|in[\-\s]depth)|to mitigate (?:potential )?bias|"
    r"protocol|methodology|method|framework|architecture|pipeline|experiment(?:al)?)\b",
    re.IGNORECASE,
)


def extract_pdf_pages(pdf_bytes: bytes, max_pages: int = 40) -> list[dict]:
    """Extracts text per page (1-indexed) from a PDF up to max_pages."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(pdf_bytes))
        pages = []
        for idx, page in enumerate(reader.pages[:max_pages]):
            page_text = (page.extract_text() or "").strip()
            if page_text:
                pages.append({"page": idx + 1, "text": page_text})
        return pages
    except Exception as e:
        print("PDF extraction error:", e)
        return []


def extract_text_from_pdf(pdf_bytes: bytes) -> str:
    pages = extract_pdf_pages(pdf_bytes)
    return "\n\n".join(p["text"] for p in pages)


def _split_sentences(text: str) -> list[str]:
    if not text:
        return []
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return []

    # Protect common academic abbreviations and decimal numbers from sentence splitting
    protected = cleaned
    placeholders = {}

    def _protect(pattern: str, src: str) -> str:
        def _repl(m):
            key = f"__PROT_{len(placeholders)}__"
            placeholders[key] = m.group(0)
            return key
        return re.sub(pattern, _repl, src)

    protected = _protect(r"\b(?:et al|e\.g|i\.e|vs|Dr|Prof|Fig|Eq|Ref|Tab|No|Vol|approx)\.", protected)
    protected = _protect(r"\b[A-Z]\.", protected)
    protected = _protect(r"\d+\.\d+", protected)

    raw_parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(\[\"])", protected)
    sentences = []
    for part in raw_parts:
        restored = part
        for k, v in placeholders.items():
            restored = restored.replace(k, v)
        restored = restored.strip()
        if len(restored) >= 4:
            sentences.append(restored)
    return sentences


def _parse_segments(text: str, pages: Optional[list[dict]] = None, default_section: str = "Abstract") -> list[dict]:
    """Splits document into {section, category, page, text} segments."""
    segments = []
    blocks = pages if pages else [{"page": None, "text": text or ""}]

    current_section = default_section
    current_cat = _SECTION_HEADING_MAP.get(default_section.lower(), "unknown")

    for block in blocks:
        page_num = block.get("page")
        raw_text = (block.get("text") or "").strip()
        if not raw_text:
            continue

        # Check for standalone line headings (common in PDFs & structured pastes)
        lines = raw_text.splitlines()
        chunk_lines = []

        def _flush_chunk(buf: list[str], sec: str, cat: str, pg: Optional[int]):
            joined = " ".join(line.strip() for line in buf if line.strip()).strip()
            if not joined or cat == "ignore":
                return
            # Also split any inline structured headings like "Methods: ... Results: ..."
            matches = list(_INLINE_HEADING_RE.finditer(joined))
            if not matches:
                segments.append({"section": sec, "category": cat, "page": pg, "text": joined})
                return
            pos = 0
            if matches[0].start() > 0:
                prefix = joined[:matches[0].start()].strip()
                if prefix:
                    segments.append({"section": sec, "category": cat, "page": pg, "text": prefix})
            for idx, m in enumerate(matches):
                lbl = m.group("label").strip()
                end = matches[idx + 1].start() if idx + 1 < len(matches) else len(joined)
                body = joined[m.end():end].strip()
                lbl_cat = _SECTION_HEADING_MAP.get(lbl.lower(), cat)
                if body and lbl_cat != "ignore":
                    segments.append({"section": lbl.title(), "category": lbl_cat, "page": pg, "text": body})

        for line in lines:
            m_head = _STANDALONE_HEADING_RE.match(line)
            if m_head:
                _flush_chunk(chunk_lines, current_section, current_cat, page_num)
                chunk_lines = []
                lbl = m_head.group("label").strip()
                current_section = lbl.title()
                current_cat = _SECTION_HEADING_MAP.get(lbl.lower(), "unknown")
            else:
                chunk_lines.append(line)
        _flush_chunk(chunk_lines, current_section, current_cat, page_num)

    return segments


def _contains_measured_outcome(sentence: str) -> bool:
    if not sentence:
        return False
    if _METRIC_WITH_VALUE_RE.search(sentence):
        return True
    if _OUTCOME_VERB_RE.search(sentence) and not _METRIC_DEF_CUE_RE.search(sentence):
        return True
    return False


def _is_metric_definition_sentence(sentence: str) -> bool:
    return bool(_METRIC_DEF_CUE_RE.search(sentence) and not _METRIC_WITH_VALUE_RE.search(sentence))


def _extract_method_clauses_from_mixed_sentence(sentence: str) -> list[str]:
    """Pulls explicit analytical method names from a sentence that also reports outcomes."""
    found = []
    for m in _ALGORITHMS_METHODS_RE.finditer(sentence):
        token = m.group(0).strip()
        if token.lower() not in {f.lower() for f in found}:
            found.append(token)
    return found


def _dedupe_join(items: list[str], sep: str = " ") -> str:
    seen = set()
    out = []
    for item in items:
        s = item.strip()
        if not s:
            continue
        norm = re.sub(r"\s+", " ", s.lower())
        if norm in seen:
            continue
        seen.add(norm)
        out.append(s)
    return sep.join(out)


def _strip_outcomes_from_methodology(methodology_text: str) -> tuple[str, list[str]]:
    """Removes sentences containing measured accuracy/AUC/F1/p-values from methodology."""
    if not methodology_text:
        return "", []
    kept = []
    moved_outcomes = []
    for sent in _split_sentences(methodology_text):
        if _contains_measured_outcome(sent):
            moved_outcomes.append(sent)
        else:
            kept.append(sent)
    return _dedupe_join(kept), moved_outcomes


def _collect_slot_matches(segments: list[dict]) -> tuple[MethodologyDetails, dict, list[EvidenceItem]]:
    """Extracts structured methodology slots, categorized sentences, and supporting evidence."""
    details = MethodologyDetails()
    slot_values: dict[str, list[str]] = {
        "study_design": [],
        "dataset_and_source": [],
        "sample_size": [],
        "input_features": [],
        "preprocessing": [],
        "algorithms_or_methods": [],
        "training_and_validation": [],
        "evaluation_metrics": [],
    }
    categorized = {
        "aim": [],
        "methods": [],
        "results": [],
        "limitations": [],  # list of (priority, seq, sent, sec, pg)
        "relevance": [],
    }
    evidence: list[EvidenceItem] = []

    def _add_evidence(
        field: str,
        sent: str,
        sec: Optional[str],
        pg: Optional[int],
        source_type: Optional[str] = None,
    ):
        if len(evidence) >= 20:
            return
        if any(e.field == field and e.quote == sent for e in evidence):
            return
        evidence.append(
            EvidenceItem(field=field, quote=sent, section=sec, page=pg, source_type=source_type)
        )

    seq_counter = 0
    for seg in segments:
        sec = seg["section"]
        cat = seg["category"]
        pg = seg["page"]
        for sent in _split_sentences(seg["text"]):
            seq_counter += 1
            is_aim = bool(_AIM_START_RE.match(sent))
            has_outcome = _contains_measured_outcome(sent)
            is_metric_def = _is_metric_definition_sentence(sent)
            is_rel = bool(_RELEVANCE_RE.search(sent) or cat == "conclusion")

            # Determine if sentence explicitly states a limitation of THIS study
            is_ambiguous_or_prior = bool(
                _PRIOR_WORK_LIMITATION_RE.search(sent)
                or _MITIGATION_STEP_RE.search(sent)
                or _AMBIGUOUS_LIMITATION_PHRASE_RE.search(sent)
            )
            is_explicit_limit = False
            limit_priority = 3
            if cat == "limitations":
                if not (_PURE_STRENGTH_RE.match(sent) and not _LIMITATION_RE.search(sent)) and not is_ambiguous_or_prior:
                    is_explicit_limit = True
                    limit_priority = 0
            elif not is_ambiguous_or_prior and _LIMITATION_RE.search(sent):
                if cat in ("background", "aim") or is_aim:
                    if _SELF_REF_LIMITATION_RE.search(sent):
                        is_explicit_limit = True
                        limit_priority = 3
                elif cat == "discussion":
                    is_explicit_limit = True
                    limit_priority = 1
                elif cat == "conclusion":
                    is_explicit_limit = True
                    limit_priority = 2
                elif not is_rel:
                    is_explicit_limit = True
                    limit_priority = 3

            has_method_signal = any([
                _STUDY_DESIGN_RE.search(sent),
                _DATASET_SOURCE_RE.search(sent),
                _SAMPLE_SIZE_RE.search(sent),
                _PREPROCESSING_RE.search(sent),
                _ALGORITHMS_METHODS_RE.search(sent),
                _VALIDATION_RE.search(sent),
                is_metric_def,
                _GENERIC_METHODOLOGY_CUES.search(sent),
            ])

            # 1. Classify sentence cleanly (strictly separate measured outcomes from methodology)
            if is_explicit_limit and not (cat == "results" and has_outcome):
                categorized["limitations"].append((limit_priority, seq_counter, sent, sec, pg))
            elif has_outcome:
                categorized["results"].append(sent)
                _add_evidence("result", sent, sec, pg)
                # Preserve explicit analytical method names (e.g., SHAP analysis) into slot without outcome text
                for method_tok in _extract_method_clauses_from_mixed_sentence(sent):
                    slot_values["algorithms_or_methods"].append(method_tok)
            elif cat == "results" and not has_method_signal:
                categorized["results"].append(sent)
                _add_evidence("result", sent, sec, pg)
            elif is_aim and not has_method_signal:
                categorized["aim"].append(sent)
            elif (cat == "methods" or has_method_signal) and not is_rel:
                categorized["methods"].append(sent)
                _add_evidence("methodology", sent, sec, pg)
            elif is_rel:
                categorized["relevance"].append(sent)
                _add_evidence("relevance", sent, sec, pg)
            elif cat == "background" and is_aim:
                categorized["aim"].append(sent)

            # 2. Populate explicit methodology sub-slots ONLY from non-outcome method/sample/data sentences
            if (not has_outcome or is_metric_def) and not is_aim:
                if _STUDY_DESIGN_RE.search(sent):
                    slot_values["study_design"].append(sent)
                m_ds = _DATASET_SOURCE_RE.search(sent)
                if m_ds:
                    ds_val = (m_ds.groupdict().get("source") or m_ds.groupdict().get("named") or m_ds.group(0)).strip(" .,:;")
                    if ds_val:
                        slot_values["dataset_and_source"].append(ds_val)
                for m_ss in _SAMPLE_SIZE_RE.finditer(sent):
                    slot_values["sample_size"].append(m_ss.group(0).strip())
                if _FEATURES_RE.search(sent) and not is_rel:
                    slot_values["input_features"].append(sent)
                if _PREPROCESSING_RE.search(sent):
                    slot_values["preprocessing"].append(sent)
                for m_alg in _ALGORITHMS_METHODS_RE.finditer(sent):
                    slot_values["algorithms_or_methods"].append(m_alg.group(0).strip())
                if _VALIDATION_RE.search(sent):
                    slot_values["training_and_validation"].append(sent)
                if is_metric_def or (_METRICS_NAMES_RE.search(sent) and not has_outcome):
                    for m_met in _METRICS_NAMES_RE.finditer(sent):
                        slot_values["evaluation_metrics"].append(m_met.group(0).strip())

    # Sort limitation candidates by section priority (Limitations -> Discussion -> Conclusion -> Abstract/body)
    categorized["limitations"].sort(key=lambda item: (item[0], item[1]))
    prioritized_limit_sents = []
    for _, _, lim_sent, lim_sec, lim_pg in categorized["limitations"]:
        if lim_sent not in prioritized_limit_sents:
            prioritized_limit_sents.append(lim_sent)
            _add_evidence("limitations", lim_sent, lim_sec, lim_pg, source_type="author_reported")
    categorized["limitations"] = prioritized_limit_sents

    def _summarize_slot(key: str, max_items: int = 3, sep: str = "; ") -> Optional[str]:
        vals = slot_values[key]
        if not vals:
            return None
        deduped = []
        seen = set()
        for v in vals:
            norm = re.sub(r"\s+", " ", v.lower().strip())
            if norm not in seen:
                seen.add(norm)
                deduped.append(v.strip())
        return sep.join(deduped[:max_items])

    details = MethodologyDetails(
        study_design=_summarize_slot("study_design", max_items=2, sep=" "),
        dataset_and_source=_summarize_slot("dataset_and_source", max_items=2),
        sample_size=_summarize_slot("sample_size", max_items=3),
        input_features=_summarize_slot("input_features", max_items=2, sep=" "),
        preprocessing=_summarize_slot("preprocessing", max_items=2, sep=" "),
        algorithms_or_methods=_summarize_slot("algorithms_or_methods", max_items=8, sep=", "),
        training_and_validation=_summarize_slot("training_and_validation", max_items=2, sep=" "),
        evaluation_metrics=_summarize_slot("evaluation_metrics", max_items=6, sep=", "),
    )
    return details, categorized, evidence


_EMPTY_LIMITATION_SENTINELS_RE = re.compile(
    r"^(?:none|n/?a|not\s+(?:applicable|stated|reported|mentioned|specified|available)|"
    r"not\s+explicitly\s+reported\s+in\s+the\s+available\s+source\.?|"
    r"no\s+(?:explicit\s+)?limitations?\s+(?:stated|reported|found|mentioned|identified)\.?)$",
    re.IGNORECASE,
)


def _clean_limitation_text(text: Optional[str]) -> Optional[str]:
    val = (text or "").strip()
    if not val:
        return None
    if _EMPTY_LIMITATION_SENTINELS_RE.match(val):
        return None
    if _FABRICATED_BOILERPLATE_RE.search(val):
        return None
    return val


def validate_and_clean_extraction(
    extraction: StructuredExtraction,
    topic: str = "",
    field: str = "",
) -> StructuredExtraction:
    """
    Validates schema fields and enforces separation between methodology and measured outcomes,
    as well as academic integrity on author-reported vs AI-inferred vs unreported limitations.
    """
    cleaned_methodology, moved_outcomes = _strip_outcomes_from_methodology(extraction.methodology)
    if _FABRICATED_BOILERPLATE_RE.search(cleaned_methodology):
        cleaned_methodology = ""

    # Also sanitize methodology_details slots against measured outcomes
    details_dict = extraction.methodology_details.model_dump()
    for slot_key, slot_val in list(details_dict.items()):
        if not slot_val:
            details_dict[slot_key] = None
            continue
        if slot_key != "evaluation_metrics" and _METRIC_WITH_VALUE_RE.search(slot_val):
            cleaned_slot, _ = _strip_outcomes_from_methodology(slot_val)
            details_dict[slot_key] = cleaned_slot or None
        else:
            details_dict[slot_key] = str(slot_val).strip() or None

    cleaned_details = MethodologyDetails(**details_dict)

    result_parts = [s for s in _split_sentences(extraction.result)] if extraction.result else []
    for moved in moved_outcomes:
        if moved not in result_parts:
            result_parts.append(moved)
    cleaned_result = _dedupe_join(result_parts)
    if _FABRICATED_BOILERPLATE_RE.search(cleaned_result):
        cleaned_result = ""

    scope_label = {
        "full_text": "full text",
        "abstract": "abstract",
        "partial_text": "provided text",
        "image_ocr": "screenshot OCR",
        "metadata_only": "provided metadata",
    }.get(extraction.source_scope, "provided text")

    if not cleaned_methodology:
        cleaned_methodology = f"No explicit methodology details stated in the provided {scope_label}."
    if not cleaned_result:
        cleaned_result = f"No explicit empirical results stated in the provided {scope_label}."

    # Limitations separation & honesty rules
    lim_details = extraction.limitations_details
    author_reported = _clean_limitation_text(lim_details.author_reported)
    inferred_obs = _clean_limitation_text(lim_details.inferred_observations)
    fallback_lim = _clean_limitation_text(extraction.limitations)

    if not author_reported and not inferred_obs and fallback_lim:
        # Check if fallback_lim already contains an "AI-inferred observations:" marker
        m_inf = re.split(r"\bAI-inferred observations:\s*", fallback_lim, maxsplit=1, flags=re.IGNORECASE)
        if len(m_inf) == 2:
            author_reported = _clean_limitation_text(m_inf[0])
            inferred_obs = _clean_limitation_text(m_inf[1])
        else:
            author_reported = fallback_lim

    # Strip any ambiguous/prior-work/mitigation sentences from author_reported
    if author_reported:
        valid_lim_sents = [
            s for s in _split_sentences(author_reported)
            if not (
                _PRIOR_WORK_LIMITATION_RE.search(s)
                or _MITIGATION_STEP_RE.search(s)
                or _AMBIGUOUS_LIMITATION_PHRASE_RE.search(s)
            )
        ]
        author_reported = _dedupe_join(valid_lim_sents) or None

    if extraction.source_scope == "metadata_only" and not author_reported and not inferred_obs:
        lim_status = "source_unavailable"
        cleaned_limitations = "Source text unavailable: only bibliographic metadata was retrieved (no abstract or full text provided)."
    elif author_reported and inferred_obs:
        lim_status = "author_and_inferred"
        cleaned_limitations = f"{author_reported}\n\nAI-inferred observations: {inferred_obs}"
    elif author_reported:
        lim_status = "author_reported"
        cleaned_limitations = author_reported
    elif inferred_obs:
        lim_status = "inferred_only"
        cleaned_limitations = f"Not explicitly reported in the available source.\n\nAI-inferred observations: {inferred_obs}"
    else:
        lim_status = "none_reported"
        cleaned_limitations = "Not explicitly reported in the available source."

    cleaned_lim_details = LimitationsDetails(
        status=lim_status,
        author_reported=author_reported,
        inferred_observations=inferred_obs,
    )

    # Deduplicate relevance against sentences already placed in methodology, result, or limitations
    existing_norm = {
        re.sub(r"\s+", " ", s.lower().strip())
        for block in (cleaned_methodology, cleaned_result, author_reported or "")
        for s in _split_sentences(block)
    }
    rel_sents = [
        s for s in _split_sentences(extraction.relevance or "")
        if re.sub(r"\s+", " ", s.lower().strip()) not in existing_norm
    ]
    cleaned_relevance = _dedupe_join(rel_sents)
    if not cleaned_relevance:
        if topic or field:
            cleaned_relevance = f"Addresses {topic or field}" + (f" ({field})" if topic and field and topic.lower() != field.lower() else "") + "."
        else:
            cleaned_relevance = f"No explicit broader implications stated in the provided {scope_label}."

    # Keep only evidence items whose quote isn't empty and doesn't place a measured outcome under methodology
    cleaned_evidence = []
    for ev in extraction.evidence:
        q = (ev.quote or "").strip()
        if not q or _FABRICATED_BOILERPLATE_RE.search(q):
            continue
        if ev.field == "methodology" and _contains_measured_outcome(q):
            cleaned_evidence.append(
                EvidenceItem(field="result", quote=q, section=ev.section, page=ev.page, source_type=ev.source_type)
            )
        elif ev.field == "limitations" and (
            _PRIOR_WORK_LIMITATION_RE.search(q)
            or _MITIGATION_STEP_RE.search(q)
            or _AMBIGUOUS_LIMITATION_PHRASE_RE.search(q)
        ):
            continue
        else:
            cleaned_evidence.append(ev)

    return StructuredExtraction(
        source_scope=extraction.source_scope,
        extraction_method=extraction.extraction_method,
        page_count=extraction.page_count,
        methodology_details=cleaned_details,
        limitations_details=cleaned_lim_details,
        methodology=cleaned_methodology,
        result=cleaned_result,
        limitations=cleaned_limitations,
        relevance=cleaned_relevance,
        evidence=cleaned_evidence,
    )


def heuristic_extract_sections(
    text: str,
    abstract: str = "",
    pages: Optional[list[dict]] = None,
    source_scope: Optional[str] = None,
    topic: str = "",
    field: str = "",
) -> dict:
    """
    Structured, multi-discipline heuristic extraction from full text or abstract.
    Never invents missing methodology slots and strictly separates outcomes from methods.
    """
    if pages:
        segments = _parse_segments("", pages=pages, default_section="Body")
        inferred_scope = source_scope or ("full_text" if len(pages) >= 2 else "partial_text")
        page_count = len(pages)
    else:
        combined = "\n\n".join(part for part in (abstract, text) if part and part.strip()).strip()
        if not combined:
            structured = validate_and_clean_extraction(
                StructuredExtraction(
                    source_scope="metadata_only",
                    extraction_method="heuristic",
                ),
                topic=topic,
                field=field,
            )
            return {
                "methodology": structured.methodology,
                "result": structured.result,
                "limitations": structured.limitations,
                "relevance": structured.relevance,
                "extraction_details": structured.model_dump(),
            }
        has_body_headings = bool(
            re.search(r"(?:^|\n)\s*(?:\d+\.?\s+)?(?:methods|methodology|materials and methods|results|discussion)\s*[:\n]", combined, re.IGNORECASE)
            and len(combined) > 2500
        )
        inferred_scope = source_scope or ("full_text" if has_body_headings else "abstract")
        segments = _parse_segments(combined, pages=None, default_section="Abstract" if inferred_scope == "abstract" else "Body")
        page_count = None

    details, categorized, evidence = _collect_slot_matches(segments)

    meth_sentences = list(categorized["methods"])
    # If methods sentences missed an explicit algorithm found in a mixed sentence (like SHAP), append a concise factual note
    if details.algorithms_or_methods:
        for alg in [a.strip() for a in details.algorithms_or_methods.split(",") if a.strip()]:
            if alg.lower() == "shap analysis" and not any("shap" in m.lower() for m in meth_sentences):
                meth_sentences.append("SHAP analysis was conducted.")

    methodology_raw = _dedupe_join(meth_sentences[:6])
    result_raw = _dedupe_join(categorized["results"][:6])
    limitations_raw = _dedupe_join(categorized["limitations"][:4])

    relevance_parts = list(categorized["relevance"][:3])
    if not relevance_parts and categorized["aim"]:
        relevance_parts.append(categorized["aim"][0])
    relevance_raw = _dedupe_join(relevance_parts)

    structured = validate_and_clean_extraction(
        StructuredExtraction(
            source_scope=inferred_scope,
            extraction_method="heuristic",
            page_count=page_count,
            methodology_details=details,
            limitations_details=LimitationsDetails(
                status="author_reported" if limitations_raw else "none_reported",
                author_reported=limitations_raw or None,
                inferred_observations=None,
            ),
            methodology=methodology_raw,
            result=result_raw,
            limitations=limitations_raw,
            relevance=relevance_raw,
            evidence=evidence,
        ),
        topic=topic,
        field=field,
    )

    return {
        "methodology": structured.methodology,
        "result": structured.result,
        "limitations": structured.limitations,
        "relevance": structured.relevance,
        "extraction_details": structured.model_dump(),
    }


def ai_extract_with_gemini(
    text: str,
    image_bytes: bytes = None,
    mime_type: str = "image/png",
    source_scope: str = "abstract",
) -> dict:
    cfg = load_config()
    api_key = cfg.get("gemini_api_key", "").strip()
    if not api_key:
        return {}

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)

        prompt = f"""
You are a rigorous academic literature review extraction assistant.
Analyze ONLY the explicitly provided source material (text, abstract, full-text pages, or screenshot).
Source scope hint: "{source_scope}".

Rules:
1. Clearly separate methodology, results, limitations, and relevance.
2. Do NOT assume this is a machine learning paper. Adapt faithfully to any discipline (clinical trials, epidemiology, qualitative/social sciences, physics/chemistry, engineering, humanities, systematic reviews, etc.).
3. NEVER invent or infer missing methodological details. Set any unstated sub-field in "methodology_details" to null.
4. CRITICAL: Do NOT include achieved accuracy, AUC, F1-score, sensitivity/specificity numbers, p-values, effect sizes, or measured outcomes in "methodology" or "methodology_details". Those belong strictly in "result". Evaluation metric NAMES (without numbers) belong in "evaluation_metrics" / "methodology".
5. LIMITATIONS INTEGRITY:
   - Extract "author_reported_limitations" ONLY if the authors explicitly state limitations/constraints of their own study (prioritize Limitations, Discussion, and Conclusion sections in full text; in abstracts, extract ONLY if explicitly mentioned).
   - Do NOT confuse research aims ("seeking to understand how data limitations..."), prior-work critiques, or mitigation steps ("to mitigate bias...") with study limitations.
   - NEVER invent sample size restrictions, dataset limitations, bias, generalizability issues, or recommendations.
   - If no explicit limitations are reported by the authors, set "author_reported_limitations" to null.
   - Only include "inferred_limitations" if a concrete methodological constraint is directly evidenced in the provided text and NOT already stated by the authors; otherwise set "inferred_limitations" to null.
6. Prefer explicitly stated facts and include verbatim supporting quotes with section/page references where available.

Return ONLY pure valid JSON (no markdown code fences) matching this exact schema:
{{
  "title": "Exact paper title or null",
  "author": "Authors formatted as 'Author 1, Author 2 et al.' or null",
  "journal": "Publication venue / journal / conference or null",
  "year": "4-digit publication year or null",
  "doi": "DOI (e.g. 10.xxxx/xxxx) or null",
  "source_scope": "full_text | abstract | partial_text | image_ocr",
  "methodology_details": {{
    "study_design": "Explicitly stated study design or null",
    "dataset_and_source": "Explicitly stated dataset or data source or null",
    "sample_size": "Explicitly stated sample size / N or null",
    "input_features": "Explicitly stated input features / variables / exposures or null",
    "preprocessing": "Explicitly stated preprocessing / data cleaning techniques or null",
    "algorithms_or_methods": "Explicitly stated algorithms, statistical models, or experimental/qualitative methods or null",
    "training_and_validation": "Explicitly stated training, splitting, validation, or calibration procedures or null",
    "evaluation_metrics": "Explicitly stated metric names or endpoints (NO measured numeric outcomes) or null"
  }},
  "methodology": "Concise factual summary of methods/design/data/metrics ONLY (no achieved accuracy/AUC/F1/measured outcomes)",
  "result": "Concise factual summary of measured outcomes, quantitative metrics achieved, and empirical findings",
  "author_reported_limitations": "Only limitations explicitly stated by the paper's authors, or null if none stated",
  "inferred_limitations": "Only grounded methodological observations not stated by authors, or null",
  "limitations": "Combined summary if applicable, or '' if none stated",
  "relevance": "Stated contribution, clinical/practical/scientific significance, or implications",
  "evidence": [
    {{
      "field": "methodology | result | limitations | relevance",
      "source_type": "author_reported | inferred",
      "quote": "Verbatim supporting sentence/passage from the source",
      "section": "Section heading if known (e.g. Abstract, Methods, Results, Limitations, Discussion, Conclusion) or null",
      "page": 1
    }}
  ]
}}
"""

        contents = []
        if image_bytes:
            contents.append(types.Part.from_bytes(data=image_bytes, mime_type=mime_type))
        if text:
            contents.append(text[:45000])
        contents.append(prompt)

        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=contents,
        )

        resp_text = (response.text or "").strip()
        if resp_text.startswith("```"):
            resp_text = re.sub(r"^```[a-zA-Z]*\n", "", resp_text)
            resp_text = re.sub(r"\n```$", "", resp_text)

        return json.loads(resp_text)
    except Exception as e:
        print("Gemini extraction error:", e)
        return {}


def _build_validated_from_ai(
    ai_result: dict,
    fallback_heuristic: dict,
    source_scope: str,
    page_count: Optional[int],
    topic: str = "",
    field: str = "",
) -> dict:
    raw_details = ai_result.get("methodology_details") or {}
    if not isinstance(raw_details, dict):
        raw_details = {}

    details = MethodologyDetails(
        study_design=raw_details.get("study_design"),
        dataset_and_source=raw_details.get("dataset_and_source"),
        sample_size=raw_details.get("sample_size"),
        input_features=raw_details.get("input_features"),
        preprocessing=raw_details.get("preprocessing"),
        algorithms_or_methods=raw_details.get("algorithms_or_methods"),
        training_and_validation=raw_details.get("training_and_validation"),
        evaluation_metrics=raw_details.get("evaluation_metrics"),
    )

    evidence_items = []
    for raw_ev in ai_result.get("evidence") or []:
        if not isinstance(raw_ev, dict):
            continue
        f = raw_ev.get("field")
        q = (raw_ev.get("quote") or "").strip()
        if f in ("methodology", "result", "limitations", "relevance") and q:
            pg = raw_ev.get("page")
            try:
                pg_int = int(pg) if pg is not None else None
            except (TypeError, ValueError):
                pg_int = None
            src_type = raw_ev.get("source_type")
            if src_type not in ("author_reported", "inferred"):
                src_type = "author_reported" if f == "limitations" else None
            evidence_items.append(
                EvidenceItem(
                    field=f,
                    quote=q,
                    section=(raw_ev.get("section") or None),
                    page=pg_int,
                    source_type=src_type,
                )
            )

    if not evidence_items:
        fb_details = fallback_heuristic.get("extraction_details") or {}
        for raw_ev in fb_details.get("evidence") or []:
            evidence_items.append(EvidenceItem(**raw_ev))

    ai_scope = ai_result.get("source_scope")
    resolved_scope = ai_scope if ai_scope in ("full_text", "abstract", "partial_text", "image_ocr", "metadata_only") else source_scope

    author_rep_lim = (ai_result.get("author_reported_limitations") or "").strip() or None
    inferred_lim = (ai_result.get("inferred_limitations") or "").strip() or None
    raw_combined_lim = (ai_result.get("limitations") or "").strip()
    if not author_rep_lim and not inferred_lim and raw_combined_lim:
        author_rep_lim = raw_combined_lim

    # If AI returned author-reported limitations, require grounding via either an evidence quote
    # or an exact match in heuristic limitations; otherwise downgrade unsupported claims.
    lim_evidence_quotes = [e for e in evidence_items if e.field == "limitations"]
    if author_rep_lim and not lim_evidence_quotes and not _EMPTY_LIMITATION_SENTINELS_RE.match(author_rep_lim):
        fb_lim = ((fallback_heuristic.get("extraction_details") or {}).get("limitations_details") or {}).get("author_reported")
        if fb_lim:
            author_rep_lim = fb_lim
        else:
            # No supporting source passage was supplied for an author-reported claim
            if not inferred_lim and not _FABRICATED_BOILERPLATE_RE.search(author_rep_lim):
                inferred_lim = author_rep_lim
            author_rep_lim = None

    structured = validate_and_clean_extraction(
        StructuredExtraction(
            source_scope=resolved_scope,
            extraction_method="gemini",
            page_count=page_count,
            methodology_details=details,
            limitations_details=LimitationsDetails(
                author_reported=author_rep_lim,
                inferred_observations=inferred_lim,
            ),
            methodology=(ai_result.get("methodology") or "").strip(),
            result=(ai_result.get("result") or "").strip(),
            limitations=raw_combined_lim,
            relevance=(ai_result.get("relevance") or "").strip(),
            evidence=evidence_items,
        ),
        topic=topic,
        field=field,
    )
    return {
        "methodology": structured.methodology,
        "result": structured.result,
        "limitations": structured.limitations,
        "relevance": structured.relevance,
        "extraction_details": structured.model_dump(),
    }


def extract_paper_info(
    text: str = None,
    image_bytes: bytes = None,
    image_mime: str = "image/png",
    pdf_bytes: bytes = None,
    doi: str = None,
) -> dict:
    """
    Main multimodal extraction pipeline.
    Resolves bibliographic metadata & abstracts first, parses PDFs with page/section context,
    runs Gemini (if configured) or structured heuristic extraction, and validates every field.
    """
    pdf_pages = extract_pdf_pages(pdf_bytes) if pdf_bytes else []
    extracted_text = "\n\n".join(f"[Page {p['page']}]\n{p['text']}" for p in pdf_pages) if pdf_pages else (text or "").strip()

    # Resolve academic metadata early so DOI / text inputs can use fetched abstracts before extraction
    target_doi = doi or clean_doi(extracted_text)
    academic_meta = {}
    if target_doi and target_doi.startswith("10.") and "/" in target_doi:
        academic_meta = search_openalex_work(target_doi) or search_crossref(target_doi)
    elif extracted_text and not pdf_pages:
        first_line = extracted_text.split("\n")[0][:150]
        if first_line:
            academic_meta = search_openalex_work(first_line) or search_crossref(first_line)

    abstract = (academic_meta.get("abstract") or "").strip()

    if pdf_pages:
        source_scope = "full_text" if len(pdf_pages) >= 2 else "partial_text"
        corpus_for_ai = extracted_text
    elif image_bytes and not extracted_text and not abstract:
        source_scope = "image_ocr"
        corpus_for_ai = ""
    elif image_bytes and (extracted_text or abstract):
        source_scope = "abstract" if abstract else "image_ocr"
        corpus_for_ai = "\n\n".join(part for part in (abstract, extracted_text) if part)
    elif extracted_text:
        has_body_headings = bool(
            re.search(r"(?:^|\n)\s*(?:\d+\.?\s+)?(?:methods|methodology|materials and methods|results|discussion)\s*[:\n]", extracted_text, re.IGNORECASE)
            and len(extracted_text) > 2500
        )
        source_scope = "full_text" if has_body_headings else "abstract"
        corpus_for_ai = extracted_text if (len(extracted_text) >= len(abstract)) else abstract
    elif abstract:
        source_scope = "abstract"
        corpus_for_ai = abstract
    else:
        source_scope = "metadata_only"
        corpus_for_ai = ""

    ai_result = {}
    cfg = load_config()
    if cfg.get("gemini_api_key") and (corpus_for_ai or image_bytes):
        ai_result = ai_extract_with_gemini(
            text=corpus_for_ai,
            image_bytes=image_bytes,
            mime_type=image_mime,
            source_scope=source_scope,
        )

    # If image OCR / Gemini discovered a DOI or title we didn't have yet, resolve metadata now
    if not academic_meta and ai_result:
        discovered_doi = clean_doi(ai_result.get("doi") or "")
        if discovered_doi and discovered_doi.startswith("10.") and "/" in discovered_doi:
            academic_meta = search_openalex_work(discovered_doi) or search_crossref(discovered_doi)
        elif ai_result.get("title"):
            academic_meta = search_openalex_work(ai_result["title"]) or search_crossref(ai_result["title"])
        abstract = (academic_meta.get("abstract") or abstract or "").strip()

    heuristics = heuristic_extract_sections(
        text="" if pdf_pages else extracted_text,
        abstract=abstract,
        pages=pdf_pages if pdf_pages else None,
        source_scope=source_scope,
        topic=academic_meta.get("topic", ""),
        field=academic_meta.get("field", ""),
    )

    if ai_result and (ai_result.get("methodology") or ai_result.get("result")):
        sections = _build_validated_from_ai(
            ai_result=ai_result,
            fallback_heuristic=heuristics,
            source_scope=source_scope,
            page_count=len(pdf_pages) if pdf_pages else None,
            topic=academic_meta.get("topic", ""),
            field=academic_meta.get("field", ""),
        )
    else:
        sections = heuristics

    title = ai_result.get("title") or academic_meta.get("title") or (extracted_text.split("\n")[0] if extracted_text else "Untitled Paper")
    author = academic_meta.get("author") or ai_result.get("author") or "Unknown Authors"
    journal = academic_meta.get("journal") or ai_result.get("journal") or "Unknown Journal"
    year = academic_meta.get("year") or ai_result.get("year") or ""
    final_doi = academic_meta.get("doi") or target_doi or ai_result.get("doi") or ""
    issn = academic_meta.get("issn") or ""

    return {
        "title": str(title).strip(),
        "author": str(author).strip(),
        "journal": str(journal).strip(),
        "year": str(year).strip(),
        "doi": str(final_doi).strip(),
        "issn": str(issn).strip(),
        "issn_list": academic_meta.get("issn_list", []),
        "source_data": academic_meta.get("source_data", {}),
        "cited_by_count": academic_meta.get("cited_by_count", 0),
        "fwci": academic_meta.get("fwci"),
        "citation_percentile": academic_meta.get("citation_percentile"),
        "is_retracted": academic_meta.get("is_retracted", False),
        "is_oa": academic_meta.get("is_oa", False),
        "referenced_works_count": academic_meta.get("referenced_works_count", 0),
        "methodology": sections["methodology"],
        "result": sections["result"],
        "limitations": sections["limitations"],
        "relevance": sections["relevance"],
        "extraction_details": sections["extraction_details"],
        "abstract": abstract,
    }


def extract_sections_from_abstract(title: str, abstract: str, topic: str = "", field: str = "") -> dict:
    """Extracts validated structured Methodology, Result, Limitations, and Relevance from search result metadata."""
    cfg = load_config()
    clean_abs = (abstract or "").strip()
    heuristics = heuristic_extract_sections(
        text="",
        abstract=clean_abs,
        source_scope="abstract" if clean_abs else "metadata_only",
        topic=topic,
        field=field,
    )
    if cfg.get("gemini_api_key") and clean_abs:
        text_blob = f"Title: {title}\nTopic: {topic} ({field})\nAbstract: {clean_abs}".strip()
        ai_res = ai_extract_with_gemini(text=text_blob, source_scope="abstract")
        if ai_res and (ai_res.get("methodology") or ai_res.get("result")):
            return _build_validated_from_ai(
                ai_result=ai_res,
                fallback_heuristic=heuristics,
                source_scope="abstract",
                page_count=None,
                topic=topic,
                field=field,
            )
    return heuristics
