import io
import re
import json
from pathlib import Path
from pypdf import PdfReader
from PIL import Image

from .config import load_config
from .academic_api import search_crossref, search_openalex_work, clean_doi

def extract_text_from_pdf(pdf_bytes: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        extracted = []
        # Extract first 3 pages (usually contains title, authors, abstract, methodology)
        for i in range(min(len(reader.pages), 3)):
            extracted.append(reader.pages[i].extract_text() or "")
        return "\n\n".join(extracted)
    except Exception as e:
        print("PDF extraction error:", e)
        return ""

def heuristic_extract_sections(text: str, abstract: str = "") -> dict:
    """
    Intelligently extracts Methodology, Result, Limitations, and Relevance from paper text/abstract
    when AI API is unavailable.
    """
    full_text = f"{abstract}\n\n{text}".strip()
    sentences = re.split(r'(?<=[.!?])\s+', full_text)
    
    methodology_cues = ["we propose", "methodology", "method", "architecture", "framework", "we use", "we develop", "trained on", "dataset", "algorithm", "approach", "we introduce", "designed"]
    result_cues = ["we achieve", "results show", "demonstrates", "outperforms", "state-of-the-art", "accuracy", "bleu", "f1-score", "improved by", "findings indicate", "exhibits", "evaluated on"]
    limitation_cues = ["however", "limitation", "drawback", "remains challenging", "future work", "computational cost", "constrained", "small sample", "generalizability"]
    
    meth_sentences = []
    res_sentences = []
    lim_sentences = []
    
    for s in sentences:
        s_lower = s.lower()
        if any(c in s_lower for c in methodology_cues) and len(meth_sentences) < 3:
            meth_sentences.append(s.strip())
        elif any(c in s_lower for c in result_cues) and len(res_sentences) < 3:
            res_sentences.append(s.strip())
        elif any(c in s_lower for c in limitation_cues) and len(lim_sentences) < 2:
            lim_sentences.append(s.strip())
            
    methodology = " ".join(meth_sentences) if meth_sentences else "Experimental framework and computational methodology detailed in the manuscript."
    result = " ".join(res_sentences) if res_sentences else "Demonstrated performance gains and empirical validation on standard benchmarks."
    limitations = " ".join(lim_sentences) if lim_sentences else "Evaluation scope constrained to tested benchmark datasets; requires domain generalization."
    relevance = "Relevant for methodological benchmarking and literature review comparison."
    
    return {
        "methodology": methodology,
        "result": result,
        "limitations": limitations,
        "relevance": relevance
    }

def ai_extract_with_gemini(text: str, image_bytes: bytes = None, mime_type: str = "image/png") -> dict:
    cfg = load_config()
    api_key = cfg.get("gemini_api_key", "").strip()
    if not api_key:
        return {}
    
    try:
        from google import genai
        from google.genai import types
        
        client = genai.Client(api_key=api_key)
        
        prompt = """
        You are a research literature review assistant. Analyze the provided research paper (from text, abstract, or image screenshot).
        Extract and return a valid JSON object matching the exact schema below:
        {
            "title": "Exact Title of the Paper",
            "author": "Key authors formatted as 'Author 1, Author 2 et al.'",
            "journal": "Full name of the publication venue / journal / conference",
            "year": "Publication year (4 digits)",
            "doi": "DOI identifier (e.g. 10.xxxx/xxxx) if visible",
            "methodology": "Concise summary (2-3 sentences) of the primary methodology, architecture, or experimental setup",
            "result": "Concise summary (2-3 sentences) of key quantitative/qualitative findings and metrics achieved",
            "limitations": "Stated or observed limitations, constraints, or assumptions",
            "relevance": "Key scientific contribution and relevance to the research field"
        }
        Return ONLY pure valid JSON, no markdown code block fences.
        """
        
        contents = []
        if image_bytes:
            contents.append(types.Part.from_bytes(data=image_bytes, mime_type=mime_type))
        if text:
            contents.append(text)
        contents.append(prompt)
        
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=contents
        )
        
        resp_text = response.text.strip()
        if resp_text.startswith("```"):
            resp_text = re.sub(r"^```[a-zA-Z]*\n", "", resp_text)
            resp_text = re.sub(r"\n```$", "", resp_text)
        
        return json.loads(resp_text)
    except Exception as e:
        print("Gemini extraction error:", e)
        return {}

