import html
import json
import re
import sqlite3
import urllib.parse
from typing import Optional

from .academic_api import (
    clean_doi,
    compute_query_relevance,
    matches_query_text,
    search_crossref,
    search_openalex_work,
    search_papers,
)
from .database import get_cached_public_paper, set_cached_public_paper
from .evaluator import format_percentile
from .rankings import RANKINGS_DB_PATH, lookup_core_conference, lookup_sjr_venue, search_venues

RESEARCH_CATEGORIES = [
    {
        "slug": "computer-science",
        "name": "Computer Science",
        "area": "Computer Science",
        "tagline": "Machine learning, foundation models, systems, security, and HCI research.",
        "queries": ["large language models reasoning", "federated learning privacy", "retrieval augmented generation"],
    },
    {
        "slug": "medicine",
        "name": "Medicine",
        "area": "Medicine",
        "tagline": "Clinical trials, predictive diagnostics, epidemiology, and translational medicine.",
        "queries": ["hypertension prediction machine learning", "clinical imaging triage transformer", "randomized controlled trial"],
    },
    {
        "slug": "biochemistry-genetics-molecular-biology",
        "name": "Biochemistry, Genetics & Molecular Biology",
        "area": "Biochemistry, Genetics and Molecular Biology",
        "tagline": "Genome engineering, structural biology, proteomics, and cellular pathways.",
        "queries": ["CRISPR gene editing clinical trials", "protein structure prediction", "single cell RNA sequencing"],
    },
    {
        "slug": "engineering",
        "name": "Engineering",
        "area": "Engineering",
        "tagline": "Robotics, control systems, energy grids, materials manufacturing, and signal processing.",
        "queries": ["autonomous robotics control", "battery thermal management", "smart grid optimization"],
    },
    {
        "slug": "environmental-science",
        "name": "Environmental Science",
        "area": "Environmental Science",
        "tagline": "Climate systems, carbon accounting, biodiversity, and sustainable water resources.",
        "queries": ["climate tipping points", "carbon capture lifecycle", "urban heat island mitigation"],
    },
    {
        "slug": "social-sciences",
        "name": "Social Sciences",
        "area": "Social Sciences",
        "tagline": "Public policy, education, governance, qualitative methods, and computational social science.",
        "queries": ["climate adaptation governance", "algorithmic fairness policy", "digital public health equity"],
    },
    {
        "slug": "economics-econometrics-finance",
        "name": "Economics, Econometrics & Finance",
        "area": "Economics, Econometrics and Finance",
        "tagline": "Causal inference, macroeconomics, labor markets, and empirical finance.",
        "queries": ["difference in differences causal inference", "central bank digital currency", "labor market automation"],
    },
    {
        "slug": "neuroscience",
        "name": "Neuroscience",
        "area": "Neuroscience",
        "tagline": "Neuroimaging, computational neuroscience, synaptic plasticity, and neurodegeneration.",
        "queries": ["fMRI functional connectivity", "brain computer interface decoding", "neurodegenerative biomarkers"],
    },
    {
        "slug": "energy",
        "name": "Energy",
        "area": "Energy",
        "tagline": "Solar photovoltaics, grid-scale storage, hydrogen catalysis, and decarbonization.",
        "queries": ["perovskite solar cell stability", "solid state lithium battery", "green hydrogen electrolysis"],
    },
    {
        "slug": "materials-science",
        "name": "Materials Science",
        "area": "Materials Science",
        "tagline": "2D nanomaterials, polymers, catalysis, and additive manufacturing.",
        "queries": ["atomic layer deposition thin films", "high entropy alloys", "solid electrolyte interface"],
    },
    {
        "slug": "mathematics",
        "name": "Mathematics",
        "area": "Mathematics",
        "tagline": "Optimization, stochastic processes, statistical theory, and numerical PDEs.",
        "queries": ["stochastic gradient optimization", "graph theory spectral bounds", "uncertainty quantification"],
    },
    {
        "slug": "physics-and-astronomy",
        "name": "Physics & Astronomy",
        "area": "Physics and Astronomy",
        "tagline": "Quantum computing, condensed matter, astrophysics, and optical physics.",
        "queries": ["quantum error correction", "gravitational wave detection", "topological insulators"],
    },
]

CURATED_COLLECTIONS = [
    {
        "slug": "foundation-models-llm-reasoning",
        "title": "Foundation Models & LLM Reasoning",
        "category_slug": "computer-science",
        "description": "Core transformer architectures, parameter-efficient fine-tuning, retrieval augmentation, and reasoning benchmarks.",
        "paper_slugs": [
            "attention-is-all-you-need",
            "chain-of-thought-prompting",
            "lora-low-rank-adaptation",
            "retrieval-augmented-generation",
        ],
    },
    {
        "slug": "clinical-ai-medical-informatics",
        "title": "Clinical AI & Medical Informatics",
        "category_slug": "medicine",
        "description": "Population-scale clinical risk prediction, diagnostic imaging, and protein structure breakthroughs.",
        "paper_slugs": [
            "hypertension-ml-indonesia",
            "alphafold-protein-structure",
            "diabetic-retinopathy-deep-learning",
            "chexnet-radiograph-pneumonia",
        ],
    },
    {
        "slug": "federated-learning-privacy",
        "title": "Federated Learning & Privacy-Preserving ML",
        "category_slug": "computer-science",
        "description": "Decentralized optimization and formal differential privacy guarantees for sensitive institutional data.",
        "paper_slugs": [
            "fedavg-communication-efficient",
            "deep-learning-differential-privacy",
            "fedprox-heterogeneous-networks",
        ],
    },
    {
        "slug": "crispr-gene-editing",
        "title": "CRISPR & Genome Engineering",
        "category_slug": "biochemistry-genetics-molecular-biology",
        "description": "Foundational RNA-guided endonuclease mechanisms, Cas12a systems, and precision prime editing.",
        "paper_slugs": [
            "crispr-programmable-rna-guided",
            "prime-editing-precise-genome",
            "cas12a-cpf1-genome-editing",
        ],
    },
    {
        "slug": "climate-systems-sustainability",
        "title": "Climate Systems & Sustainability",
        "category_slug": "environmental-science",
        "description": "Planetary boundaries, climate tipping thresholds, and nature-based mitigation pathways.",
        "paper_slugs": [
            "planetary-boundaries-safe-operating",
            "climate-tipping-points-exceeding",
            "natural-climate-solutions",
        ],
    },
]

CURATED_PAPERS = [
    {
        "slug": "attention-is-all-you-need",
        "title": "Attention Is All You Need",
        "author": "Ashish Vaswani, Noam Shazeer, Niki Parmar, Jakob Uszkoreit, Llion Jones et al.",
        "journal": "Advances in Neural Information Processing Systems",
        "year": "2017",
        "doi": "10.48550/arXiv.1706.03762",
        "category_slug": "computer-science",
        "collection_slug": "foundation-models-llm-reasoning",
        "topic": "Sequence Modeling & Transformers",
        "summary": "Introduces the Transformer architecture relying solely on self-attention mechanisms, replacing recurrence and convolutions for sequence transduction.",
    },
    {
        "slug": "chain-of-thought-prompting",
        "title": "Chain-of-Thought Prompting Elicits Reasoning in Large Language Models",
        "author": "Jason Wei, Xuezhi Wang, Dale Schuurmans, Maarten Bosma, Brian Ichter et al.",
        "journal": "Advances in Neural Information Processing Systems",
        "year": "2022",
        "doi": "10.48550/arXiv.2201.11903",
        "category_slug": "computer-science",
        "collection_slug": "foundation-models-llm-reasoning",
        "topic": "LLM Reasoning",
        "summary": "Demonstrates that generating intermediate reasoning steps improves arithmetic, commonsense, and symbolic reasoning in large language models.",
    },
    {
        "slug": "lora-low-rank-adaptation",
        "title": "LoRA: Low-Rank Adaptation of Large Language Models",
        "author": "Edward J. Hu, Yelong Shen, Phillip Wallis, Zeyuan Allen-Zhu, Yuanzhi Li et al.",
        "journal": "International Conference on Learning Representations",
        "year": "2022",
        "doi": "10.48550/arXiv.2106.09685",
        "category_slug": "computer-science",
        "collection_slug": "foundation-models-llm-reasoning",
        "topic": "Parameter-Efficient Fine-Tuning",
        "summary": "Freezes pre-trained model weights and injects trainable rank-decomposition matrices into Transformer layers to reduce adaptation memory.",
    },
    {
        "slug": "retrieval-augmented-generation",
        "title": "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks",
        "author": "Patrick Lewis, Ethan Perez, Aleksandra Piktus, Fabio Petroni, Vladimir Karpukhin et al.",
        "journal": "Advances in Neural Information Processing Systems",
        "year": "2020",
        "doi": "10.48550/arXiv.2005.11401",
        "category_slug": "computer-science",
        "collection_slug": "foundation-models-llm-reasoning",
        "topic": "Knowledge-Intensive NLP",
        "summary": "Combines parametric sequence-to-sequence models with non-parametric dense vector retrieval over external Wikipedia passages.",
    },
    {
        "slug": "hypertension-ml-indonesia",
        "title": "Prediction of Personalised Hypertension Using Machine Learning in Indonesian Population",
        "author": "SATUSEHAT IndonesiaKu Study Authors",
        "journal": "Journal of Medical Systems",
        "issn": "0148-5598",
        "year": "2025",
        "doi": "10.1007/s10916-025-02253-5",
        "category_slug": "medicine",
        "collection_slug": "clinical-ai-medical-informatics",
        "topic": "Hypertension Risk Prediction",
        "summary": "Compares gradient-boosted and linear models with and without personal hypertension history across 9.58 million adult health records from SATUSEHAT IndonesiaKu.",
    },
    {
        "slug": "alphafold-protein-structure",
        "title": "Highly accurate protein structure prediction with AlphaFold",
        "author": "John Jumper, Richard Evans, Alexander Pritzel, Tim Green, Michael Figurnov et al.",
        "journal": "Nature",
        "issn": "0028-0836",
        "year": "2021",
        "doi": "10.1038/s41586-021-03819-2",
        "category_slug": "medicine",
        "collection_slug": "clinical-ai-medical-informatics",
        "topic": "Structural Biology & Deep Learning",
        "summary": "Presents an attention-based neural network incorporating evolutionary, physical, and geometric constraints for atomic-accuracy protein folding.",
    },
    {
        "slug": "diabetic-retinopathy-deep-learning",
        "title": "Development and Validation of a Deep Learning Algorithm for Detection of Diabetic Retinopathy in Retinal Fundus Photographs",
        "author": "Varun Gulshan, Lily Peng, Marc Coram, Martin C. Stumpe, Derek Wu et al.",
        "journal": "JAMA",
        "issn": "0098-7484",
        "year": "2016",
        "doi": "10.1001/jama.2016.17216",
        "category_slug": "medicine",
        "collection_slug": "clinical-ai-medical-informatics",
        "topic": "Clinical Retinal Screening",
        "summary": "Trains and externally validates a deep convolutional neural network on 128,175 retinal photographs graded for referable diabetic retinopathy.",
    },
    {
        "slug": "chexnet-radiograph-pneumonia",
        "title": "CheXNet: Radiologist-Level Pneumonia Detection on Chest X-Rays with Deep Learning",
        "author": "Pranav Rajpurkar, Jeremy Irvin, Kaylie Zhu, Brandon Yang, Hershel Mehta et al.",
        "journal": "arXiv (Preprint)",
        "year": "2017",
        "doi": "10.48550/arXiv.1711.05225",
        "category_slug": "medicine",
        "collection_slug": "clinical-ai-medical-informatics",
        "topic": "Medical Imaging",
        "summary": "Evaluates a 121-layer convolutional neural network trained on ChestX-ray14 against practicing radiologists on thoracic pathology detection.",
    },
    {
        "slug": "fedavg-communication-efficient",
        "title": "Communication-Efficient Learning of Deep Networks from Decentralized Data",
        "author": "Brendan McMahan, Eider Moore, Daniel Ramage, Seth Hampson, Blaise Aguera y Arcas",
        "journal": "International Conference on Artificial Intelligence and Statistics",
        "year": "2017",
        "doi": "10.48550/arXiv.1602.05629",
        "category_slug": "computer-science",
        "collection_slug": "federated-learning-privacy",
        "topic": "Federated Optimization",
        "summary": "Introduces FederatedAveraging (FedAvg) to train shared deep models from decentralized client updates without centralizing raw data.",
    },
    {
        "slug": "deep-learning-differential-privacy",
        "title": "Deep Learning with Differential Privacy",
        "author": "Martin Abadi, Andy Chu, Ian Goodfellow, H. Brendan McMahan, Ilya Mironov et al.",
        "journal": "ACM SIGSAC Conference on Computer and Communications Security",
        "year": "2016",
        "doi": "10.1145/2976749.2978318",
        "category_slug": "computer-science",
        "collection_slug": "federated-learning-privacy",
        "topic": "Differential Privacy",
        "summary": "Develops differentially private stochastic gradient descent (DP-SGD) with a moments accountant to bound cumulative privacy loss during training.",
    },
    {
        "slug": "fedprox-heterogeneous-networks",
        "title": "Federated Optimization in Heterogeneous Networks",
        "author": "Tian Li, Anit Kumar Sahu, Manzil Zaheer, Maziar Sanjabi, Ameet Talwalkar, Virginia Smith",
        "journal": "Conference on Machine Learning and Systems",
        "year": "2020",
        "doi": "10.48550/arXiv.1812.06127",
        "category_slug": "computer-science",
        "collection_slug": "federated-learning-privacy",
        "topic": "Heterogeneous Federated Learning",
        "summary": "Proposes FedProx with a proximal stabilization term to handle statistical and systems heterogeneity across federated clients.",
    },
    {
        "slug": "crispr-programmable-rna-guided",
        "title": "A Programmable Dual-RNA-Guided DNA Endonuclease in Adaptive Bacterial Immunity",
        "author": "Martin Jinek, Krzysztof Chylinski, Ines Fonfara, Michael Hauer, Jennifer A. Doudna, Emmanuelle Charpentier",
        "journal": "Science",
        "issn": "0036-8075",
        "year": "2012",
        "doi": "10.1126/science.1225829",
        "category_slug": "biochemistry-genetics-molecular-biology",
        "collection_slug": "crispr-gene-editing",
        "topic": "CRISPR-Cas9 Mechanism",
        "summary": "Demonstrates programmable site-specific DNA cleavage using Cas9 guided by a chimeric single-guide RNA.",
    },
    {
        "slug": "prime-editing-precise-genome",
        "title": "Search-and-replace genome editing without double-strand breaks or donor DNA",
        "author": "Andrew V. Anzalone, Peyton B. Randolph, Jessie R. Davis, Alexander A. Sousa, Luke W. Koblan et al.",
        "journal": "Nature",
        "issn": "0028-0836",
        "year": "2019",
        "doi": "10.1038/s41586-019-1711-4",
        "category_slug": "biochemistry-genetics-molecular-biology",
        "collection_slug": "crispr-gene-editing",
        "topic": "Prime Editing",
        "summary": "Introduces prime editing combining a Cas9 nickase, reverse transcriptase, and prime editing guide RNA for targeted insertions, deletions, and base conversions.",
    },
    {
        "slug": "cas12a-cpf1-genome-editing",
        "title": "Cpf1 Is a Single RNA-Guided Endonuclease of a Class 2 CRISPR-Cas System",
        "author": "Bernd Zetsche, Jonathan S. Gootenberg, Omar O. Abudayyeh, Ian M. Slaymaker, Kira S. Makarova et al.",
        "journal": "Cell",
        "issn": "0092-8674",
        "year": "2015",
        "doi": "10.1016/j.cell.2015.09.038",
        "category_slug": "biochemistry-genetics-molecular-biology",
        "collection_slug": "crispr-gene-editing",
        "topic": "CRISPR-Cas12a",
        "summary": "Characterizes Cpf1 (Cas12a) as a single crRNA-guided endonuclease generating staggered DNA double-strand breaks.",
    },
    {
        "slug": "planetary-boundaries-safe-operating",
        "title": "Planetary boundaries: Guiding human development on a changing planet",
        "author": "Will Steffen, Katherine Richardson, Johan Rockström, Sarah E. Cornell, Ingo Fetzer et al.",
        "journal": "Science",
        "issn": "0036-8075",
        "year": "2015",
        "doi": "10.1126/science.1259855",
        "category_slug": "environmental-science",
        "collection_slug": "climate-systems-sustainability",
        "topic": "Earth System Boundaries",
        "summary": "Updates and quantifies nine Earth-system planetary boundaries defining a safe operating space for human societies.",
    },
    {
        "slug": "climate-tipping-points-exceeding",
        "title": "Exceeding 1.5°C global warming could trigger multiple climate tipping points",
        "author": "David I. Armstrong McKay, Arie Staal, Jesse F. Abrams, Ricarda Winkelmann, Boris Sakschewski et al.",
        "journal": "Science",
        "issn": "0036-8075",
        "year": "2022",
        "doi": "10.1126/science.abn7950",
        "category_slug": "environmental-science",
        "collection_slug": "climate-systems-sustainability",
        "topic": "Climate Tipping Elements",
        "summary": "Synthesizes paleoclimate, observational, and model evidence across 16 global and regional climate tipping elements and their temperature thresholds.",
    },
    {
        "slug": "natural-climate-solutions",
        "title": "Natural climate solutions",
        "author": "Bronson W. Griscom, Justin Adams, Peter W. Ellis, Richard A. Houghton, Guy Lomax et al.",
        "journal": "Proceedings of the National Academy of Sciences",
        "issn": "0027-8424",
        "year": "2017",
        "doi": "10.1073/pnas.1710465114",
        "category_slug": "environmental-science",
        "collection_slug": "climate-systems-sustainability",
        "topic": "Land-Use Mitigation",
        "summary": "Quantifies global greenhouse gas mitigation potential across 20 conservation, restoration, and improved land-management pathways.",
    },
]

