import html
import json
from typing import Optional

from .academic_api import clean_doi, search_crossref, search_openalex_work, search_papers
from .rankings import lookup_core_conference, lookup_sjr_venue, search_venues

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
_COLLECTION_BY_SLUG = {c["slug"]: c for c in CURATED_COLLECTIONS}
_PAPER_BY_SLUG = {p["slug"]: p for p in CURATED_PAPERS}

_ENRICHED_CATALOG_CACHE: Optional[dict] = None


def _enrich_paper_venue_badge(paper: dict) -> dict:
    item = dict(paper)
    sjr = lookup_sjr_venue(journal_name=item.get("journal"), issns=item.get("issn"))
    core = lookup_core_conference(item.get("journal", ""))
    item["quartile"] = sjr.get("best_quartile") if sjr.get("found") else "Unranked"
    item["sjr"] = sjr.get("sjr") if sjr.get("found") else None
    item["h_index"] = sjr.get("h_index") if sjr.get("found") else None
    item["scopus_active"] = bool(sjr.get("is_active_in_scopus")) if sjr.get("found") else False
    item["core_rank"] = core.get("rank") if core.get("found") else None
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
        "collections": collections_out,
        "papers": enriched_papers,
    }
    return _ENRICHED_CATALOG_CACHE


def get_category_detail(slug: str) -> Optional[dict]:
    cat = _CATEGORY_BY_SLUG.get(slug)
    if not cat:
        return None
    catalog = get_directory_catalog()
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


def get_collection_detail(slug: str) -> Optional[dict]:
    catalog = get_directory_catalog()
    for col in catalog["collections"]:
        if col["slug"] == slug:
            cat = _CATEGORY_BY_SLUG.get(col["category_slug"])
            return {"collection": col, "category": cat}
    return None


def get_public_paper_detail(slug: Optional[str] = None, doi: Optional[str] = None) -> Optional[dict]:
    catalog = get_directory_catalog()
    if slug:
        for p in catalog["papers"]:
            if p["slug"] == slug:
                return {"paper": p, "source": "curated"}
        return None

    cleaned_doi = clean_doi(doi or "")
    if not cleaned_doi:
        return None

    for p in catalog["papers"]:
        if p["doi"].lower() == cleaned_doi.lower():
            return {"paper": p, "source": "curated"}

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
        "landing_url": work.get("landing_url") or "",
    })
    return {"paper": enriched, "source": "registry"}


def search_public_directory(query: str, per_page: int = 12) -> dict:
    q = (query or "").strip()
    if not q:
        catalog = get_directory_catalog()
        return {"query": "", "local_matches": catalog["papers"], "remote_matches": []}

    q_lower = q.lower()
    catalog = get_directory_catalog()
    local_matches = [
        p for p in catalog["papers"]
        if q_lower in p["title"].lower()
        or q_lower in p["author"].lower()
        or q_lower in p["journal"].lower()
        or q_lower in p["topic"].lower()
        or q_lower in p["summary"].lower()
        or q_lower in p["doi"].lower()
    ]

    raw = search_papers(query=q, provider="auto", core_only=False, sort_by="relevance", page=1, per_page=per_page)
    remote_matches = []
    seen_dois = {p["doi"].lower() for p in local_matches if p.get("doi")}
    for w in raw.get("results", []):
        doi = (w.get("doi") or "").strip()
        if doi and doi.lower() in seen_dois:
            continue
        remote_matches.append(_enrich_paper_venue_badge({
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
        }))
    return {
        "query": q,
        "provider": raw.get("provider", "openalex"),
        "local_matches": local_matches,
        "remote_matches": remote_matches,
    }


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
    return f'<span class="inline-flex items-center px-2.5 h-6 rounded-full text-[11px] font-medium {cls}">{_esc(label)}</span>'


