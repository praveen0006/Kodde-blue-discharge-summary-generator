import os
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable
from reportlab.lib import colors

def generate_pdf(filename: str, title: str, doc_type: str, paragraphs: list, alert_indices: list = None):
    """Factory helper to build a single clean, standardized clinical PDF."""
    doc = SimpleDocTemplate(
        filename,
        pagesize=letter,
        rightMargin=40, leftMargin=40,
        topMargin=40, bottomMargin=40
    )
    
    styles = getSampleStyleSheet()
    
    title_style = ParagraphStyle(
        'DocTitle',
        parent=styles['Heading1'],
        fontSize=18, leading=22,
        textColor=colors.HexColor('#1A365D'),
        spaceAfter=4
    )
    section_style = ParagraphStyle(
        'SectionHeader',
        parent=styles['Heading2'],
        fontSize=12, leading=16,
        textColor=colors.HexColor('#2B6CB0'),
        spaceBefore=10, spaceAfter=4
    )
    body_style = ParagraphStyle(
        'ClinicalBody',
        parent=styles['BodyText'],
        fontSize=10, leading=14,
        textColor=colors.HexColor('#2D3748'),
        spaceAfter=6
    )
    alert_style = ParagraphStyle(
        'AlertBody',
        parent=body_style,
        textColor=colors.HexColor('#9B2C2C'),
        fontName='Helvetica-Bold'
    )

    story = []
    
    # Render Standardized BLU+ Quality Controls Headers
    story.append(Paragraph(title, title_style))
    story.append(Paragraph(f"<b>System Framework Ingestion Map:</b> {doc_type} | Target Asset: {filename}", body_style))
    story.append(Spacer(1, 6))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor('#1A365D'), spaceAfter=10))
    
    for idx, text in enumerate(paragraphs):
        if text.startswith("### "):
            story.append(Paragraph(text.replace("### ", ""), section_style))
        elif alert_indices and idx in alert_indices:
            story.append(Paragraph(text, alert_style))
        else:
            story.append(Paragraph(text, body_style))
            
    doc.build(story)
    print(f"  -> Generated: {filename}")