_CATEGORY_BY_SLUG = {c["slug"]: c for c in RESEARCH_CATEGORIES}
# Dedicated SEO topic aliases requested for high-intent research verticals
TOPIC_ALIASES = {
    "machine-learning": {
        "slug": "machine-learning",
        "name": "Machine Learning",
        "area": "Computer Science",
        "tagline": "Foundation models, representation learning, federated optimization, and applied AI.",
        "queries": ["transformer architecture", "federated learning", "machine learning clinical prediction"],
        "keywords": ["learning", "transformer", "lora", "rag", "attention", "reasoning", "privacy", "fedavg", "fedprox"],
    },
    "healthcare": {
        "slug": "healthcare",
        "name": "Healthcare & Clinical AI",
        "area": "Medicine",
        "tagline": "Clinical decision support, diagnostic imaging, genomics, and population health analytics.",
        "queries": ["hypertension prediction machine learning", "diabetic retinopathy deep learning", "clinical AI validation"],
        "keywords": ["hypertension", "clinical", "retinopathy", "pneumonia", "alphafold", "medicine", "health"],
    },
}
_COLLECTION_BY_SLUG = {c["slug"]: c for c in CURATED_COLLECTIONS}
_PAPER_BY_SLUG = {p["slug"]: p for p in CURATED_PAPERS}

_ENRICHED_CATALOG_CACHE: Optional[dict] = None


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:72] or "item"


def _journal_slug(venue: dict) -> str:
    sid = venue.get("source_id") or venue.get("sourceid") or ""
    title_slug = _slugify(venue.get("title") or "journal")
    return f"{sid}-{title_slug}" if sid else title_slug


def _compute_bibliometric_score(paper: dict) -> Optional[int]:
    q_pts = {"Q1": 55, "Q2": 42, "Q3": 28, "Q4": 16}.get(paper.get("quartile") or "Unranked", 10)
    core_pts = {"A*": 55, "A": 44, "B": 32, "C": 20}.get(paper.get("core_rank") or "", 0)
    venue_pts = max(q_pts, core_pts)
    if venue_pts <= 10 and not paper.get("scopus_active"):
        return None
    cites = int(paper.get("cited_by_count") or 0)
    cite_pts = 35 if cites >= 500 else (28 if cites >= 100 else (20 if cites >= 25 else (12 if cites >= 5 else 6)))
    return min(100, venue_pts + cite_pts + (10 if paper.get("scopus_active") else 0))


def _enrich_paper_venue_badge(paper: dict) -> dict:
    item = dict(paper)
    sjr = lookup_sjr_venue(journal_name=item.get("journal"), issns=item.get("issn"))
    core = lookup_core_conference(item.get("journal", ""))
    item["quartile"] = sjr.get("best_quartile") if sjr.get("found") else "Unranked"
    item["sjr"] = sjr.get("sjr") if sjr.get("found") else None
    item["h_index"] = sjr.get("h_index") if sjr.get("found") else None
    item["scopus_active"] = bool(sjr.get("is_active_in_scopus")) if sjr.get("found") else False
    item["journal_source_id"] = sjr.get("source_id") if sjr.get("found") else None
    item["journal_slug"] = _journal_slug(sjr) if sjr.get("found") else ""
    item["core_rank"] = core.get("rank") if core.get("found") else None
    item["work_type"] = item.get("work_type") or ("conference-paper" if item["core_rank"] else "journal-article")
    item["is_oa"] = bool(item.get("is_oa", True if "arXiv" in (item.get("doi") or "") else False))
    item["bibliometric_score"] = _compute_bibliometric_score(item)
    return item


def get_directory_catalog() -> dict:
    global _ENRICHED_CATALOG_CACHE
    if _ENRICHED_CATALOG_CACHE is not None:
        return _ENRICHED_CATALOG_CACHE

    enriched_papers = [_enrich_paper_venue_badge(p) for p in CURATED_PAPERS]
    paper_map = {p["slug"]: p for p in enriched_papers}

    categories_out = []
    for cat in RESEARCH_CATEGORIES:
        venue_data = search_venues(area=cat["area"], active_only=True, sort_by="rank", limit=5, offset=0)
        cat_papers = [p for p in enriched_papers if p["category_slug"] == cat["slug"]]
        categories_out.append({
            **cat,
            "active_venue_count": venue_data.get("total", 0),
            "top_venues": venue_data.get("venues", []),
            "curated_paper_count": len(cat_papers),
        })

    topics_out = []
    for slug, t_cfg in TOPIC_ALIASES.items():
        venue_data = search_venues(area=t_cfg["area"], active_only=True, sort_by="rank", limit=5, offset=0)
        kws = t_cfg.get("keywords", [])
        t_papers = [
            p for p in enriched_papers
            if any(kw in p["title"].lower() or kw in p["topic"].lower() or kw in p["summary"].lower() for kw in kws)
        ]
        topics_out.append({
            **t_cfg,
            "active_venue_count": venue_data.get("total", 0),
            "curated_paper_count": len(t_papers),
        })

    collections_out = []
    for col in CURATED_COLLECTIONS:
        col_papers = [paper_map[s] for s in col["paper_slugs"] if s in paper_map]
        collections_out.append({
            **col,
            "paper_count": len(col_papers),
            "papers": col_papers,
        })

    _ENRICHED_CATALOG_CACHE = {
        "categories": categories_out,
        "topics": topics_out,
        "collections": collections_out,
        "papers": enriched_papers,
    }
    return _ENRICHED_CATALOG_CACHE


def get_category_detail(slug: str) -> Optional[dict]:
    catalog = get_directory_catalog()
    cat = _CATEGORY_BY_SLUG.get(slug)
    if cat:
        cat_summary = next((c for c in catalog["categories"] if c["slug"] == slug), cat)
        q1_venues = search_venues(area=cat["area"], quartile="Q1", active_only=True, sort_by="rank", limit=12, offset=0)
        cat_papers = [p for p in catalog["papers"] if p["category_slug"] == slug]
        cat_collections = [c for c in catalog["collections"] if c["category_slug"] == slug]
        return {
            "category": cat_summary,
            "top_q1_venues": q1_venues.get("venues", []),
            "total_q1_venues": q1_venues.get("total", 0),
            "papers": cat_papers,
            "collections": cat_collections,
        }
    topic = TOPIC_ALIASES.get(slug)
    if not topic:
        return None
    t_summary = next((t for t in catalog.get("topics", []) if t["slug"] == slug), topic)
    q1_venues = search_venues(area=topic["area"], quartile="Q1", active_only=True, sort_by="rank", limit=12, offset=0)
    kws = topic.get("keywords", [])
    t_papers = [
        p for p in catalog["papers"]
        if any(kw in p["title"].lower() or kw in p["topic"].lower() or kw in p["summary"].lower() for kw in kws)
    ]
    t_collections = [
        c for c in catalog["collections"]
        if c["category_slug"] == slug or c["slug"].split("-")[0] in " ".join(kws)
        or (slug == "machine-learning" and "model" in c["slug"])
        or (slug == "healthcare" and "clinical" in c["slug"])
    ]
    return {
        "category": t_summary,
        "top_q1_venues": q1_venues.get("venues", []),
        "total_q1_venues": q1_venues.get("total", 0),
        "papers": t_papers,
        "collections": t_collections,
    }