def _render_directory_shell(
    *,
    title: str,
    description: str,
    canonical_url: str,
    body_html: str,
    json_ld: Optional[dict] = None,
) -> str:
    ld_script = (
        f'<script type="application/ld+json">{json.dumps(json_ld)}</script>'
        if json_ld
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <link rel="icon" type="image/svg+xml" href="/favicon.svg?v=1" />
  <title>{_esc(title)}</title>
  <meta name="description" content="{_esc(description)}" />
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
  <link rel="stylesheet" href="/css/style.css?v=14" />
</head>
<body class="flex flex-col bg-[#fcfcfd] text-[#141314]">
  <header class="app-header">
    <div class="app-header-inner">
      <a href="/landing.html" class="brand-logo-link inline-flex items-center gap-2.5 shrink-0" aria-label="ReFlow home" data-tooltip="ReFlow · Overview">
        <svg class="brand-mark" width="24" height="24" viewBox="0 0 28 28" fill="none" aria-hidden="true">
          <rect width="28" height="28" rx="8" fill="#141314"/>
          <path d="M8 10.5H20" stroke="#fcfcfd" stroke-width="2" stroke-linecap="round"/>
          <path d="M8 15H16" stroke="#fcfcfd" stroke-width="2" stroke-linecap="round"/>
          <path d="M8 19.5H12.5" stroke="#fcfcfd" stroke-width="2" stroke-linecap="round"/>
        </svg>
        <span class="font-display text-[18px] font-medium tracking-[-0.02em] text-[#141314]">ReFlow</span>
      </a>

      <nav class="app-nav" aria-label="Directory navigation">
        <a href="/directory" class="nav-tab-active"><span>Directory</span></a>
        <a href="/directory#categories" class="nav-tab"><span>Categories</span></a>
        <a href="/directory#collections" class="nav-tab"><span>Collections</span></a>
        <a href="/" class="nav-tab"><span>Private Workspace</span></a>
      </nav>

      <div class="flex items-center gap-2 shrink-0">
        <a href="/landing.html#pricing" class="btn-pill-secondary !h-9 !px-4 !text-[13px] hidden md:inline-flex">Plans</a>
        <a href="/" class="btn-pill-primary !h-9 !px-4 !text-[12.5px]">Open Workspace</a>
      </div>
    </div>
  </header>

  <main class="flex-1 w-full max-w-[1360px] mx-auto px-6 py-12 md:py-16 space-y-12">
    {body_html}
  </main>

  <footer class="app-footer">
    <div class="max-w-[1360px] mx-auto px-6 flex flex-wrap items-center justify-between gap-4 text-[13px] text-[#5c5c5c]">
      <div class="flex flex-wrap items-center gap-3">
        <a href="/landing.html" class="font-display font-medium text-[#141314]">ReFlow</a>
        <span>·</span>
        <span>Public Research Directory · Free scholarly metadata &amp; SCImago/CORE rankings.</span>
      </div>
      <div class="flex items-center gap-5">
        <a href="/directory" class="hover:text-[#141314] transition">Directory</a>
        <a href="/" class="hover:text-[#141314] transition">Workspace</a>
        <a href="/landing.html#pricing" class="hover:text-[#141314] transition">Free &amp; Pro</a>
      </div>
    </div>
  </footer>
</body>
</html>"""


def _render_paper_card_html(p: dict) -> str:
    detail_href = (
        f"/directory/paper/{_esc(p['slug'])}"
        if p.get("slug")
        else f"/directory/paper?doi={_esc(p.get('doi', ''))}"
    )
    eval_href = f"/?tab=evaluator&doi={_esc(p.get('doi', ''))}" if p.get("doi") else "/?tab=evaluator"
    return f"""
    <article class="paper-card p-6 space-y-4">
      <div class="flex flex-col md:flex-row md:items-start justify-between gap-4">
        <div class="space-y-1.5 flex-1">
          <div class="flex flex-wrap items-center gap-2 text-[12px] text-[#5c5c5c]">
            <span>{_esc(p.get('year') or '—')}</span>
            {f'<span>·</span><span>{_esc(p["topic"])}</span>' if p.get("topic") else ""}
            {f'<span>·</span><a href="https://doi.org/{_esc(p["doi"])}" target="_blank" rel="noopener noreferrer" class="underline decoration-[#d4d4dc] underline-offset-2 hover:text-[#141314]">{_esc(p["doi"])}</a>' if p.get("doi") else ""}
          </div>
          <h3 class="font-display text-[19px] font-medium text-[#141314] leading-snug">
            <a href="{detail_href}" class="hover:text-[#1e40af] transition">{_esc(p['title'])}</a>
          </h3>
          <p class="text-[13px] text-[#454545]">{_esc(p['author'])}</p>
          <div class="text-[13px] font-medium text-[#141314]">{_esc(p['journal'])}</div>
        </div>
        <div class="flex flex-wrap items-center gap-1.5 shrink-0">
          {_venue_tier_badge(p)}
          {f'<span class="neutral-pill">SJR {p["sjr"]}</span>' if p.get("sjr") is not None else ""}
          {'<span class="status-pill"><span class="dot"></span>Scopus Active</span>' if p.get("scopus_active") else ""}
        </div>
      </div>
      {f'<p class="text-[13.5px] text-[#454545] leading-relaxed">{_esc(p["summary"])}</p>' if p.get("summary") else ""}
      <div class="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-[#e8e8ea]">
        <a href="{detail_href}" class="text-[12.5px] font-medium text-[#141314] hover:underline underline-offset-4">Public paper metadata →</a>
        <a href="{eval_href}" class="btn-pill-primary !h-8 !px-4 !text-[12px]">Extract methods &amp; save to workspace</a>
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
        <a href="/directory/category/{_esc(c['slug'])}" class="framed-panel p-5 hover:border-[#ccccd2] transition flex flex-col justify-between gap-3">
          <div class="space-y-1.5">
            <div class="flex items-center justify-between gap-2">
              <h3 class="font-display text-[17px] font-medium text-[#141314]">{_esc(c['name'])}</h3>
              <span class="neutral-pill tabular-nums">{int(c['active_venue_count']):,} venues</span>
            </div>
            <p class="text-[13px] text-[#5c5c5c] leading-relaxed">{_esc(c['tagline'])}</p>
          </div>
          <span class="text-[12.5px] font-medium text-[#141314]">Browse category →</span>
        </a>"""
        for c in catalog["categories"]
    )

    col_cards = "".join(
        f"""
        <a href="/directory/collection/{_esc(col['slug'])}" class="framed-panel p-6 hover:border-[#ccccd2] transition flex flex-col justify-between gap-4">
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
    <section class="grid grid-cols-1 lg:grid-cols-[1.1fr_0.9fr] gap-10 items-center">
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
            <span>Private Workflow (Free &amp; Pro)</span>
          </div>
          <div class="p-3.5 grid grid-cols-2 gap-4"><span>Curated topic &amp; paper index</span><span class="font-medium text-[#141314]">Topic-grouped research projects</span></div>
          <div class="p-3.5 grid grid-cols-2 gap-4"><span>SCImago &amp; CORE tier snapshots</span><span class="font-medium text-[#141314]">Evidence-backed method extraction</span></div>
          <div class="p-3.5 grid grid-cols-2 gap-4"><span>Curated reading collections</span><span class="font-medium text-[#141314]">9-column synthesis &amp; matrix exports</span></div>
          <div class="p-3.5 grid grid-cols-2 gap-4"><span>Public paper &amp; venue metadata</span><span class="font-medium text-[#141314]">Side-by-side paper comparison</span></div>
        </div>
        <div class="flex flex-wrap gap-2">
          <a href="/" class="btn-pill-primary !h-9 !px-5 !text-[13px]">Start Research Workflow</a>
          <a href="/landing.html#pricing" class="btn-pill-secondary !h-9 !px-4 !text-[13px]">Compare Free &amp; Pro</a>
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
        canonical_url=f"{base}/directory",
        body_html=body,
        json_ld={
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": "ReFlow Research Directory & Workflow Entry",
            "url": f"{base}/directory",
            "description": "Public research categories, curated collections, and verified metadata connecting directly to ReFlow's end-to-end literature review workflow.",
        },
    )


