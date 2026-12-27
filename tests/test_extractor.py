import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import app.extractor as ext_mod
import app.server as server_mod


OBSERVED_HYPERTENSION_ABSTRACT = (
    "This study aims to enhance individual hypertension risk prediction in Indonesia using machine learning (ML) models. "
    "The research investigates the predictive accuracy of models with and without incorporating personal hypertension history, "
    "seeking to understand how data limitations impact model performance in a low-resource setting. "
    "Data from the SATUSEHAT IndonesiaKu (ASIK) system were preprocessed and filtered to create a dataset of 9.58 million adult health records. "
    "Two primary model variations were compared: Model A (incorporating patient history) and Model B (excluding patient history). "
    "We evaluated the model using five algorithms: XGBoost, LightGBM, CatBoost, Logistic Regression, and Random Forest. "
    "Model performance was assessed using the Area Under the Curve (AUC), sensitivity, and specificity metrics. "
    "Model A achieved superior predictive accuracy (AUC = 0.85) compared to Model B (AUC = 0.78). "
    "To mitigate potential bias, Model B was selected for further in-depth development. "
    "Evaluation of model B reveals that XGBoost and LightGBM algorithm achieved the highest performance (AUC 0.78) and LightGBM emerged as the best algorithm based on its performance. "
    "SHAP analysis was conducted and identified key predictors such as age, family history of hypertension, body weight, and waist circumference. "
    "This study finds that while a patient's personal history of hypertension significantly enhances predictive accuracy, robust ML models can effectively predict hypertension risk using other accessible demographic, clinical, and lifestyle features. "
    "Model B offers a valuable and generalizable approach for broader risk screening, particularly where patient history may be unavailable or unreliable, while also providing insights into key modifiable and non-modifiable determinants of hypertension."
)


class ExtractionPipelineTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(server_mod.app)

    def test_observed_doi_separates_methodology_from_measured_auc_outcomes(self):
        mock_meta = {
            "title": "Prediction of Personalised Hypertension Using Machine Learning in Indonesian Population",
            "author": "Author A, Author B",
            "journal": "Journal of Medical Systems",
            "year": "2025",
            "doi": "10.1007/s10916-025-02253-5",
            "issn": "0148-5598",
            "issn_list": ["0148-5598"],
            "abstract": OBSERVED_HYPERTENSION_ABSTRACT,
            "topic": "Hypertension Prediction",
            "field": "Medicine",
            "source_data": {},
        }
        with patch.object(ext_mod, "load_config", return_value={"gemini_api_key": ""}), \
             patch.object(ext_mod, "search_openalex_work", return_value=mock_meta):
            res = ext_mod.extract_paper_info(doi="10.1007/s10916-025-02253-5")

        meth = res["methodology"]
        result = res["result"]
        details = res["extraction_details"]
        m_slots = details["methodology_details"]

        self.assertEqual(details["source_scope"], "abstract")
        # Measured AUC outcomes must NOT appear in methodology
        self.assertNotIn("0.85", meth)
        self.assertNotIn("0.78", meth)
        self.assertNotIn("emerged as the best", meth.lower())
        self.assertIn("9.58 million adult health records", meth)
        self.assertIn("XGBoost", meth)
        self.assertIn("Area Under the Curve", meth)

        # Measured outcomes belong in result
        self.assertIn("0.85", result)
        self.assertIn("0.78", result)
        self.assertIn("SHAP analysis", result)

        # Structured slots populated only from explicitly stated info (no invented training_and_validation)
        self.assertIn("SATUSEHAT", m_slots["dataset_and_source"])
        self.assertIn("9.58 million", m_slots["sample_size"])
        self.assertIn("LightGBM", m_slots["algorithms_or_methods"])
        self.assertIsNone(m_slots["training_and_validation"])
        self.assertGreater(len(details["evidence"]), 0)

    def test_structured_clinical_rct_non_ml_abstract(self):
        rct_abstract = (
            "Background: Resistant hypertension increases cardiovascular risk. "
            "Methods: A double-blind randomized controlled trial was conducted across 12 hospitals enrolling 450 patients aged 18-65. "
            "Participants were assigned to active therapy or placebo for 24 weeks, and primary outcomes were evaluated using Cox proportional hazards regression. "
            "Results: Active therapy reduced systolic blood pressure by 11.4 mmHg (95% CI 8.2-14.6, p < 0.001). "
            "Limitations: The small sample in a single-region cohort limits generalizability to broader populations. "
            "Conclusions: Targeted therapy offers practical clinical utility for outpatient management."
        )
        out = ext_mod.extract_sections_from_abstract(
            title="Targeted Antihypertensive Therapy Trial",
            abstract=rct_abstract,
            topic="Hypertension",
            field="Cardiology",
        )
        meth = out["methodology"]
        res = out["result"]
        lim = out["limitations"]
        rel = out["relevance"]
        m_slots = out["extraction_details"]["methodology_details"]

        self.assertIn("randomized controlled trial", meth.lower())
        self.assertIn("450 patients", meth)
        self.assertNotIn("11.4 mmHg", meth)
        self.assertNotIn("p < 0.001", meth)
        self.assertNotIn("benchmark", meth.lower())
        self.assertNotIn("machine learning", meth.lower())

        self.assertIn("11.4 mmHg", res)
        self.assertIn("p < 0.001", res)
        self.assertIn("generalizability", lim.lower())
        self.assertIn("clinical utility", rel.lower())
        self.assertIn("450 patients", m_slots["sample_size"])
        self.assertIn("Cox proportional hazards", m_slots["algorithms_or_methods"])

        sections_seen = {ev["section"] for ev in out["extraction_details"]["evidence"]}
        self.assertIn("Methods", sections_seen)
        self.assertIn("Results", sections_seen)

    def test_qualitative_social_science_and_systematic_review_papers(self):
        qual_abstract = (
            "Purpose: This qualitative study explores municipal climate adaptation governance. "
            "Methods: We conducted semi-structured interviews with 34 municipal policymakers and applied thematic coding across policy transcripts. "
            "Findings: Institutional silos and budget cycles delayed adaptation adoption across 72% of municipalities. "
            "Limitations: Selection bias from voluntary participation may limit transferability."
        )
        with patch.object(ext_mod, "load_config", return_value={"gemini_api_key": ""}):
            qual_out = ext_mod.extract_sections_from_abstract("Municipal Climate Governance", qual_abstract)

        self.assertIn("semi-structured interviews", qual_out["methodology"].lower())
        self.assertNotIn("72%", qual_out["methodology"])
        self.assertNotIn("benchmark", qual_out["methodology"].lower())
        self.assertIn("72%", qual_out["result"])
        self.assertIn("Selection bias", qual_out["limitations"])

        sr_abstract = (
            "Following PRISMA guidelines, we searched PubMed, Scopus, and Web of Science, screening 1,240 records and including 42 studies. "
            "Random-effects meta-analysis was performed using I² heterogeneity assessment. "
            "Results showed a pooled odds ratio of 1.64 (95% CI 1.32-2.04, p < 0.001)."
        )
        with patch.object(ext_mod, "load_config", return_value={"gemini_api_key": ""}):
            sr_out = ext_mod.extract_sections_from_abstract("Systematic Review of Telemedicine", sr_abstract)

        self.assertIn("PRISMA", sr_out["methodology"])
        self.assertNotIn("1.64", sr_out["methodology"])
        self.assertIn("1.64", sr_out["result"])
        self.assertIn("PubMed", sr_out["extraction_details"]["methodology_details"]["dataset_and_source"])

    def test_full_text_pdf_pages_and_section_page_references(self):
        fake_pages = [
            {"page": 1, "text": "Title: Multimodal ECG Arrhythmia Detection\nAbstract\nWe investigate arrhythmia classification."},
            {"page": 2, "text": "2. Materials and Methods\nData from MIMIC-IV comprising 18,500 patients were preprocessed using SMOTE and bandpass filtering. We trained a CNN using 5-fold cross-validation and assessed performance using F1-score and AUROC."},
            {"page": 3, "text": "3. Results\nThe CNN achieved an accuracy of 93.4% and F1-score of 0.91 across external cohorts."},
            {"page": 4, "text": "4. Discussion\nLimitations: Retrospective nature and single-center external cohort remain limitations."},
        ]
        with patch.object(ext_mod, "load_config", return_value={"gemini_api_key": ""}), \
             patch.object(ext_mod, "extract_pdf_pages", return_value=fake_pages), \
             patch.object(ext_mod, "search_openalex_work", return_value={}), \
             patch.object(ext_mod, "search_crossref", return_value={}):
            res = ext_mod.extract_paper_info(pdf_bytes=b"%PDF-1.4 dummy")

        details = res["extraction_details"]
        self.assertEqual(details["source_scope"], "full_text")
        self.assertEqual(details["page_count"], 4)
        self.assertNotIn("93.4%", res["methodology"])
        self.assertNotIn("0.91", res["methodology"])
        self.assertIn("5-fold cross-validation", res["methodology"])
        self.assertIn("93.4%", res["result"])

        m_slots = details["methodology_details"]
        self.assertIn("SMOTE", m_slots["preprocessing"])
        self.assertIn("5-fold cross-validation", m_slots["training_and_validation"])
        self.assertIn("18,500 patients", m_slots["sample_size"])

        meth_ev = [e for e in details["evidence"] if e["field"] == "methodology"]
        res_ev = [e for e in details["evidence"] if e["field"] == "result"]
        self.assertTrue(any(e["page"] == 2 for e in meth_ev))
        self.assertTrue(any(e["page"] == 3 for e in res_ev))

    def test_gemini_output_validated_and_doi_resolves_abstract_before_ai(self):
        mock_meta = {
            "title": "Radiograph Classification",
            "author": "Lee et al.",
            "journal": "Radiology AI",
            "year": "2024",
            "doi": "10.1000/rad.2024.1",
            "abstract": "We used 5-fold cross-validation on 2,000 radiographs from UK Biobank.",
            "source_data": {},
        }
        seen_ai_inputs = {}

        def fake_gemini(text, image_bytes=None, mime_type="image/png", source_scope="abstract"):
            seen_ai_inputs["text"] = text
            return {
                "title": "Radiograph Classification",
                "source_scope": "abstract",
                "methodology_details": {
                    "dataset_and_source": "UK Biobank",
                    "sample_size": "2,000 radiographs",
                    "training_and_validation": "5-fold cross-validation",
                    "evaluation_metrics": "AUC, accuracy",
                },
                # Simulate AI leaking an achieved metric sentence into methodology
                "methodology": "We trained a CNN using 5-fold cross-validation on 2,000 radiographs. The CNN achieved 96.5% accuracy (AUC = 0.98).",
                "result": "Outperformed baseline radiologist consensus.",
                "limitations": "",
                "relevance": "Supports triage workflows.",
                "evidence": [
                    {"field": "methodology", "quote": "The CNN achieved 96.5% accuracy (AUC = 0.98).", "section": "Abstract", "page": None},
                ],
            }

        with patch.object(ext_mod, "load_config", return_value={"gemini_api_key": "test-key"}), \
             patch.object(ext_mod, "search_openalex_work", return_value=mock_meta), \
             patch.object(ext_mod, "ai_extract_with_gemini", side_effect=fake_gemini):
            res = ext_mod.extract_paper_info(doi="10.1000/rad.2024.1")

        # Verify Gemini actually received the DOI-fetched abstract
        self.assertIn("UK Biobank", seen_ai_inputs["text"])
        # Verify validator stripped the leaked 96.5% / AUC = 0.98 sentence out of methodology into result
        self.assertNotIn("96.5%", res["methodology"])
        self.assertNotIn("0.98", res["methodology"])
        self.assertIn("96.5%", res["result"])
        self.assertIn("0.98", res["result"])
        self.assertEqual(res["limitations"], "Not explicitly reported in the available source.")
        # Evidence item with measured outcome reclassified from methodology to result
        self.assertEqual(res["extraction_details"]["evidence"][0]["field"], "result")

    def test_observed_doi_abstract_has_no_explicit_limitations_and_no_boilerplate(self):
        mock_meta = {
            "title": "Prediction of Personalised Hypertension Using Machine Learning in Indonesian Population",
            "author": "Author A, Author B",
            "journal": "Journal of Medical Systems",
            "year": "2025",
            "doi": "10.1007/s10916-025-02253-5",
            "abstract": OBSERVED_HYPERTENSION_ABSTRACT,
            "source_data": {},
        }
        with patch.object(ext_mod, "load_config", return_value={"gemini_api_key": ""}), \
             patch.object(ext_mod, "search_openalex_work", return_value=mock_meta):
            res = ext_mod.extract_paper_info(doi="10.1007/s10916-025-02253-5")

        lim_details = res["extraction_details"]["limitations_details"]
        self.assertEqual(res["limitations"], "Not explicitly reported in the available source.")
        self.assertEqual(lim_details["status"], "none_reported")
        self.assertIsNone(lim_details["author_reported"])
        self.assertIsNone(lim_details["inferred_observations"])
        self.assertNotIn("benchmark datasets", res["limitations"].lower())

    def test_ambiguous_statements_prior_work_and_mitigations_not_treated_as_limitations(self):
        ambiguous_abstract = (
            "Background: Previous studies suffered from small sample sizes and limited generalizability. "
            "This study investigates how missing data impacts predictive modeling. "
            "Methods: To mitigate potential selection bias, we performed propensity score matching across 1,500 patient records. "
            "Results: Propensity-matched models achieved an AUC of 0.81."
        )
        with patch.object(ext_mod, "load_config", return_value={"gemini_api_key": ""}):
            out = ext_mod.extract_sections_from_abstract("Ambiguous Limitations Study", ambiguous_abstract)

        lim_details = out["extraction_details"]["limitations_details"]
        self.assertEqual(out["limitations"], "Not explicitly reported in the available source.")
        self.assertEqual(lim_details["status"], "none_reported")
        self.assertIsNone(lim_details["author_reported"])

    def test_full_text_prioritizes_dedicated_limitations_discussion_and_conclusion(self):
        fake_pages = [
            {"page": 1, "text": "Introduction\nPrior studies suffered from small sample sizes."},
            {"page": 2, "text": "Methods\nWe conducted a cohort study of 3,000 patients."},
            {"page": 3, "text": "Discussion\nOur single-center design may limit generalizability to rural clinics."},
            {"page": 4, "text": "Limitations\nA major strength of this study is prospective follow-up. However, residual confounding and lack of external validation remain key limitations of this study."},
            {"page": 5, "text": "Conclusions\nFurther external validation is needed before clinical deployment."},
        ]
        with patch.object(ext_mod, "load_config", return_value={"gemini_api_key": ""}), \
             patch.object(ext_mod, "extract_pdf_pages", return_value=fake_pages), \
             patch.object(ext_mod, "search_openalex_work", return_value={}), \
             patch.object(ext_mod, "search_crossref", return_value={}):
            res = ext_mod.extract_paper_info(pdf_bytes=b"%PDF-1.4 dummy")

        lim = res["limitations"]
        lim_details = res["extraction_details"]["limitations_details"]
        self.assertEqual(lim_details["status"], "author_reported")
        self.assertIn("residual confounding", lim)
        self.assertIn("single-center design", lim)
        self.assertNotIn("A major strength", lim)
        self.assertNotIn("Prior studies suffered", lim)
        # Dedicated Limitations section (page 4) should appear before Discussion (page 3)
        self.assertLess(lim.index("residual confounding"), lim.index("single-center design"))

        lim_ev = [e for e in res["extraction_details"]["evidence"] if e["field"] == "limitations"]
        self.assertTrue(any(e["section"] == "Limitations" and e["page"] == 4 and e["source_type"] == "author_reported" for e in lim_ev))
        self.assertTrue(any(e["section"] == "Discussion" and e["page"] == 3 and e["source_type"] == "author_reported" for e in lim_ev))

    def test_gemini_separates_author_reported_vs_inferred_and_blocks_boilerplate(self):
        mock_meta = {
            "title": "Clinical NLP Study",
            "author": "Kim et al.",
            "journal": "JAMIA",
            "year": "2025",
            "doi": "10.1000/jamia.2025.1",
            "abstract": "We evaluated clinical notes from 500 patients. Limitations of this study include single-hospital data.",
            "source_data": {},
        }

        def fake_gemini_both(text, image_bytes=None, mime_type="image/png", source_scope="abstract"):
            return {
                "title": "Clinical NLP Study",
                "source_scope": "abstract",
                "methodology": "Evaluated clinical notes from 500 patients.",
                "result": "Extracted clinical entities.",
                "author_reported_limitations": "Limitations of this study include single-hospital data.",
                "inferred_limitations": "Reliance on a single-hospital sample of 500 patients may limit transferability across institutions.",
                "evidence": [
                    {"field": "limitations", "source_type": "author_reported", "quote": "Limitations of this study include single-hospital data.", "section": "Abstract", "page": None},
                ],
            }

        with patch.object(ext_mod, "load_config", return_value={"gemini_api_key": "test-key"}), \
             patch.object(ext_mod, "search_openalex_work", return_value=mock_meta), \
             patch.object(ext_mod, "ai_extract_with_gemini", side_effect=fake_gemini_both):
            res_both = ext_mod.extract_paper_info(doi="10.1000/jamia.2025.1")

        lim_d = res_both["extraction_details"]["limitations_details"]
        self.assertEqual(lim_d["status"], "author_and_inferred")
        self.assertEqual(lim_d["author_reported"], "Limitations of this study include single-hospital data.")
        self.assertIn("single-hospital sample", lim_d["inferred_observations"])
        self.assertIn("AI-inferred observations:", res_both["limitations"])

        # Boilerplate injected by AI must be blocked
        def fake_gemini_boilerplate(text, image_bytes=None, mime_type="image/png", source_scope="abstract"):
            return {
                "title": "Sparse Clinical Study",
                "source_scope": "abstract",
                "methodology": "Evaluated clinical notes from 500 patients.",
                "result": "Extracted clinical entities.",
                "author_reported_limitations": "Evaluation scope constrained to tested benchmark datasets; requires domain generalization.",
                "inferred_limitations": None,
                "evidence": [],
            }

        meta_no_lim = {**mock_meta, "abstract": "We evaluated clinical notes from 500 patients."}
        with patch.object(ext_mod, "load_config", return_value={"gemini_api_key": "test-key"}), \
             patch.object(ext_mod, "search_openalex_work", return_value=meta_no_lim), \
             patch.object(ext_mod, "ai_extract_with_gemini", side_effect=fake_gemini_boilerplate):
            res_bp = ext_mod.extract_paper_info(doi="10.1000/jamia.2025.1")

        self.assertEqual(res_bp["limitations"], "Not explicitly reported in the available source.")
        self.assertEqual(res_bp["extraction_details"]["limitations_details"]["status"], "none_reported")

    def test_metadata_only_does_not_invent_methods_or_results(self):
        with patch.object(ext_mod, "load_config", return_value={"gemini_api_key": ""}):
            out = ext_mod.extract_sections_from_abstract("Sparse Paper Title", "")
        self.assertEqual(out["extraction_details"]["source_scope"], "metadata_only")
        self.assertEqual(out["extraction_details"]["limitations_details"]["status"], "source_unavailable")
        self.assertIn("Source text unavailable", out["limitations"])
        self.assertIn("No explicit methodology", out["methodology"])
        self.assertIn("No explicit empirical results", out["result"])
        self.assertIsNone(out["extraction_details"]["methodology_details"]["algorithms_or_methods"])

    def test_api_endpoints_return_validated_extraction_schema(self):
        with patch.object(ext_mod, "load_config", return_value={"gemini_api_key": ""}):
            resp = self.client.post(
                "/api/papers/extract-from-search",
                json={
                    "title": "Hypertension ML Study",
                    "abstract": OBSERVED_HYPERTENSION_ABSTRACT,
                    "topic": "Hypertension",
                    "field": "Medicine",
                },
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertTrue(data["success"])
        sec = data["sections"]
        self.assertNotIn("0.85", sec["methodology"])
        self.assertIn("0.85", sec["result"])
        self.assertIn("extraction_details", sec)
        self.assertEqual(sec["extraction_details"]["source_scope"], "abstract")


if __name__ == "__main__":
    unittest.main()