def get_collection_detail(slug: str) -> Optional[dict]:
    catalog = get_directory_catalog()
    for col in catalog["collections"]:
        if col["slug"] == slug:
            cat = _CATEGORY_BY_SLUG.get(col["category_slug"])
            return {"collection": col, "category": cat}
    return None


def _find_related_papers(paper: dict, catalog: dict, limit: int = 4) -> list[dict]:
    related = []
    cat_slug = paper.get("category_slug") or ""
    col_slug = paper.get("collection_slug") or ""
    seen = {paper.get("slug") or paper.get("doi") or paper.get("title")}
    for cand in catalog["papers"]:
        key = cand.get("slug") or cand.get("doi") or cand.get("title")
        if key in seen:
            continue
        if (col_slug and cand.get("collection_slug") == col_slug) or (
            cat_slug and cand.get("category_slug") == cat_slug
        ):
            seen.add(key)
            related.append(cand)
            if len(related) >= limit:
                break
    if len(related) < limit:
        for cand in catalog["papers"]:
            key = cand.get("slug") or cand.get("doi") or cand.get("title")
            if key not in seen:
                seen.add(key)
                related.append(cand)
                if len(related) >= limit:
                    break
    return related


def get_public_paper_detail(slug: Optional[str] = None, doi: Optional[str] = None) -> Optional[dict]:
    catalog = get_directory_catalog()
    if slug:
        for p in catalog["papers"]:
            if p["slug"] == slug:
                return {
                    "paper": p,
                    "source": "curated",
                    "related_papers": _find_related_papers(p, catalog),
                }
        cached = get_cached_public_paper(slug=slug)
        if cached:
            return {
                "paper": cached,
                "source": "cache",
                "related_papers": _find_related_papers(cached, catalog),
            }
        return None

    cleaned_doi = clean_doi(doi or "")
    if not cleaned_doi:
        return None

    for p in catalog["papers"]:
        if p["doi"].lower() == cleaned_doi.lower():
            return {
                "paper": p,
                "source": "curated",
                "related_papers": _find_related_papers(p, catalog),
            }

    cached = get_cached_public_paper(doi=cleaned_doi)
    if cached:
        return {
            "paper": cached,
            "source": "cache",
            "related_papers": _find_related_papers(cached, catalog),
        }

    work = search_openalex_work(cleaned_doi) or search_crossref(cleaned_doi)
    if not work:
        return None

    enriched = _enrich_paper_venue_badge({
        "slug": "",
        "title": work.get("title") or "Untitled Paper",
        "author": work.get("author") or "Unknown Authors",
        "journal": work.get("journal") or "Unknown Venue",
        "issn": work.get("issn") or "",
        "year": str(work.get("year") or ""),
        "doi": work.get("doi") or cleaned_doi,
        "category_slug": "",
        "collection_slug": "",
        "topic": work.get("topic") or work.get("field") or "Research",
        "summary": work.get("abstract") or "Public bibliographic metadata resolved from scholarly registries.",
        "cited_by_count": work.get("cited_by_count", 0),
        "fwci": work.get("fwci"),
        "is_oa": bool(work.get("is_oa")),
        "pdf_url": work.get("pdf_url") or "",
        "landing_url": work.get("landing_url") or (f"https://doi.org/{cleaned_doi}" if cleaned_doi else ""),
        "work_type": work.get("work_type") or "journal-article",
    })
    set_cached_public_paper(enriched)
    return {
        "paper": enriched,
        "source": "registry",
        "related_papers": _find_related_papers(enriched, catalog),
    }


def search_public_papers(
    *,
    query: str = "",
    topic: str = "",
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    quartile: str = "",
    core_rank: str = "",
    open_access_only: bool = False,
    work_type: str = "",
    min_citations: Optional[int] = None,
    scopus_active_only: bool = False,
    sort_by: str = "citations",
    page: int = 1,
    per_page: int = 12,
) -> dict:
    catalog = get_directory_catalog()
    q = (query or "").strip()
    q_lower = q.lower()
    topic_norm = (topic or "").strip().lower()

    candidates = list(catalog["papers"])
    if q:
        raw = search_papers(
            query=q,
            provider="auto",
            year_from=year_from,
            year_to=year_to,
            open_access_only=open_access_only,
            core_only=bool(core_rank),
            sort_by="citations" if sort_by == "citations" else "relevance",
            page=1,
            per_page=min(20, max(per_page, 12)),
        )
        seen_dois = {p["doi"].lower() for p in candidates if p.get("doi")}
        for w in raw.get("results", []):
            doi = (w.get("doi") or "").strip()
            if doi and doi.lower() in seen_dois:
                continue
            item = _enrich_paper_venue_badge({
                "slug": "",
                "title": w.get("title") or "Untitled Paper",
                "author": w.get("author") or "Unknown Authors",
                "journal": w.get("journal") or "Unknown Venue",
                "issn": w.get("issn") or "",
                "year": str(w.get("year") or ""),
                "doi": doi,
                "category_slug": "",
                "collection_slug": "",
                "topic": w.get("topic") or w.get("field") or "",
                "summary": (w.get("abstract") or "")[:360],
                "cited_by_count": w.get("cited_by_count", 0),
                "is_oa": bool(w.get("is_oa")),
                "work_type": w.get("work_type") or "journal-article",
                "landing_url": w.get("landing_url") or (f"https://doi.org/{doi}" if doi else ""),
            })
            if doi:
                set_cached_public_paper(item)
            # Keep full abstract text available during multi-token query matching
            item["_full_abstract"] = w.get("abstract") or ""
            candidates.append(item)

    filtered = []
    for p in candidates:
        full_abs = p.pop("_full_abstract", None)
        if q_lower:
            hay = " ".join([
                p.get("title") or "",
                p.get("author") or "",
                p.get("journal") or "",
                p.get("topic") or "",
                full_abs if full_abs is not None else (p.get("summary") or ""),
                p.get("doi") or "",
            ]).lower()
            if not matches_query_text(q, hay):
                continue
        if topic_norm:
            alias = TOPIC_ALIASES.get(topic_norm)
            if alias:
                kws = alias.get("keywords", [])
                hay_t = f"{p.get('title','')} {p.get('topic','')} {p.get('summary','')}".lower()
                if p.get("category_slug") != topic_norm and not any(k in hay_t for k in kws):
                    continue
            elif (p.get("category_slug") or "").lower() != topic_norm and topic_norm not in (p.get("topic") or "").lower():
                continue
        if year_from or year_to:
            try:
                yr_i = int(str(p.get("year") or "0")[:4])
            except ValueError:
                yr_i = 0
            if year_from and yr_i < year_from:
                continue
            if year_to and yr_i > year_to:
                continue
        if quartile and quartile != "all" and (p.get("quartile") or "").upper() != quartile.upper():
            continue
        if core_rank and core_rank != "all" and (p.get("core_rank") or "").upper() != core_rank.upper():
            continue
        if open_access_only and not p.get("is_oa"):
            continue
        if scopus_active_only and not p.get("scopus_active"):
            continue
        if work_type and work_type != "all" and (p.get("work_type") or "") != work_type:
            continue
        if min_citations is not None and int(p.get("cited_by_count") or 0) < int(min_citations):
            continue
        filtered.append(p)

    if sort_by == "relevance" and q:
        filtered.sort(
            key=lambda x: (compute_query_relevance(q, x), int(x.get("cited_by_count") or 0)),
            reverse=True,
        )
    elif sort_by == "year":
        filtered.sort(key=lambda x: int(str(x.get("year") or "0")[:4] or 0), reverse=True)
    elif sort_by == "score":
        filtered.sort(key=lambda x: int(x.get("bibliometric_score") or 0), reverse=True)
    else:
        filtered.sort(key=lambda x: int(x.get("cited_by_count") or 0), reverse=True)

    total = len(filtered)
    start = (max(1, page) - 1) * per_page
    paged = filtered[start:start + per_page]
    return {
        "results": paged,
        "total": total,
        "page": max(1, page),
        "per_page": per_page,
        "has_more": start + len(paged) < total,
    }


def search_public_directory(query: str, per_page: int = 12) -> dict:
    q = (query or "").strip()
    if not q:
        catalog = get_directory_catalog()
        return {"query": "", "local_matches": catalog["papers"], "remote_matches": []}

    catalog = get_directory_catalog()
    local_matches = [
        p for p in catalog["papers"]
        if matches_query_text(
            q,
            " ".join([
                p["title"],
                p["author"],
                p["journal"],
                p["topic"],
                p["summary"],
                p["doi"],
            ]),
        )
    ]

    raw = search_papers(query=q, provider="auto", core_only=False, sort_by="relevance", page=1, per_page=per_page)
    remote_matches = []
    seen_dois = {p["doi"].lower() for p in local_matches if p.get("doi")}
    for w in raw.get("results", []):
        doi = (w.get("doi") or "").strip()
        if doi and doi.lower() in seen_dois:
            continue
        item = _enrich_paper_venue_badge({
            "slug": "",
            "title": w.get("title") or "Untitled Paper",
            "author": w.get("author") or "Unknown Authors",
            "journal": w.get("journal") or "Unknown Venue",
            "issn": w.get("issn") or "",
            "year": str(w.get("year") or ""),
            "doi": doi,
            "topic": w.get("topic") or w.get("field") or "",
            "summary": (w.get("abstract") or "")[:360],
            "cited_by_count": w.get("cited_by_count", 0),
            "is_oa": bool(w.get("is_oa")),
        })
        if doi:
            set_cached_public_paper(item)
        item["_full_abstract"] = w.get("abstract") or ""
        remote_matches.append(item)

    def _dir_rel_key(item: dict):
        abstract_full = item.get("_full_abstract") or item.get("summary") or ""
        score = compute_query_relevance(q, {**item, "abstract": abstract_full})
        return (score, int(item.get("cited_by_count") or 0))

    local_matches.sort(key=_dir_rel_key, reverse=True)
    remote_matches.sort(key=_dir_rel_key, reverse=True)
    for item in remote_matches:
        item.pop("_full_abstract", None)

    return {
        "query": q,
        "provider": raw.get("provider", "openalex"),
        "local_matches": local_matches,
        "remote_matches": remote_matches,
    }


def get_journals_directory(
    query: str = "",
    quartile: str = "",
    area: str = "",
    open_access_only: bool = False,
    page: int = 1,
    per_page: int = 24,
) -> dict:
    offset = (max(1, page) - 1) * per_page
    data = search_venues(
        query=query,
        quartile=quartile,
        area=area,
        venue_type="journal",
        open_access_only=open_access_only,
        active_only=True,
        sort_by="rank",
        limit=per_page,
        offset=offset,
    )
    venues = []
    for v in data.get("venues", []):
        v["slug"] = _journal_slug(v)
        venues.append(v)
    return {
        "journals": venues,
        "total": data.get("total", 0),
        "page": max(1, page),
        "per_page": per_page,
        "has_more": offset + len(venues) < data.get("total", 0),
    }


def get_journal_profile_by_slug(slug: str) -> Optional[dict]:
    if not slug:
        return None
    m = re.match(r"^(\d+)(?:-|$)", slug.strip())
    venue = None
    if m:
        venue = lookup_sjr_venue(source_id=m.group(1))
    if not venue or not venue.get("found"):
        # Fallback to normalized title match
        venue = lookup_sjr_venue(journal_name=slug.replace("-", " "))
    if not venue or not venue.get("found"):
        return None
    venue["slug"] = _journal_slug(venue)
    catalog = get_directory_catalog()
    related_papers = [
        p for p in catalog["papers"]
        if (p.get("journal") or "").lower() == (venue.get("title") or "").lower()
        or str(p.get("journal_source_id") or "") == str(venue.get("source_id") or "")
    ]
    return {"journal": venue, "papers": related_papers}