def render_category_page_html(slug: str, base_url: str) -> Optional[str]:
    detail = get_category_detail(slug)
    if not detail:
        return None
    cat = detail["category"]
    base = base_url.rstrip("/")
    canonical = f"{base}/directory/category/{cat['slug']}"

    venue_rows = "".join(
        f"""
        <tr class="hover:bg-[#fafafb]">
          <td class="py-3 px-4 tabular-nums font-medium text-[#5c5c5c]">#{v['rank']:,}</td>
          <td class="py-3 px-4 font-medium text-[#141314]">{_esc(v['title'])}<div class="text-[11.5px] font-normal text-[#5c5c5c]">{_esc(v.get('publisher') or '')}</div></td>
          <td class="py-3 px-4">{_venue_tier_badge(v)}</td>
          <td class="py-3 px-4 text-right tabular-nums">{v.get('sjr') if v.get('sjr') is not None else '—'}</td>
          <td class="py-3 px-4 text-right tabular-nums">{v.get('h_index') if v.get('h_index') is not None else '—'}</td>
        </tr>"""
        for v in detail["top_q1_venues"]
    )
    paper_cards = "".join(_render_paper_card_html(p) for p in detail["papers"]) or (
        '<div class="framed-panel p-6 text-sm text-[#5c5c5c]">Use one of the topic queries above in the workspace to discover papers in this discipline.</div>'
    )
    query_links = "".join(
        f'<a href="/directory?q={_esc(q)}" class="btn-pill-secondary !h-8 !px-3.5 !text-xs">{_esc(q)}</a>'
        for q in cat.get("queries", [])
    )

    body = f"""
    <div class="space-y-4">
      <div class="text-[13px] text-[#5c5c5c]"><a href="/directory" class="hover:underline">Directory</a> / <span>{_esc(cat['name'])}</span></div>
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
        canonical_url=canonical,
        body_html=body,
        json_ld={"@context": "https://schema.org", "@type": "CollectionPage", "name": col["title"], "url": canonical},
    )


def render_paper_detail_html(base_url: str, slug: Optional[str] = None, doi: Optional[str] = None) -> Optional[str]:
    detail = get_public_paper_detail(slug=slug, doi=doi)
    if not detail:
        return None
    p = detail["paper"]
    base = base_url.rstrip("/")
    canonical = (
        f"{base}/directory/paper/{p['slug']}"
        if p.get("slug")
        else f"{base}/directory/paper?doi={p.get('doi', '')}"
    )
    eval_href = f"/?tab=evaluator&doi={_esc(p.get('doi', ''))}" if p.get("doi") else "/?tab=evaluator"

    body = f"""
    <div class="space-y-4">
      <div class="text-[13px] text-[#5c5c5c]">
        <a href="/directory" class="hover:underline">Directory</a>
        {f' / <a href="/directory/collection/{_esc(p["collection_slug"])}" class="hover:underline">Collection</a>' if p.get("collection_slug") else ""}
        / <span>Paper Metadata</span>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        {_venue_tier_badge(p)}
        {f'<span class="neutral-pill">SJR {p["sjr"]}</span>' if p.get("sjr") is not None else ""}
        {f'<span class="neutral-pill">H-index {p["h_index"]}</span>' if p.get("h_index") is not None else ""}
        {'<span class="status-pill"><span class="dot"></span>Scopus Active</span>' if p.get("scopus_active") else ""}
      </div>
      <h1 class="font-display text-[32px] sm:text-[42px] font-medium text-[#141314] leading-[1.1]">{_esc(p['title'])}</h1>
      <p class="text-[15px] text-[#454545]">{_esc(p['author'])}</p>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-[1.35fr_0.65fr] gap-6 items-start">
      <div class="framed-panel p-6 space-y-5">
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-4 text-[13px] bg-[#f4f3f4] rounded-xl p-4">
          <div><span class="text-[#5c5c5c]">Publication venue</span><div class="font-medium text-[#141314] mt-0.5">{_esc(p['journal'])}</div></div>
          <div><span class="text-[#5c5c5c]">Year</span><div class="font-medium text-[#141314] mt-0.5 tabular-nums">{_esc(p.get('year') or '—')}</div></div>
          <div><span class="text-[#5c5c5c]">Topic</span><div class="text-[#141314] mt-0.5">{_esc(p.get('topic') or 'General')}</div></div>
          <div><span class="text-[#5c5c5c]">DOI</span><div class="mt-0.5">{f'<a href="https://doi.org/{_esc(p["doi"])}" target="_blank" rel="noopener noreferrer" class="text-[#1e40af] hover:underline">{_esc(p["doi"])}</a>' if p.get("doi") else '—'}</div></div>
        </div>
        <div class="space-y-2">
          <h2 class="font-display text-[18px] font-medium text-[#141314]">Public Abstract / Summary</h2>
          <p class="text-[14.5px] text-[#454545] leading-relaxed">{_esc(p.get('summary') or 'Public abstract not provided by registry.')}</p>
        </div>
      </div>

      <aside class="inset-stage space-y-4">
        <h2 class="font-display text-[19px] font-medium text-[#141314]">Analyze in Private Workspace</h2>
        <p class="text-[13px] text-[#5c5c5c] leading-relaxed">
          Convert this public record into a structured entry in your personal research project with separated Methodology, Results, Limitations, and Relevance.
        </p>
        <ul class="space-y-2 text-[12.5px] text-[#454545]">
          <li>• Automated methodology &amp; limitation extraction</li>
          <li>• Source passage &amp; section provenance</li>
          <li>• Side-by-side paper comparison matrix</li>
          <li>• CSV, Excel &amp; Markdown export</li>
        </ul>
        <a href="{eval_href}" class="btn-pill-primary w-full !h-10 !text-[13px]">Extract &amp; Save to Workspace →</a>
      </aside>
    </div>
    """
    return _render_directory_shell(
        title=f"{p['title']} — Public Paper Metadata | ReFlow",
        description=(p.get("summary") or p["title"])[:160],
        canonical_url=canonical,
        body_html=body,
        json_ld={
            "@context": "https://schema.org",
            "@type": "ScholarlyArticle",
            "headline": p["title"],
            "datePublished": p.get("year") or "",
            "isPartOf": {"@type": "Periodical", "name": p["journal"]},
            "identifier": p.get("doi") or "",
            "url": canonical,
        },
    )


def render_sitemap_xml(base_url: str) -> str:
    base = base_url.rstrip("/")
    urls = [f"{base}/", f"{base}/landing.html", f"{base}/directory"]
    for cat in RESEARCH_CATEGORIES:
        urls.append(f"{base}/directory/category/{cat['slug']}")
    for col in CURATED_COLLECTIONS:
        urls.append(f"{base}/directory/collection/{col['slug']}")
    for p in CURATED_PAPERS:
        urls.append(f"{base}/directory/paper/{p['slug']}")

    entries = "\n".join(f"  <url><loc>{_esc(u)}</loc></url>" for u in urls)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{entries}
</urlset>"""