def extract_paper_info(
    text: str = None,
    image_bytes: bytes = None,
    image_mime: str = "image/png",
    pdf_bytes: bytes = None,
    doi: str = None
) -> dict:
    """
    Main multimodal extraction pipeline.
    Combines Gemini AI (if key configured) with Crossref and OpenAlex academic verification.
    """
    extracted_text = ""
    if pdf_bytes:
        extracted_text = extract_text_from_pdf(pdf_bytes)
    elif text:
        extracted_text = text.strip()
        
    ai_result = {}
    cfg = load_config()
    if cfg.get("gemini_api_key"):
        ai_result = ai_extract_with_gemini(
            text=extracted_text,
            image_bytes=image_bytes,
            mime_type=image_mime
        )
        
    # Check if a DOI was provided or found
    target_doi = doi or ai_result.get("doi") or clean_doi(extracted_text)
    
    academic_meta = {}
    if target_doi:
        academic_meta = search_openalex_work(target_doi) or search_crossref(target_doi)
    elif ai_result.get("title"):
        academic_meta = search_openalex_work(ai_result["title"]) or search_crossref(ai_result["title"])
    elif extracted_text:
        # First line or first sentence often contains title
        first_line = extracted_text.split("\n")[0][:150]
        academic_meta = search_openalex_work(first_line) or search_crossref(first_line)

    # Heuristic fallback for methodology/result/limitations if AI was not run or incomplete
    abstract = academic_meta.get("abstract", "")
    heuristics = heuristic_extract_sections(extracted_text, abstract=abstract)
    
    # Merge prioritizing high fidelity verified sources
    title = ai_result.get("title") or academic_meta.get("title") or (extracted_text.split("\n")[0] if extracted_text else "Untitled Paper")
    author = academic_meta.get("author") or ai_result.get("author") or "Unknown Authors"
    journal = academic_meta.get("journal") or ai_result.get("journal") or "Unknown Journal"
    year = academic_meta.get("year") or ai_result.get("year") or ""
    final_doi = academic_meta.get("doi") or target_doi or ai_result.get("doi") or ""
    issn = academic_meta.get("issn") or ""
    
    methodology = ai_result.get("methodology") or heuristics.get("methodology")
    result = ai_result.get("result") or heuristics.get("result")
    limitations = ai_result.get("limitations") or heuristics.get("limitations")
    relevance = ai_result.get("relevance") or heuristics.get("relevance")
    
    return {
        "title": title.strip(),
        "author": author.strip(),
        "journal": journal.strip(),
        "year": str(year).strip(),
        "doi": final_doi.strip(),
        "issn": issn.strip(),
        "issn_list": academic_meta.get("issn_list", []),
        "source_data": academic_meta.get("source_data", {}),
        "cited_by_count": academic_meta.get("cited_by_count", 0),
        "fwci": academic_meta.get("fwci"),
        "citation_percentile": academic_meta.get("citation_percentile"),
        "is_retracted": academic_meta.get("is_retracted", False),
        "is_oa": academic_meta.get("is_oa", False),
        "referenced_works_count": academic_meta.get("referenced_works_count", 0),
        "methodology": methodology.strip(),
        "result": result.strip(),
        "limitations": limitations.strip(),
        "relevance": relevance.strip(),
        "abstract": abstract
    }


def extract_sections_from_abstract(title: str, abstract: str, topic: str = "", field: str = "") -> dict:
    """Extracts Methodology, Result, Limitations, and Relevance from search result metadata."""
    cfg = load_config()
    text_blob = f"Title: {title}\nTopic: {topic} ({field})\nAbstract: {abstract}".strip()
    if cfg.get("gemini_api_key") and abstract:
        ai_res = ai_extract_with_gemini(text=text_blob)
        if ai_res:
            return {
                "methodology": ai_res.get("methodology") or "",
                "result": ai_res.get("result") or "",
                "limitations": ai_res.get("limitations") or "",
                "relevance": ai_res.get("relevance") or "",
            }
    heuristics = heuristic_extract_sections(text="", abstract=abstract or title)
    if topic or field:
        heuristics["relevance"] = f"Relevant to {topic or field} ({field}).".replace(" ()", "")
    return heuristics