def get_conferences_directory(
    query: str = "",
    rank: str = "",
    page: int = 1,
    per_page: int = 25,
) -> dict:
    if not RANKINGS_DB_PATH.exists():
        return {"conferences": [], "total": 0, "page": 1, "per_page": per_page, "has_more": False}
    conn = sqlite3.connect(RANKINGS_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        clauses = []
        params = []
        rel_terms = []
        rel_params = []
        q = (query or "").strip().lower()
        if q:
            tokens = [t for t in re.findall(r"[a-z0-9]+", q) if len(t) >= 2][:6]
            if tokens:
                for tok in tokens:
                    clauses.append("(LOWER(title) LIKE ? OR LOWER(COALESCE(acronym, '')) LIKE ? OR LOWER(COALESCE(for_code, '')) LIKE ?)")
                    params.extend([f"%{tok}%"] * 3)
            else:
                clauses.append("(LOWER(title) LIKE ? OR LOWER(COALESCE(acronym, '')) LIKE ? OR LOWER(COALESCE(for_code, '')) LIKE ?)")
                params.extend([f"%{q}%"] * 3)

            rel_terms.append(
                "(CASE WHEN LOWER(COALESCE(acronym, '')) = ? THEN 100 "
                "WHEN LOWER(title) = ? THEN 95 "
                "WHEN LOWER(COALESCE(acronym, '')) LIKE ? THEN 50 "
                "WHEN (' ' || LOWER(title) || ' ') LIKE ? THEN 40 ELSE 0 END)"
            )
            rel_params.extend([q, q, f"{q}%", f"% {q} %"])
            for tok in tokens:
                rel_terms.append(
                    "(CASE WHEN LOWER(COALESCE(acronym, '')) = ? OR (' ' || LOWER(title) || ' ') LIKE ? THEN 15 "
                    "WHEN LOWER(title) LIKE ? THEN 5 ELSE 0 END)"
                )
                rel_params.extend([tok, f"% {tok} %", f"%{tok}%"])
        if rank and rank in ("A*", "A", "B", "C"):
            clauses.append("rank = ?")
            params.append(rank)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rank_order = "CASE rank WHEN 'A*' THEN 1 WHEN 'A' THEN 2 WHEN 'B' THEN 3 ELSE 4 END ASC, LOWER(title) ASC"
        order_sql = f"({' + '.join(rel_terms)}) DESC, {rank_order}" if rel_terms else rank_order
        total = conn.execute(f"SELECT COUNT(*) FROM core_conferences {where_sql}", params).fetchone()[0]
        offset = (max(1, page) - 1) * per_page
        rows = conn.execute(
            f"""
            SELECT core_id, title, acronym, rank, for_code, source
            FROM core_conferences {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            [*params, *rel_params, per_page, offset],
        ).fetchall()
        confs = [dict(r) for r in rows]
        return {
            "conferences": confs,
            "total": int(total),
            "page": max(1, page),
            "per_page": per_page,
            "has_more": offset + len(confs) < int(total),
        }
    finally:
        conn.close()


def _esc(val) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _venue_tier_badge(paper_or_venue: dict) -> str:
    q = paper_or_venue.get("quartile") or paper_or_venue.get("best_quartile") or "Unranked"
    core = paper_or_venue.get("core_rank")
    label = f"{q} · CORE {core}" if (q != "Unranked" and core) else (f"CORE {core}" if core else q)
    if q == "Q1" or core in ("A*", "A"):
        cls = "q-badge-q1"
    elif q == "Q2" or core == "B":
        cls = "q-badge-q2"
    elif q == "Q3" or core == "C":
        cls = "q-badge-q3"
    else:
        cls = "q-badge-unranked"
    return f'<span class="inline-flex items-center whitespace-nowrap shrink-0 px-2.5 h-6 rounded-full text-[11px] font-medium {cls}">{_esc(label)}</span>'


def _build_query_url(base_path: str, **params) -> str:
    """Build a directory link preserving non-empty query filters."""
    filtered = {k: v for k, v in params.items() if v not in (None, "", False)}
    if not filtered:
        return base_path
    return f"{base_path}?{urllib.parse.urlencode(filtered)}"


def _render_directory_shell(
    *,
    title: str,
    description: str,
    canonical_url: str,
    body_html: str,
    active_nav: str = "discover",
    robots: str = "index, follow",
    json_ld: Optional[dict] = None,
) -> str:
    ld_script = (
        f'<script type="application/ld+json">{json.dumps(json_ld)}</script>'
        if json_ld
        else ""
    )

    def _nav_cls(key: str) -> str:
        return "nav-tab-active" if active_nav == key else "nav-tab"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <link rel="icon" type="image/svg+xml" href="/favicon.svg?v=1" />
  <title>{_esc(title)}</title>
  <meta name="description" content="{_esc(description)}" />
  <meta name="robots" content="{_esc(robots)}" />
  <link rel="canonical" href="{_esc(canonical_url)}" />
  <meta property="og:title" content="{_esc(title)}" />
  <meta property="og:description" content="{_esc(description)}" />
  <meta property="og:type" content="website" />
  <meta property="og:url" content="{_esc(canonical_url)}" />
  {ld_script}
  <script>
    (function () {{
      try {{
        var saved = localStorage.getItem('reflow_theme');
        var prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
        if (saved === 'dark' || (!saved && prefersDark)) {{
          document.documentElement.classList.add('dark');
        }}
      }} catch (e) {{}}
    }})();
  </script>
  <script src="https://cdn.tailwindcss.com"></script>
  <script>
    tailwind.config = {{
      theme: {{
        extend: {{
          fontFamily: {{
            display: ['Host Grotesk', 'system-ui', 'sans-serif'],
            sans: ['Instrument Sans', 'system-ui', 'sans-serif'],
          }}
        }}
      }}
    }}
  </script>
  <link rel="stylesheet" href="/css/style.css?v=19" />
</head>
<body class="flex flex-col bg-[#fcfcfd] text-[#141314]">
  <header class="app-header">
    <div class="app-header-inner">
      <a href="/landing.html" class="brand-logo-link inline-flex items-center gap-2.5 shrink-0" aria-label="ReFlow home" data-tooltip="ReFlow · Research Workflow">
        <svg class="brand-mark" width="24" height="24" viewBox="0 0 28 28" fill="none" aria-hidden="true">
          <rect width="28" height="28" rx="8" fill="#141314"/>
          <path d="M8 10.5H20" stroke="#fcfcfd" stroke-width="2" stroke-linecap="round"/>
          <path d="M8 15H16" stroke="#fcfcfd" stroke-width="2" stroke-linecap="round"/>
          <path d="M8 19.5H12.5" stroke="#fcfcfd" stroke-width="2" stroke-linecap="round"/>
        </svg>
        <span class="font-display text-[18px] font-medium tracking-[-0.02em] text-[#141314]">ReFlow</span>
      </a>

      <nav class="app-nav" aria-label="Public directory navigation">
        <a href="/papers" class="{_nav_cls('discover')}"><span>Discover</span></a>
        <a href="/topics" class="{_nav_cls('topics')}"><span>Topics</span></a>
        <a href="/journals" class="{_nav_cls('journals')}"><span>Journals</span></a>
        <a href="/conferences" class="{_nav_cls('conferences')}"><span>Conferences</span></a>
        <a href="/collections" class="{_nav_cls('collections')}"><span>Collections</span></a>
        <a href="/landing.html#pricing" class="nav-tab"><span>Pricing</span></a>
      </nav>

      <div class="app-header-actions flex items-center gap-1.5 sm:gap-2 shrink-0">
        <a href="/?action=signin" class="btn-pill-secondary !h-8 sm:!h-9 !px-3 sm:!px-4 !text-[12px] sm:!text-[12.5px]">Sign in</a>
        <a href="/" class="btn-pill-primary !h-8 sm:!h-9 !px-3 sm:!px-4 !text-[12px] sm:!text-[12.5px]"><span class="sm:hidden">Workspace</span><span class="hidden sm:inline">Open Workspace</span></a>
        <button id="dir-theme-toggle-btn" type="button" title="Toggle dark mode" aria-label="Toggle dark mode" class="nav-icon-btn !w-8 !h-8 sm:!w-9 sm:!h-9">
          <svg id="dir-theme-toggle-icon" class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"></path>
          </svg>
        </button>
      </div>
    </div>
  </header>

  <main class="flex-1 w-full max-w-[1360px] mx-auto px-4 sm:px-6 py-10 md:py-14 space-y-10">
    {body_html}
  </main>

  <footer class="app-footer">
    <div class="max-w-[1360px] mx-auto px-4 sm:px-6 flex flex-col md:flex-row md:items-center justify-between gap-4 text-[13px] text-[#5c5c5c]">
      <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
        <a href="/landing.html" class="font-display font-medium text-[#141314]">ReFlow</a>
        <span>·</span>
        <span>Open entry to an end-to-end academic research workflow — venue vetting, extraction, comparison &amp; literature matrices.</span>
      </div>
      <div class="flex flex-wrap items-center gap-x-5 gap-y-2 shrink-0">
        <a href="/papers" class="hover:text-[#141314] transition">Papers</a>
        <a href="/topics" class="hover:text-[#141314] transition">Topics</a>
        <a href="/journals" class="hover:text-[#141314] transition">Journals</a>
        <a href="/conferences" class="hover:text-[#141314] transition">Conferences</a>
        <a href="/collections" class="hover:text-[#141314] transition">Collections</a>
        <a href="/landing.html#pricing" class="hover:text-[#141314] transition">Pricing</a>
      </div>
    </div>
  </footer>
  <script>
    (function () {{
      var btn = document.getElementById('dir-theme-toggle-btn');
      var icon = document.getElementById('dir-theme-toggle-icon');
      var sun = '<circle cx="12" cy="12" r="4"></circle><path d="M12 2v2"></path><path d="M12 20v2"></path><path d="m4.93 4.93 1.41 1.41"></path><path d="m17.66 17.66 1.41 1.41"></path><path d="M2 12h2"></path><path d="M20 12h2"></path><path d="m6.34 17.66-1.41 1.41"></path><path d="m19.07 4.93-1.41 1.41"></path>';
      var moon = '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"></path>';
      function sync() {{
        var dark = document.documentElement.classList.contains('dark');
        if (icon) icon.innerHTML = dark ? sun : moon;
        if (btn) btn.setAttribute('aria-pressed', String(dark));
      }}
      sync();
      if (btn) btn.addEventListener('click', function () {{
        var next = !document.documentElement.classList.contains('dark');
        document.documentElement.classList.toggle('dark', next);
        try {{ localStorage.setItem('reflow_theme', next ? 'dark' : 'light'); }} catch (_) {{}}
        sync();
      }});
      var activeNav = document.querySelector('.app-nav .nav-tab-active');
      if (activeNav && typeof activeNav.scrollIntoView === 'function' && window.innerWidth <= 1080) {{
        activeNav.scrollIntoView({{ inline: 'center', block: 'nearest' }});
      }}
    }})();
  </script>
</body>
</html>"""


def _render_paper_card_html(p: dict) -> str:
    detail_href = (
        f"/papers/{_esc(p['slug'])}"
        if p.get("slug")
        else f"/directory/paper?doi={urllib.parse.quote(str(p.get('doi') or ''))}"
    )
    eval_href = f"/?tab=evaluator&doi={_esc(p.get('doi', ''))}" if p.get("doi") else "/?tab=evaluator"
    journal_href = f"/journals/{_esc(p['journal_slug'])}" if p.get("journal_slug") else ""
    cat_href = f"/topics/{_esc(p['category_slug'])}" if p.get("category_slug") else ""
    cites = p.get("cited_by_count")
    bib_score = p.get("bibliometric_score")
    return f"""
    <article class="paper-card p-6 space-y-4">
      <div class="flex flex-col md:flex-row md:items-start justify-between gap-4">
        <div class="space-y-1.5 flex-1">
          <div class="flex flex-wrap items-center gap-2 text-[12px] text-[#5c5c5c]">
            <span>{_esc(p.get('year') or '—')}</span>
            {f'<span>·</span><a href="{cat_href}" class="hover:underline">{_esc(p["topic"])}</a>' if (p.get("topic") and cat_href) else (f'<span>·</span><span>{_esc(p["topic"])}</span>' if p.get("topic") else "")}
            {f'<span>·</span><span class="tabular-nums">{int(cites):,} citations</span>' if cites is not None else ""}
            {f'<span>·</span><a href="https://doi.org/{_esc(p["doi"])}" target="_blank" rel="noopener noreferrer" class="underline decoration-[#d4d4dc] underline-offset-2 hover:text-[#141314]">{_esc(p["doi"])}</a>' if p.get("doi") else ""}
          </div>
          <h3 class="font-display text-[19px] font-medium text-[#141314] leading-snug">
            <a href="{detail_href}" class="hover:text-[#1e40af] transition">{_esc(p['title'])}</a>
          </h3>
          <p class="text-[13px] text-[#454545]">{_esc(p['author'])}</p>
          <div class="text-[13px] font-medium text-[#141314]">
            {f'<a href="{journal_href}" class="hover:underline">{_esc(p["journal"])}</a>' if journal_href else _esc(p['journal'])}
          </div>
        </div>
        <div class="flex flex-wrap items-center gap-1.5 shrink-0">
          {_venue_tier_badge(p)}
          {f'<span class="neutral-pill">Score {bib_score}/100</span>' if bib_score is not None else ""}
          {f'<span class="neutral-pill">SJR {p["sjr"]}</span>' if p.get("sjr") is not None else ""}
          {'<span class="status-pill"><span class="dot"></span>Open Access</span>' if p.get("is_oa") else ""}
          {'<span class="status-pill"><span class="dot"></span>Scopus Active</span>' if p.get("scopus_active") else ""}
        </div>
      </div>
      {f'<p class="text-[13.5px] text-[#454545] leading-relaxed">{_esc(p["summary"])}</p>' if p.get("summary") else ""}
      <div class="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-[#e8e8ea]">
        <a href="{detail_href}" class="text-[12.5px] font-medium text-[#141314] hover:underline underline-offset-4">Inspect metadata &amp; citations →</a>
        <div class="flex flex-wrap items-center gap-2">
          <a href="{eval_href}&action=save" class="btn-pill-secondary !h-8 !px-3.5 !text-[12px]">Save to workspace</a>
          <a href="{eval_href}" class="btn-pill-primary !h-8 !px-4 !text-[12px]">Extract methodology →</a>
        </div>
      </div>
    </article>"""


def render_directory_home_html(base_url: str, query: str = "") -> str:
    catalog = get_directory_catalog()
    base = base_url.rstrip("/")
    search_data = search_public_directory(query) if query.strip() else None

    if search_data is not None:
        combined = search_data["local_matches"] + search_data["remote_matches"]
        cards = "".join(_render_paper_card_html(p) for p in combined) or (
            '<div class="framed-panel p-8 text-center text-sm text-[#5c5c5c]">No matching papers found in the directory for that query.</div>'
        )
        search_section = f"""
        <section class="inset-stage space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <h2 class="font-display text-[22px] font-medium text-[#141314]">Search results for “{_esc(query)}”</h2>
            <div class="flex items-center gap-2">
              <a href="/directory" class="btn-pill-secondary !h-8 !px-3.5 !text-xs">Clear search</a>
              <a href="/?tab=discover&q={_esc(query)}" class="btn-pill-primary !h-8 !px-4 !text-xs">Filter &amp; save in Workspace →</a>
            </div>
          </div>
          <div class="space-y-4">{cards}</div>
        </section>"""
    else:
        search_section = ""

    cat_cards = "".join(
        f"""
        <a href="/topics/{_esc(c['slug'])}" class="framed-panel p-5 hover:border-[#ccccd2] transition flex flex-col justify-between gap-3">
          <div class="space-y-1.5">
            <div class="flex items-center justify-between gap-2">
              <h3 class="font-display text-[17px] font-medium text-[#141314]">{_esc(c['name'])}</h3>
              <span class="neutral-pill tabular-nums">{int(c['active_venue_count']):,} venues</span>
            </div>
            <p class="text-[13px] text-[#5c5c5c] leading-relaxed">{_esc(c['tagline'])}</p>
          </div>
          <span class="text-[12.5px] font-medium text-[#141314]">Browse topic →</span>
        </a>"""
        for c in catalog["categories"]
    )

    col_cards = "".join(
        f"""
        <a href="/collections/{_esc(col['slug'])}" class="framed-panel p-6 hover:border-[#ccccd2] transition flex flex-col justify-between gap-4">
          <div class="space-y-2">
            <span class="status-pill"><span class="dot"></span>{col['paper_count']} curated papers</span>
            <h3 class="font-display text-[20px] font-medium text-[#141314] leading-snug">{_esc(col['title'])}</h3>
            <p class="text-[13.5px] text-[#454545] leading-relaxed">{_esc(col['description'])}</p>
          </div>
          <span class="text-[13px] font-medium text-[#141314]">Open collection →</span>
        </a>"""
        for col in catalog["collections"]
    )

    featured_cards = "".join(_render_paper_card_html(p) for p in catalog["papers"][:6])

    body = f"""
    <section class="grid grid-cols-1 lg:grid-cols-[minmax(0,1.08fr)_minmax(0,0.92fr)] gap-10 items-center">
      <div class="space-y-5">
        <span class="status-pill"><span class="dot"></span>Open Entry to the ReFlow Research Workflow</span>
        <h1 class="font-display text-[44px] sm:text-[56px] font-medium text-[#141314] leading-[1.03] tracking-[-0.03em]">
          Start with verified papers, finish in one research workflow
        </h1>
        <p class="text-[16.5px] text-[#454545] leading-[1.55] max-w-[54ch]">
          ReFlow is more than a paper lookup index. Browse curated disciplines, collections, and SCImago/CORE-verified metadata publicly — then send any paper straight into your workspace to extract methodologies and limitations, compare studies side by side, and export structured review matrices.
        </p>
        <form action="/directory" method="get" class="search-strip">
          <input type="text" name="q" value="{_esc(query)}" class="search-bare" placeholder="Browse topics, collections, or DOIs to start your workflow..." />
          <button type="submit" class="btn-pill-primary !h-10 !px-6 !text-[13.5px]">Browse Directory</button>
        </form>
      </div>

      <div class="inset-stage space-y-4">
        <h2 class="font-display text-[20px] font-medium text-[#141314]">Public Entry Directory vs. Complete Research Workflow</h2>
        <div class="framed-panel divide-y divide-[#ececef] text-[13px]">
          <div class="p-3.5 grid grid-cols-2 gap-4 bg-[#fafafb] font-medium text-[#5c5c5c]">
            <span>Public Directory (Free Entry)</span>
            <span>Private Workflow (Free · Student · Researcher)</span>
          </div>
          <div class="p-3.5 grid grid-cols-2 gap-4"><span>Curated topic &amp; paper index</span><span class="font-medium text-[#141314]">Topic-grouped research projects</span></div>
          <div class="p-3.5 grid grid-cols-2 gap-4"><span>SCImago &amp; CORE tier snapshots</span><span class="font-medium text-[#141314]">Evidence-backed method extraction</span></div>
          <div class="p-3.5 grid grid-cols-2 gap-4"><span>Curated reading collections</span><span class="font-medium text-[#141314]">9-column synthesis &amp; matrix exports</span></div>
          <div class="p-3.5 grid grid-cols-2 gap-4"><span>Public paper &amp; venue metadata</span><span class="font-medium text-[#141314]">Side-by-side comparison &amp; gap analysis</span></div>
        </div>
        <div class="flex flex-wrap gap-2">
          <a href="/" class="btn-pill-primary !h-9 !px-5 !text-[13px]">Start Research Workflow</a>
          <a href="/landing.html#pricing" class="btn-pill-secondary !h-9 !px-4 !text-[13px]">View Free · ₹199 · ₹499 Plans</a>
        </div>
      </div>
    </section>

    {search_section}

    <section id="collections" class="space-y-5">
      <div class="flex flex-wrap items-baseline justify-between gap-3">
        <div>
          <h2 class="font-display text-[28px] font-medium text-[#141314]">Curated Research Collections</h2>
          <p class="text-[14px] text-[#5c5c5c]">Reading lists across fast-moving research areas with verified venue standings.</p>
        </div>
      </div>
      <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">{col_cards}</div>
    </section>

    <section id="categories" class="space-y-5">
      <div>
        <h2 class="font-display text-[28px] font-medium text-[#141314]">Research Categories</h2>
        <p class="text-[14px] text-[#5c5c5c]">Browse 12 major academic disciplines backed by 2025 SCImago/Scopus active venue counts.</p>
      </div>
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">{cat_cards}</div>
    </section>

    <section class="space-y-5">
      <div class="flex flex-wrap items-baseline justify-between gap-3">
        <div>
          <h2 class="font-display text-[28px] font-medium text-[#141314]">Featured Public Paper Metadata</h2>
          <p class="text-[14px] text-[#5c5c5c]">Inspect public abstracts and venue tiers or import directly into your review matrix.</p>
        </div>
      </div>
      <div class="space-y-4">{featured_cards}</div>
    </section>
    """
    return _render_directory_shell(
        title="ReFlow Research Directory — Entry Point to the Complete Research Workflow",
        description="Browse academic categories, curated collections, and venue-verified paper metadata before moving into ReFlow's complete extraction, comparison, and literature review workflow.",
        canonical_url=f"{base}/papers",
        body_html=body,
        active_nav="discover",
        robots="noindex, follow" if query.strip() else "index, follow",
        json_ld={
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": "ReFlow Research Directory & Workflow Entry",
            "url": f"{base}/papers",
            "description": "Public research categories, curated collections, and verified metadata connecting directly to ReFlow's end-to-end literature review workflow.",
        },
    )


def render_category_page_html(slug: str, base_url: str) -> Optional[str]:
    detail = get_category_detail(slug)
    if not detail:
        return None
    cat = detail["category"]
    base = base_url.rstrip("/")
    canonical = f"{base}/topics/{cat['slug']}"

    venue_rows = "".join(
        f"""
        <tr class="hover:bg-[#fafafb]">
          <td class="py-3 px-4 tabular-nums font-medium text-[#5c5c5c]">#{v['rank']:,}</td>
          <td class="py-3 px-4 font-medium text-[#141314]"><a href="/journals/{_esc(_journal_slug(v))}" class="hover:text-[#1e40af] hover:underline">{_esc(v['title'])}</a><div class="text-[11.5px] font-normal text-[#5c5c5c]">{_esc(v.get('publisher') or '')}</div></td>
          <td class="py-3 px-4">{_venue_tier_badge(v)}</td>
          <td class="py-3 px-4 text-right tabular-nums">{v.get('sjr') if v.get('sjr') is not None else '—'}</td>
          <td class="py-3 px-4 text-right tabular-nums">{v.get('h_index') if v.get('h_index') is not None else '—'}</td>
        </tr>"""
        for v in detail["top_q1_venues"]
    )
    paper_cards = "".join(_render_paper_card_html(p) for p in detail["papers"]) or (
        '<div class="framed-panel p-6 text-sm text-[#5c5c5c]">Use one of the topic queries above in the workspace to gather papers in this discipline.</div>'
    )
    query_links = "".join(
        f'<a href="/papers?q={urllib.parse.quote(q)}" class="btn-pill-secondary !h-8 !px-3.5 !text-xs">{_esc(q)}</a>'
        for q in cat.get("queries", [])
    )

    body = f"""
    <div class="space-y-4">
      <div class="text-[13px] text-[#5c5c5c]"><a href="/topics" class="hover:underline">Topics</a> / <span>{_esc(cat['name'])}</span></div>
      <h1 class="font-display text-[40px] sm:text-[48px] font-medium text-[#141314] leading-[1.04]">{_esc(cat['name'])} Research Directory</h1>
      <p class="text-[16px] text-[#454545] max-w-[60ch]">{_esc(cat['tagline'])} · {int(cat.get('active_venue_count', 0)):,} active venues ({int(detail['total_q1_venues']):,} Q1).</p>
      <div class="flex flex-wrap items-center gap-2 pt-1">
        <span class="text-xs text-[#5c5c5c]">Explore topics:</span>
        {query_links}
      </div>
    </div>

    <section class="inset-stage space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <h2 class="font-display text-[22px] font-medium text-[#141314]">Top Q1 Journals in {_esc(cat['name'])}</h2>
        <a href="/?tab=venues" class="text-[13px] font-medium text-[#141314] hover:underline">Browse full rankings →</a>
      </div>
      <div class="framed-panel overflow-x-auto">
        <table class="w-full text-left text-[13px] border-collapse">
          <thead class="bg-[#fafafb] border-b border-[#e8e8ea] text-[#5c5c5c] text-[12px]">
            <tr><th class="py-2.5 px-4">Rank</th><th class="py-2.5 px-4">Venue</th><th class="py-2.5 px-4">Tier</th><th class="py-2.5 px-4 text-right">SJR</th><th class="py-2.5 px-4 text-right">H-Index</th></tr>
          </thead>
          <tbody class="divide-y divide-[#ececef]">{venue_rows}</tbody>
        </table>
      </div>
    </section>

    <section class="space-y-4">
      <h2 class="font-display text-[24px] font-medium text-[#141314]">Curated Papers in {_esc(cat['name'])}</h2>
      <div class="space-y-4">{paper_cards}</div>
    </section>
    """
    return _render_directory_shell(
        title=f"{cat['name']} Research Papers & Q1 Journals | ReFlow Directory",
        description=f"Explore top Q1 journals and curated research papers in {cat['name']} on ReFlow.",
        canonical_url=canonical,
        body_html=body,
        active_nav="topics",
        json_ld={"@context": "https://schema.org", "@type": "CollectionPage", "name": f"{cat['name']} Research Directory", "url": canonical},
    )


def render_collection_page_html(slug: str, base_url: str) -> Optional[str]:
    detail = get_collection_detail(slug)
    if not detail:
        return None
    col = detail["collection"]
    cat = detail["category"]
    base = base_url.rstrip("/")
    canonical = f"{base}/directory/collection/{col['slug']}"

    paper_cards = "".join(_render_paper_card_html(p) for p in col["papers"])
    body = f"""
    <div class="space-y-4">
      <div class="text-[13px] text-[#5c5c5c]"><a href="/directory" class="hover:underline">Directory</a> / <span>Curated Collection</span></div>
      <span class="status-pill"><span class="dot"></span>{col['paper_count']} curated papers{f" · {_esc(cat['name'])}" if cat else ""}</span>
      <h1 class="font-display text-[40px] sm:text-[48px] font-medium text-[#141314] leading-[1.04]">{_esc(col['title'])}</h1>
      <p class="text-[16px] text-[#454545] max-w-[62ch]">{_esc(col['description'])}</p>
    </div>

    <div class="inset-stage flex flex-col md:flex-row md:items-center justify-between gap-4">
      <div class="space-y-1">
        <h2 class="font-display text-[18px] font-medium text-[#141314]">Turn this collection into a structured Literature Review Matrix</h2>
        <p class="text-[13px] text-[#5c5c5c]">Sign in to create a personal research project, extract methodology and limitations, and compare papers side by side.</p>
      </div>
      <a href="/?tab=table" class="btn-pill-primary !h-9 !px-5 !text-xs shrink-0">Open Literature Review Workspace</a>
    </div>

    <section class="space-y-4">{paper_cards}</section>
    """
    return _render_directory_shell(
        title=f"{col['title']} — Curated Research Collection | ReFlow",
        description=col["description"],
        canonical_url=f"{base}/collections/{col['slug']}",
        body_html=body,
        active_nav="collections",
        json_ld={"@context": "https://schema.org", "@type": "CollectionPage", "name": col["title"], "url": f"{base}/collections/{col['slug']}"},
    )


def render_papers_directory_html(
    base_url: str,
    *,
    query: str = "",
    topic: str = "",
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    quartile: str = "",
    core_rank: str = "",
    open_access_only: bool = False,
    work_type: str = "",
    min_citations: Optional[int] = None,
    scopus_active_only: bool = False,
    sort_by: str = "citations",
    page: int = 1,
) -> str:
    base = base_url.rstrip("/")
    has_filters = any([
        query.strip(), topic.strip(), year_from, year_to, quartile, core_rank,
        open_access_only, work_type, min_citations, scopus_active_only, page > 1,
    ])
    search_res = search_public_papers(
        query=query,
        topic=topic,
        year_from=year_from,
        year_to=year_to,
        quartile=quartile,
        core_rank=core_rank,
        open_access_only=open_access_only,
        work_type=work_type,
        min_citations=min_citations,
        scopus_active_only=scopus_active_only,
        sort_by=sort_by,
        page=page,
        per_page=10,
    )
    cards = "".join(_render_paper_card_html(p) for p in search_res["results"]) or (
        '<div class="framed-panel p-8 text-center text-sm text-[#5c5c5c]">No papers matched these filters. Clear filters to browse verified curated papers.</div>'
    )
    catalog = get_directory_catalog()
    topic_options = "".join(
        f'<option value="{_esc(t["slug"])}"{" selected" if topic == t["slug"] else ""}>{_esc(t["name"])}</option>'
        for t in (catalog.get("topics", []) + catalog["categories"])
    )
    body = f"""
    <section class="space-y-6">
      <div class="space-y-3 border-b border-[#e8e8ea] pb-6">
        <span class="status-pill"><span class="dot"></span>Public Paper Directory · Free Discovery &amp; Vetting</span>
        <h1 class="font-display text-[36px] sm:text-[46px] font-medium text-[#141314] leading-[1.05] tracking-[-0.03em]">
          Verified research papers ready for your review workflow
        </h1>
        <p class="text-[15.5px] text-[#454545] max-w-[64ch]">
          Search and filter public research records by discipline, publication year, SCImago quartile, CORE conference tier, Open Access, and Scopus index status — then extract methodologies or save directly into a personal research project.
        </p>
      </div>
      <form action="/papers" method="get" class="framed-panel p-4 sm:p-5 space-y-3.5 text-[13px]">
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-2.5 items-center">
          <input type="text" name="q" value="{_esc(query)}" placeholder="Keyword, title, author, or DOI..." class="sm:col-span-2 lg:col-span-4 h-10 rounded-lg px-3.5" />
          <select name="topic" class="lg:col-span-2 h-10 rounded-lg px-3">
            <option value="">All disciplines &amp; topics</option>
            {topic_options}
          </select>
          <select name="quartile" class="lg:col-span-2 h-10 rounded-lg px-3">
            <option value="">All quartiles</option>
            {"".join(f'<option value="{q}"{" selected" if quartile == q else ""}>{q}</option>' for q in ("Q1", "Q2", "Q3", "Q4"))}
          </select>
          <select name="core_rank" class="lg:col-span-2 h-10 rounded-lg px-3">
            <option value="">All CORE ranks</option>
            {"".join(f'<option value="{r}"{" selected" if core_rank == r else ""}>CORE {r}</option>' for r in ("A*", "A", "B", "C"))}
          </select>
          <div class="sm:col-span-2 lg:col-span-2 flex items-center gap-2">
            <button type="submit" class="btn-pill-primary flex-1 !h-10 !px-4 !text-[12.5px]">Filter</button>
            <a href="/papers" class="btn-pill-secondary !h-10 !px-3.5 !text-[12px]">Reset</a>
          </div>
        </div>
        <div class="flex flex-wrap items-center justify-between gap-x-5 gap-y-2.5 pt-3 border-t border-[#e8e8ea] text-[12.5px] text-[#5c5c5c]">
          <div class="flex flex-wrap items-center gap-x-4 gap-y-2">
            <label class="inline-flex items-center gap-1.5 cursor-pointer"><input type="checkbox" name="oa" value="true"{" checked" if open_access_only else ""} /> Open Access only</label>
            <label class="inline-flex items-center gap-1.5 cursor-pointer"><input type="checkbox" name="scopus_active" value="true"{" checked" if scopus_active_only else ""} /> Scopus active venue</label>
            <label class="inline-flex items-center gap-1.5">From year <input type="number" name="year_from" value="{_esc(year_from or '')}" placeholder="2017" class="w-20 h-8 rounded-lg px-2.5 text-xs" /></label>
            <label class="inline-flex items-center gap-1.5">Min citations <input type="number" name="min_citations" value="{_esc(min_citations or '')}" placeholder="10" class="w-20 h-8 rounded-lg px-2.5 text-xs" /></label>
          </div>
          <select name="sort_by" class="h-8 rounded-lg px-3 text-xs font-medium">
            <option value="relevance"{" selected" if sort_by == "relevance" else ""}>Sort: Relevance</option>
            <option value="citations"{" selected" if sort_by == "citations" else ""}>Sort: Citations</option>
            <option value="year"{" selected" if sort_by == "year" else ""}>Sort: Newest</option>
            <option value="score"{" selected" if sort_by == "score" else ""}>Sort: Bibliometric Score</option>
          </select>
        </div>
      </form>
    </section>

    <section class="space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2 text-[13px] text-[#5c5c5c]">
        <span>Showing {len(search_res['results'])} of {search_res['total']} verified records</span>
        <a href="/?tab=table" class="font-medium text-[#141314] hover:underline">Open Literature Review Matrix →</a>
      </div>
      <div class="space-y-4">{cards}</div>
      <div class="flex items-center justify-between pt-4 border-t border-[#e8e8ea] text-xs">
        <span>Page {search_res['page']}</span>
        <div class="flex gap-2">
          {f'<a href="{_esc(_build_query_url("/papers", q=query, topic=topic, year_from=year_from, year_to=year_to, quartile=quartile, core_rank=core_rank, oa="true" if open_access_only else "", work_type=work_type, min_citations=min_citations, scopus_active="true" if scopus_active_only else "", sort_by=sort_by if sort_by not in ("", "citations") else "", page=page-1 if page > 2 else ""))}" class="btn-pill-secondary !h-8 !px-3.5">Previous</a>' if page > 1 else ''}
          {f'<a href="{_esc(_build_query_url("/papers", q=query, topic=topic, year_from=year_from, year_to=year_to, quartile=quartile, core_rank=core_rank, oa="true" if open_access_only else "", work_type=work_type, min_citations=min_citations, scopus_active="true" if scopus_active_only else "", sort_by=sort_by if sort_by not in ("", "citations") else "", page=page+1))}" class="btn-pill-secondary !h-8 !px-3.5">Next</a>' if search_res['has_more'] else ''}
        </div>
      </div>
    </section>
    """
    return _render_directory_shell(
        title="Research Paper Directory — Verified Papers & Venue Metrics | ReFlow",
        description="Search and filter verified research papers by discipline, year, SCImago quartile, CORE rank, Open Access, and Scopus index status.",
        canonical_url=f"{base}/papers",
        body_html=body,
        active_nav="discover",
        robots="noindex, follow" if has_filters else "index, follow",
        json_ld={"@context": "https://schema.org", "@type": "CollectionPage", "name": "ReFlow Research Paper Directory", "url": f"{base}/papers"},
    )


def render_topics_index_html(base_url: str) -> str:
    catalog = get_directory_catalog()
    base = base_url.rstrip("/")
    topic_cards = "".join(
        f"""
        <a href="/topics/{_esc(t['slug'])}" class="framed-panel p-5 hover:border-[#ccccd2] transition flex flex-col justify-between gap-3">
          <div class="space-y-1.5">
            <div class="flex items-center justify-between gap-2">
              <h2 class="font-display text-[17px] font-medium text-[#141314]">{_esc(t['name'])}</h2>
              <span class="neutral-pill tabular-nums">{int(t['active_venue_count']):,} venues</span>
            </div>
            <p class="text-[13px] text-[#5c5c5c] leading-relaxed">{_esc(t['tagline'])}</p>
          </div>
          <span class="text-[12.5px] font-medium text-[#141314]">Explore topic &amp; Q1 venues →</span>
        </a>"""
        for t in (catalog.get("topics", []) + catalog["categories"])
    )
    body = f"""
    <section class="space-y-4">
      <span class="status-pill"><span class="dot"></span>Research Topics &amp; Disciplines</span>
      <h1 class="font-display text-[40px] sm:text-[52px] font-medium text-[#141314] leading-[1.03] tracking-[-0.03em]">
        Browse topics &amp; academic disciplines
      </h1>
      <p class="text-[16px] text-[#454545] max-w-[60ch]">Explore high-impact journals, curated papers, and starter review workflows organized by discipline.</p>
    </section>
    <section class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">{topic_cards}</section>
    """
    return _render_directory_shell(
        title="Research Topics & Disciplines | ReFlow Directory",
        description="Browse academic topics, top Q1 journals, and curated paper collections on ReFlow.",
        canonical_url=f"{base}/topics",
        body_html=body,
        active_nav="topics",
        json_ld={"@context": "https://schema.org", "@type": "CollectionPage", "name": "ReFlow Research Topics", "url": f"{base}/topics"},
    )


def render_journals_directory_html(
    base_url: str,
    *,
    query: str = "",
    quartile: str = "",
    area: str = "",
    open_access_only: bool = False,
    page: int = 1,
) -> str:
    base = base_url.rstrip("/")
    has_filters = any([query.strip(), quartile, area, open_access_only, page > 1])
    data = get_journals_directory(
        query=query,
        quartile=quartile,
        area=area,
        open_access_only=open_access_only,
        page=page,
        per_page=24,
    )
    rows = "".join(
        f"""
        <tr class="hover:bg-[#fafafb]">
          <td class="py-3 px-4 tabular-nums font-medium text-[#5c5c5c] whitespace-nowrap">#{v['rank']:,}</td>
          <td class="py-3 px-4 font-medium text-[#141314] min-w-[220px]">
            <a href="/journals/{_esc(v['slug'])}" class="hover:text-[#1e40af] hover:underline">{_esc(v['title'])}</a>
            <div class="text-[11.5px] font-normal text-[#5c5c5c]">{_esc(v.get('publisher') or 'Unknown publisher')}{f" · {_esc(v['country'])}" if v.get('country') else ""}</div>
          </td>
          <td class="py-3 px-4 whitespace-nowrap">{_venue_tier_badge(v)}</td>
          <td class="py-3 px-4 text-right tabular-nums whitespace-nowrap">{v.get('sjr') if v.get('sjr') is not None else '—'}</td>
          <td class="py-3 px-4 text-right tabular-nums whitespace-nowrap">{v.get('h_index') if v.get('h_index') is not None else '—'}</td>
          <td class="py-3 px-4 text-right tabular-nums whitespace-nowrap">{_esc(format_percentile(v.get('percentile'), short=True) or '—')}</td>
        </tr>"""
        for v in data["journals"]
    ) or '<tr><td colspan="6" class="p-8 text-center text-sm text-[#5c5c5c]">No journals matched those criteria.</td></tr>'

    body = f"""
    <section class="space-y-6">
      <div class="space-y-3 border-b border-[#e8e8ea] pb-6">
        <span class="status-pill"><span class="dot"></span>SCImago &amp; Scopus Journal Directory</span>
        <h1 class="font-display text-[36px] sm:text-[46px] font-medium text-[#141314] leading-[1.05] tracking-[-0.03em]">
          Journal profiles &amp; credibility directory
        </h1>
        <p class="text-[15.5px] text-[#454545] max-w-[60ch]">Verify active Scopus coverage, SCImago quartiles, H-index, and percentile standing across 32,000+ academic journals.</p>
      </div>
      <form action="/journals" method="get" class="framed-panel p-4 flex flex-wrap items-center gap-2.5 text-[13px]">
        <input type="text" name="q" value="{_esc(query)}" placeholder="Journal title or ISSN..." class="flex-1 min-w-[200px] h-10 rounded-lg px-3.5" />
        <select name="quartile" class="h-10 rounded-lg px-3">
          <option value="">All quartiles</option>
          {"".join(f'<option value="{q}"{" selected" if quartile == q else ""}>{q}</option>' for q in ("Q1", "Q2", "Q3", "Q4"))}
        </select>
        <label class="inline-flex items-center gap-1.5 text-xs text-[#5c5c5c] px-1 cursor-pointer"><input type="checkbox" name="oa" value="true"{" checked" if open_access_only else ""} /> Open Access</label>
        <div class="flex items-center gap-2">
          <button type="submit" class="btn-pill-primary !h-10 !px-5 !text-[12.5px]">Filter Journals</button>
          {'<a href="/journals" class="btn-pill-secondary !h-10 !px-3.5 !text-[12px]">Reset</a>' if has_filters else ''}
        </div>
      </form>
    </section>

    <section class="framed-panel">
      <div class="overflow-x-auto">
        <table class="w-full text-left text-[13px] border-collapse">
          <thead class="bg-[#fafafb] border-b border-[#e8e8ea] text-[#5c5c5c] text-[12px] font-medium">
            <tr><th class="py-2.5 px-4 whitespace-nowrap">Rank</th><th class="py-2.5 px-4">Journal</th><th class="py-2.5 px-4 whitespace-nowrap">Quartile</th><th class="py-2.5 px-4 text-right whitespace-nowrap">SJR</th><th class="py-2.5 px-4 text-right whitespace-nowrap">H-Index</th><th class="py-2.5 px-4 text-right whitespace-nowrap">Percentile</th></tr>
          </thead>
          <tbody class="divide-y divide-[#ececef]">{rows}</tbody>
        </table>
      </div>
      <div class="framed-foot text-xs">
        <span>Showing {len(data['journals'])} of {data['total']:,} active journals</span>
        <div class="flex gap-2">
          {f'<a href="{_esc(_build_query_url("/journals", page=page-1 if page > 2 else "", q=query, quartile=quartile, area=area, oa="true" if open_access_only else ""))}" class="btn-pill-secondary !h-7 !px-3">Previous</a>' if page > 1 else ''}
          {f'<a href="{_esc(_build_query_url("/journals", page=page+1, q=query, quartile=quartile, area=area, oa="true" if open_access_only else ""))}" class="btn-pill-secondary !h-7 !px-3">Next</a>' if data['has_more'] else ''}
        </div>
      </div>
    </section>
    """
    return _render_directory_shell(
        title="Journal Directory — SCImago Quartiles & Scopus Profiles | ReFlow",
        description="Browse 32,000+ academic journals with SCImago quartiles, SJR scores, H-index, and Scopus active coverage status.",
        canonical_url=f"{base}/journals",
        body_html=body,
        active_nav="journals",
        robots="noindex, follow" if has_filters else "index, follow",
        json_ld={"@context": "https://schema.org", "@type": "CollectionPage", "name": "ReFlow Journal Directory", "url": f"{base}/journals"},
    )


def render_journal_profile_html(slug: str, base_url: str) -> Optional[str]:
    detail = get_journal_profile_by_slug(slug)
    if not detail:
        return None
    j = detail["journal"]
    base = base_url.rstrip("/")
    canonical = f"{base}/journals/{j['slug']}"
    pct_label = format_percentile(j.get("percentile")) or "—"
    cats_html = "".join(
        f"""<span class="neutral-pill">{_esc(c['name'])}{f" ({_esc(c['quartile'])})" if c.get('quartile') else ''}</span>"""
        for c in (j.get("categories") or [])
    )
    paper_cards = "".join(_render_paper_card_html(p) for p in detail["papers"]) or (
        f'<div class="framed-panel p-6 text-sm text-[#5c5c5c]">Search articles in <strong>{_esc(j["title"])}</strong> inside the <a href="/?tab=discover&q={urllib.parse.quote(j["title"])}" class="underline">ReFlow workspace</a>.</div>'
    )
    body = f"""
    <div class="space-y-4">
      <div class="text-[13px] text-[#5c5c5c]"><a href="/journals" class="hover:underline">Journals</a> / <span>{_esc(j['title'])}</span></div>
      <div class="flex flex-wrap items-center gap-2">
        {_venue_tier_badge(j)}
        <span class="neutral-pill">Rank #{j.get('rank') or '—'} · {_esc(pct_label)}</span>
        {'<span class="status-pill"><span class="dot"></span>Scopus Active</span>' if j.get('is_active_in_scopus') else '<span class="neutral-pill">Check coverage</span>'}
        {'<span class="status-pill"><span class="dot"></span>Open Access</span>' if j.get('open_access') else ''}
      </div>
      <h1 class="font-display text-[36px] sm:text-[46px] font-medium text-[#141314] leading-[1.08]">{_esc(j['title'])}</h1>
      <p class="text-[15px] text-[#454545]">{_esc(j.get('publisher') or 'Independent publisher')}{f" · {_esc(j['country'])}" if j.get('country') else ""}{f" · ISSN {_esc(j['issn'])}" if j.get('issn') else ""}</p>
    </div>

    <div class="grid grid-cols-2 sm:grid-cols-4 gap-4 tabular-nums">
      <div class="framed-panel p-4"><div class="text-xs text-[#5c5c5c]">SJR Score</div><div class="font-display text-2xl font-medium mt-1">{j.get('sjr') if j.get('sjr') is not None else '—'}</div></div>
      <div class="framed-panel p-4"><div class="text-xs text-[#5c5c5c]">H-Index</div><div class="font-display text-2xl font-medium mt-1">{j.get('h_index') if j.get('h_index') is not None else '—'}</div></div>
      <div class="framed-panel p-4"><div class="text-xs text-[#5c5c5c]">Cites / Doc (2y)</div><div class="font-display text-2xl font-medium mt-1">{j.get('citations_doc_2years') if j.get('citations_doc_2years') is not None else '—'}</div></div>
      <div class="framed-panel p-4"><div class="text-xs text-[#5c5c5c]">Coverage</div><div class="font-display text-base font-medium mt-1">{_esc(j.get('coverage') or 'Current')}</div></div>
    </div>

    {f'<section class="space-y-3"><h2 class="font-display text-[20px] font-medium text-[#141314]">Subject Categories</h2><div class="flex flex-wrap gap-2">{cats_html}</div></section>' if cats_html else ''}

    <section class="space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h2 class="font-display text-[22px] font-medium text-[#141314]">Papers from this journal</h2>
        <a href="/?tab=discover&q={urllib.parse.quote(j['title'])}" class="btn-pill-primary !h-8 !px-4 !text-xs">Evaluate papers from {_esc(j['title'])} →</a>
      </div>
      <div class="space-y-4">{paper_cards}</div>
    </section>
    """
    return _render_directory_shell(
        title=f"{j['title']} — SCImago Quartile, SJR & Scopus Profile | ReFlow",
        description=f"Bibliometric profile for {j['title']}: quartile {j.get('best_quartile')}, SJR {j.get('sjr')}, H-index {j.get('h_index')}, and coverage status.",
        canonical_url=canonical,
        body_html=body,
        active_nav="journals",
        json_ld={
            "@context": "https://schema.org",
            "@type": "Periodical",
            "name": j["title"],
            "issn": j.get("issn") or "",
            "publisher": {"@type": "Organization", "name": j.get("publisher") or ""},
            "url": canonical,
        },
    )


def render_conferences_directory_html(
    base_url: str,
    *,
    query: str = "",
    rank: str = "",
    page: int = 1,
) -> str:
    base = base_url.rstrip("/")
    has_filters = any([query.strip(), rank, page > 1])
    data = get_conferences_directory(query=query, rank=rank, page=page, per_page=25)
    rows = "".join(
        f"""
        <tr class="hover:bg-[#fafafb]">
          <td class="py-3 px-4 font-medium text-[#141314] min-w-[240px]">{_esc(c['title'])}</td>
          <td class="py-3 px-4 text-[#5c5c5c] whitespace-nowrap">{_esc(c.get('acronym') or '—')}</td>
          <td class="py-3 px-4 whitespace-nowrap">{_venue_tier_badge({'core_rank': c['rank']})}</td>
          <td class="py-3 px-4 text-[#5c5c5c] whitespace-nowrap">{_esc(c.get('for_code') or '—')}</td>
          <td class="py-3 px-4 text-right whitespace-nowrap"><a href="/?tab=discover&q={urllib.parse.quote(c.get('acronym') or c['title'])}" class="text-xs font-medium text-[#1e40af] hover:underline whitespace-nowrap">Gather papers →</a></td>
        </tr>"""
        for c in data["conferences"]
    ) or '<tr><td colspan="5" class="p-8 text-center text-sm text-[#5c5c5c]">No conferences matched those criteria.</td></tr>'

    body = f"""
    <section class="space-y-6">
      <div class="space-y-3 border-b border-[#e8e8ea] pb-6">
        <span class="status-pill"><span class="dot"></span>CORE 2026 Conference Directory</span>
        <h1 class="font-display text-[36px] sm:text-[46px] font-medium text-[#141314] leading-[1.05] tracking-[-0.03em]">
          Ranked academic conferences
        </h1>
        <p class="text-[15.5px] text-[#454545] max-w-[60ch]">Browse 987 CORE 2026 computer science and engineering conference tiers (A*, A, B, C) and launch paper discovery per venue.</p>
      </div>
      <form action="/conferences" method="get" class="framed-panel p-4 flex flex-wrap items-center gap-2.5 text-[13px]">
        <input type="text" name="q" value="{_esc(query)}" placeholder="Conference name, acronym (NeurIPS, ICML), or FoR..." class="flex-1 min-w-[200px] h-10 rounded-lg px-3.5" />
        <select name="rank" class="h-10 rounded-lg px-3">
          <option value="">All CORE ranks</option>
          {"".join(f'<option value="{r}"{" selected" if rank == r else ""}>CORE {r}</option>' for r in ("A*", "A", "B", "C"))}
        </select>
        <div class="flex items-center gap-2">
          <button type="submit" class="btn-pill-primary !h-10 !px-5 !text-[12.5px]">Filter Conferences</button>
          {'<a href="/conferences" class="btn-pill-secondary !h-10 !px-3.5 !text-[12px]">Reset</a>' if has_filters else ''}
        </div>
      </form>
    </section>

    <section class="framed-panel">
      <div class="overflow-x-auto">
        <table class="w-full text-left text-[13px] border-collapse">
          <thead class="bg-[#fafafb] border-b border-[#e8e8ea] text-[#5c5c5c] text-[12px] font-medium">
            <tr><th class="py-2.5 px-4">Conference Title</th><th class="py-2.5 px-4 whitespace-nowrap">Acronym</th><th class="py-2.5 px-4 whitespace-nowrap">CORE Rank</th><th class="py-2.5 px-4 whitespace-nowrap">FoR</th><th class="py-2.5 px-4 text-right whitespace-nowrap">Workflow</th></tr>
          </thead>
          <tbody class="divide-y divide-[#ececef]">{rows}</tbody>
        </table>
      </div>
      <div class="framed-foot text-xs">
        <span>Showing {len(data['conferences'])} of {data['total']:,} ranked conferences</span>
        <div class="flex gap-2">
          {f'<a href="{_esc(_build_query_url("/conferences", page=page-1 if page > 2 else "", q=query, rank=rank))}" class="btn-pill-secondary !h-7 !px-3">Previous</a>' if page > 1 else ''}
          {f'<a href="{_esc(_build_query_url("/conferences", page=page+1, q=query, rank=rank))}" class="btn-pill-secondary !h-7 !px-3">Next</a>' if data['has_more'] else ''}
        </div>
      </div>
    </section>
    """
    return _render_directory_shell(
        title="Conference Directory — CORE 2026 A*/A/B/C Rankings | ReFlow",
        description="Browse 987 CORE 2026 ranked academic conferences by tier, acronym, and Field of Research.",
        canonical_url=f"{base}/conferences",
        body_html=body,
        active_nav="conferences",
        robots="noindex, follow" if has_filters else "index, follow",
        json_ld={"@context": "https://schema.org", "@type": "CollectionPage", "name": "ReFlow CORE Conference Directory", "url": f"{base}/conferences"},
    )


def render_collections_index_html(base_url: str) -> str:
    catalog = get_directory_catalog()
    base = base_url.rstrip("/")
    col_cards = "".join(
        f"""
        <a href="/collections/{_esc(col['slug'])}" class="framed-panel p-6 hover:border-[#ccccd2] transition flex flex-col justify-between gap-4">
          <div class="space-y-2">
            <span class="status-pill"><span class="dot"></span>{col['paper_count']} curated papers</span>
            <h2 class="font-display text-[20px] font-medium text-[#141314] leading-snug">{_esc(col['title'])}</h2>
            <p class="text-[13.5px] text-[#454545] leading-relaxed">{_esc(col['description'])}</p>
          </div>
          <span class="text-[13px] font-medium text-[#141314]">Open collection →</span>
        </a>"""
        for col in catalog["collections"]
    )
    body = f"""
    <section class="space-y-4">
      <span class="status-pill"><span class="dot"></span>Curated Research Collections</span>
      <h1 class="font-display text-[40px] sm:text-[52px] font-medium text-[#141314] leading-[1.03] tracking-[-0.03em]">
        Curated literature collections
      </h1>
      <p class="text-[16px] text-[#454545] max-w-[60ch]">Verified reading lists across active research domains — ready to import into your ReFlow Literature Review matrix.</p>
    </section>
    <section class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">{col_cards}</section>
    """
    return _render_directory_shell(
        title="Curated Research Collections | ReFlow Directory",
        description="Curated collections of high-impact papers ready to extract and organize into a structured literature review.",
        canonical_url=f"{base}/collections",
        body_html=body,
        active_nav="collections",
        json_ld={"@context": "https://schema.org", "@type": "CollectionPage", "name": "ReFlow Curated Collections", "url": f"{base}/collections"},
    )


def render_paper_detail_html(base_url: str, slug: Optional[str] = None, doi: Optional[str] = None) -> Optional[str]:
    detail = get_public_paper_detail(slug=slug, doi=doi)
    if not detail:
        return None
    p = detail["paper"]
    related = detail.get("related_papers") or []
    base = base_url.rstrip("/")
    canonical = (
        f"{base}/papers/{p['slug']}"
        if p.get("slug")
        else f"{base}/directory/paper?doi={urllib.parse.quote(str(p.get('doi') or ''))}"
    )
    eval_href = f"/?tab=evaluator&doi={_esc(p.get('doi', ''))}" if p.get("doi") else "/?tab=evaluator"
    journal_href = f"/journals/{_esc(p['journal_slug'])}" if p.get("journal_slug") else ""
    cat_href = f"/topics/{_esc(p['category_slug'])}" if p.get("category_slug") else ""
    cites = p.get("cited_by_count")
    bib_score = p.get("bibliometric_score")
    orig_link = p.get("landing_url") or (f"https://doi.org/{p['doi']}" if p.get("doi") else "")
    related_html = "".join(
        f"""
        <a href="/papers/{_esc(rp['slug'])}" class="framed-panel p-4 hover:border-[#ccccd2] transition block space-y-1">
          <div class="text-[13.5px] font-medium text-[#141314] leading-snug">{_esc(rp['title'])}</div>
          <div class="text-[11.5px] text-[#5c5c5c]">{_esc(rp['journal'])} · {_esc(rp.get('year') or '')}</div>
        </a>"""
        for rp in related
    )

    body = f"""
    <div class="space-y-4">
      <div class="text-[13px] text-[#5c5c5c]">
        <a href="/papers" class="hover:underline">Papers</a>
        {f' / <a href="{cat_href}" class="hover:underline">Topic</a>' if cat_href else ""}
        {f' / <a href="/collections/{_esc(p["collection_slug"])}" class="hover:underline">Collection</a>' if p.get("collection_slug") else ""}
        / <span>Paper Record</span>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        {_venue_tier_badge(p)}
        {f'<span class="neutral-pill">Score {bib_score}/100</span>' if bib_score is not None else ""}
        {f'<span class="neutral-pill">SJR {p["sjr"]}</span>' if p.get("sjr") is not None else ""}
        {f'<span class="neutral-pill">H-index {p["h_index"]}</span>' if p.get("h_index") is not None else ""}
        {f'<span class="neutral-pill tabular-nums">{int(cites):,} citations</span>' if cites is not None else ""}
        {'<span class="status-pill"><span class="dot"></span>Open Access</span>' if p.get("is_oa") else '<span class="neutral-pill">Publisher / Subscription</span>'}
        {'<span class="status-pill"><span class="dot"></span>Scopus Active</span>' if p.get("scopus_active") else ""}
      </div>
      <h1 class="font-display text-[32px] sm:text-[42px] font-medium text-[#141314] leading-[1.1]">{_esc(p['title'])}</h1>
      <p class="text-[15px] text-[#454545]">{_esc(p['author'])}</p>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,0.8fr)] gap-6 items-start">
      <div class="space-y-6 min-w-0">
        <div class="framed-panel p-6 space-y-5">
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-4 text-[13px] bg-[#f4f3f4] rounded-xl p-4">
            <div class="min-w-0"><span class="text-[#5c5c5c]">Publication venue</span><div class="font-medium text-[#141314] mt-0.5 break-words">{f'<a href="{journal_href}" class="text-[#1e40af] hover:underline">{_esc(p["journal"])}</a>' if journal_href else _esc(p['journal'])}</div></div>
            <div class="min-w-0"><span class="text-[#5c5c5c]">Year &amp; type</span><div class="font-medium text-[#141314] mt-0.5 tabular-nums">{_esc(p.get('year') or '—')} · {_esc(p.get('work_type') or 'article')}</div></div>
            <div class="min-w-0"><span class="text-[#5c5c5c]">Topic / Category</span><div class="text-[#141314] mt-0.5 break-words">{f'<a href="{cat_href}" class="text-[#1e40af] hover:underline">{_esc(p.get("topic") or "Research")}</a>' if cat_href else _esc(p.get('topic') or 'General')}</div></div>
            <div class="min-w-0"><span class="text-[#5c5c5c]">DOI &amp; original publication</span><div class="mt-0.5 break-all">{f'<a href="{_esc(orig_link)}" target="_blank" rel="noopener noreferrer" class="text-[#1e40af] hover:underline">{_esc(p.get("doi") or "Publisher link")}</a>' if orig_link else '—'}</div></div>
          </div>
          <div class="space-y-2">
            <h2 class="font-display text-[18px] font-medium text-[#141314]">Public Abstract / Original Summary</h2>
            <p class="text-[14.5px] text-[#454545] leading-relaxed">{_esc(p.get('summary') or 'Public abstract not provided by registry.')}</p>
            <p class="text-[11.5px] text-[#5c5c5c] pt-1">Bibliometric indicators reflect venue standing and citation metadata, not methodological quality.</p>
          </div>
        </div>

        {f'<section class="space-y-3"><h2 class="font-display text-[20px] font-medium text-[#141314]">Related Research Papers</h2><div class="grid grid-cols-1 sm:grid-cols-2 gap-3">{related_html}</div></section>' if related_html else ''}
      </div>

      <aside class="inset-stage space-y-4">
        <h2 class="font-display text-[19px] font-medium text-[#141314]">Continue in Your Private Workspace</h2>
        <p class="text-[13px] text-[#5c5c5c] leading-relaxed">
          Move this verified record directly into your private ReFlow research workflow with your context preserved.
        </p>
        <ul class="space-y-2 text-[12.5px] text-[#454545]">
          <li>• Automated methodology, dataset &amp; limitation extraction</li>
          <li>• Passage-level evidence &amp; section provenance</li>
          <li>• Project organization &amp; DOI deduplication</li>
          <li>• Side-by-side paper comparison &amp; gap analysis</li>
          <li>• 9-column CSV, Excel &amp; Markdown matrix export</li>
        </ul>
        <div class="space-y-2 pt-1">
          <a href="{eval_href}" class="btn-pill-primary w-full !h-10 !text-[13px]">Extract Methodology &amp; Save →</a>
          <a href="/?tab=projects" class="btn-pill-secondary w-full !h-9 !text-[12.5px]">Create Research Project</a>
          <a href="/?tab=table" class="btn-pill-secondary w-full !h-9 !text-[12.5px]">Build Literature Review</a>
        </div>
      </aside>
    </div>
    """
    return _render_directory_shell(
        title=f"{p['title']} — Research Paper & Venue Metrics | ReFlow",
        description=(p.get("summary") or p["title"])[:160],
        canonical_url=canonical,
        body_html=body,
        active_nav="discover",
        json_ld={
            "@context": "https://schema.org",
            "@type": "ScholarlyArticle",
            "headline": p["title"],
            "author": p["author"],
            "datePublished": p.get("year") or "",
            "isPartOf": {"@type": "Periodical", "name": p["journal"]},
            "identifier": p.get("doi") or "",
            "url": canonical,
        },
    )


def render_sitemap_xml(base_url: str) -> str:
    base = base_url.rstrip("/")
    catalog = get_directory_catalog()
    urls = [
        f"{base}/landing.html",
        f"{base}/papers",
        f"{base}/topics",
        f"{base}/journals",
        f"{base}/conferences",
        f"{base}/collections",
    ]
    for topic in catalog.get("topics", []):
        urls.append(f"{base}/topics/{topic['slug']}")
    for cat in RESEARCH_CATEGORIES:
        urls.append(f"{base}/topics/{cat['slug']}")
    for col in CURATED_COLLECTIONS:
        urls.append(f"{base}/collections/{col['slug']}")
    for p in CURATED_PAPERS:
        urls.append(f"{base}/papers/{p['slug']}")
    # Include top curated journals in sitemap without flooding with 32k thin pages
    top_journals = get_journals_directory(quartile="Q1", page=1, per_page=30).get("journals", [])
    for j in top_journals:
        urls.append(f"{base}/journals/{j['slug']}")

    entries = "\n".join(f"  <url><loc>{_esc(u)}</loc></url>" for u in urls)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{entries}
</urlset>"""