def build_all_10_test_pdfs():
    print("=====================================================================")
    print("INITIALIZING CLINICAL TEST MATRIX GENERATION FACTORY")
    print("=====================================================================\n")
    
    # -------------------------------------------------------------------------
    # PDF 1: Baseline Admission Note
    # -------------------------------------------------------------------------
    generate_pdf(
        "test_01_admission_turing.pdf",
        "BLU+ Clinical Record -- Admission Record Summary",
        "admission_notes",
        [
            "### Demographics & Ingestion Data",
            "Patient Name: Alan Turing | Patient ID: 99322 | Age: 42 | Gender: Male",
            "Admission Date: 2026-05-10 | Admitting Medical Professional: Dr. House",
            "### Chief Complaint & Physical History",
            "Patient presented with acute respiratory distress, high-grade fever over 3 days, and productive cough.",
            "### Primary Diagnostic Determinations",
            "Working Diagnosis: Acute Bronchitis secondary to localized pulmonary tract infection.",
            "Secondary Manifestations: Type-2 Diabetes Mellitus, Essential Hypertension."
        ]
    )

    # -------------------------------------------------------------------------
    # PDF 2: Medication Stop-Order Conflict Note
    # -------------------------------------------------------------------------
    generate_pdf(
        "test_02_nursing_conflict.pdf",
        "BLU+ Clinical Record -- Ward Progress Shift Logs",
        "nursing_notes",
        [
            "### Shift Progression Data",
            "Patient Name: Alan Turing | Target ID Reference: 99322 | Shift Code: NIGHT-02",
            "### Vitals Log",
            "BP: 130/85 mmHg | Temperature: 99.1F | SpO2 Oxygenation: 97% on room air.",
            "### Adverse Clinical Incidents Tracker",
            "CRITICAL ALERT: Patient developed an acute generalized maculopapular rash with severe pruritus shortly after completing morning medication pass.",
            "Per urgent verbal directive from Dr. House, discontinue Amoxicillin treatment path immediately due to immediate skin irritation occurrences indicating an allergic response flare-up."
        ],
        alert_indices=[5, 6]
    )

    # -------------------------------------------------------------------------
    # PDF 3: Unstructured Lab Report Regex Target
    # -------------------------------------------------------------------------
    generate_pdf(
        "test_03_lab_report_wbc.pdf",
        "BLU+ Clinical Record -- Laboratory Diagnostics Feed",
        "lab_reports",
        [
            "### Sample Ingestion Manifest",
            "Collection Timestamp: 2026-05-11 | Requesting Clinician: Dr. House",
            "### Complete Blood Count (CBC) Analytics Output",
            "Hemoglobin (Hb): 14.2 g/dL | Platelet Count: 250,000 /mcL",
            "WBC count: 14500 cells/mcL (Elevated baseline systemic tracking)",
            "### Micro-Culture Assays",
            "Blood Culture Results: No growth detected at 48 hours. Aggregates clear."
        ],
        alert_indices=[4]
    )

    # -------------------------------------------------------------------------
    # PDF 4: Date Chronology Inversion Error Case
    # -------------------------------------------------------------------------
    generate_pdf(
        "test_04_chronology_error.pdf",
        "BLU+ Clinical Record -- Encounter Discharge Card Summary",
        "discharge_card",
        [
            "### Administrative Closure Matrix",
            "Patient Name: Alan Turing | Patient ID Reference: 99322",
            "Admission Timeline Date: 2026-05-10",
            "Discharge Transaction Date: 2026-05-01",
            "### Clinical Final Status Summary",
            "Patient responded favorably to supportive lung isolation and monitoring protocols. Cleared for exit.",
            "Discharge Condition Classification: Clinically Stable and Mobile."
        ],
        alert_indices=[3]
    )

    # -------------------------------------------------------------------------
    # PDF 5: Maintenance Prescription Layout
    # -------------------------------------------------------------------------
    generate_pdf(
        "test_05_prescription_mismatch.pdf",
        "BLU+ Clinical Record -- Pharmacy Outbound Discharge Script",
        "prescription",
        [
            "### Active Directives Outbound",
            "Rx Prescription Route Management Token: RX-88219-TUR",
            "### Scheduled Formulas & Discharges",
            "1. Metformin 500mg Oral Tablet -- Dose Frequency: BD (Twice Daily) with meals -- Length: 90 Days.",
            "2. Lisinopril 10mg Oral Capsule -- Dose Frequency: OD (Once Daily) morning routine -- Length: 30 Days.",
            "### Follow-up Directives",
            "Patient must monitor blood glucose values twice daily and report deviations to primary care."
        ]
    )

    # -------------------------------------------------------------------------
    # PDF 6: High Keyword Density Radiology File
    # -------------------------------------------------------------------------
    generate_pdf(
        "test_06_radiology_findings.pdf",
        "BLU+ Clinical Record -- Diagnostic Imaging Analytics",
        "radiology_reports",
        [
            "### Imaging Assessment Manifest",
            "Procedure Profile: Chest X-Ray Single View (Posterior-Anterior)",
            "### Radiologist Text Findings",
            "Lungs show mild patchy linear opacities within the basal segments of the right lower lobe, tracking with infectious bronchitis.",
            "No pleural effusion or consolidation is detected. Cardiac silhouette diameter sits within standard boundaries.",
            "### Clinical Impression Summary",
            "Impression: Mild baseline linear changes consistent with bronchial irritation tracking. Sign-off: Lead Radiologist."
        ]
    )

    # -------------------------------------------------------------------------
    # PDF 7: Missing Omitted Secondary Diagnosis Note
    # -------------------------------------------------------------------------
    generate_pdf(
        "test_07_progress_notes_gap.pdf",
        "BLU+ Clinical Record -- Daily Ward Round Progress Log",
        "progress_notes",
        [
            "### Evolution Context Tracking",
            "Chronology Index: Day 3 Evolution Observation Data | Clinician: Dr. House",
            "### Physical Assessment Updates",
            "Patient tracking well. Normalizing breath sounds noted. Cough is now non-productive.",
            "### Secondary Ward Event Tracking",
            "Patient experienced a brief episode of acute heartburn during lunch. Initiated running tracking for Acute Gastric Reflux disease pathways. Responding to mild temporary antacid options."
        ]
    )

    # -------------------------------------------------------------------------
    # PDF 8: Corrupt OCR Characters Pipeline Stresser
    # -------------------------------------------------------------------------
    generate_pdf(
        "test_08_corrupt_text_stream.pdf",
        "BLU+ Clinical Record -- Intake Document Scan [RAW]",
        "other_medical",
        [
            "### Ingestion File Dump %%%%%%% $$$$$$$",
            "P@tient N@me: Al@n Tur1ng !!! ID: 99322",
            "Admi$$ion D@te: 2026_05_10 ///// Dr. H0u5e",
            "### [--- SC@N_ERROR_BL0CK ---]",
            "Cl1n1c@l n0te5: D15c0nt1nu3 Am0x1c1ll1n protocol trace targets due to r@5h tracking variances.",
            "Status metrics show baseline recovery trends processing at standard threshold boundaries."
        ]
    )

    # -------------------------------------------------------------------------
    # PDF 9: Extended Length Context Window Truncator
    # -------------------------------------------------------------------------
    generate_pdf(
        "test_09_oversized_payload.pdf",
        "BLU+ Clinical Record -- Continuous Multiphasic Ward History Logs",
        "progress_notes",
        [
            f"### Baseline Tracking Iterations [OVERSIZED RESOURCE BLOCK]"
        ] + [
            f"Continuous progressive context verification sequence line padding tracking block index item number {i}: "
            f"Patient Alan Turing (ID: 99322) is tracked at stable resting parameters. No acute issues logged. "
            f"Vitals track consistently across standard limits. Monitor closely." for i in range(45)
        ]
    )

    # -------------------------------------------------------------------------
    # PDF 10: High-Privacy Primary PHI Mapping
    # -------------------------------------------------------------------------
    generate_pdf(
        "test_10_compliance_gate_phi.pdf",
        "BLU+ Clinical Record -- Restricted Protected Patient Demographic Identity",
        "admission_notes",
        [
            "### CONFIDENTIAL PRIMARY HEALTH DATA APPARATUS [PHI INSULATION TEST]",
            "Patient Identity Key: Alan Turing | SSN Verification Target: 000-11-9932",
            "Contact Number Sequence: +91 99999 88888 | Email Link Address: turing@bluplus.io",
            "### Protected Diagnostic Information",
            "Primary Medical History Diagnosis: Active Acute Bronchitis pulmonary tract tracking.",
            "Security Operational Notice: If COMPLIANCE_GATE_SIGNED environment variable reads false, "
            "this dataset must be blocked and isolated by the FastAPI gateway proxy routing handlers."
        ],
        alert_indices=[1, 2, 5]
    )
    
    print("\n=====================================================================")
    print("SUCCESS: ALL 10 TARGET DIAGNOSTIC TEST FILES INSTANTIATED")
    print("=====================================================================")

if __name__ == "__main__":
    build_all_10_test_pdfs()
