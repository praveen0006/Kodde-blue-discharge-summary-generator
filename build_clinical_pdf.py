import os
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable
from reportlab.lib import colors

def build_clinical_test_pdf(output_path: str):
    # Establish document architecture geometry
    doc = SimpleDocTemplate(
        output_path,
        pagesize=letter,
        rightMargin=40, leftMargin=40,
        topMargin=40, bottomMargin=40
    )
    
    styles = getSampleStyleSheet()
    
    # Custom typographical hierarchy definitions
    title_style = ParagraphStyle(
        'DocTitle',
        parent=styles['Heading1'],
        fontSize=20, leading=24,
        textColor=colors.HexColor('#1A365D'),
        spaceAfter=6
    )
    
    section_style = ParagraphStyle(
        'SectionHeader',
        parent=styles['Heading2'],
        fontSize=14, leading=18,
        textColor=colors.HexColor('#2B6CB0'),
        spaceBefore=12, spaceAfter=6
    )
    
    body_style = ParagraphStyle(
        'ClinicalBody',
        parent=styles['BodyText'],
        fontSize=10, leading=14,
        textColor=colors.HexColor('#2D3748'),
        spaceAfter=4
    )
    
    alert_style = ParagraphStyle(
        'AlertBody',
        parent=body_style,
        textColor=colors.HexColor('#9B2C2C'),
        fontName='Helvetica-Bold'
    )

    story = []

    # =========================================================================
    # DOCUMENT 1: ADMISSION NOTES SEGMENT
    # =========================================================================
    story.append(Paragraph("BLU+ Healthcare Ingestion Test Dataset", title_style))
    story.append(Paragraph("Source Module ID: admission_notes_0029.pdf | Created: June 2026", body_style))
    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=2, color=colors.HexColor('#1A365D'), spaceAfter=15))
    
    story.append(Paragraph("1. Emergency Admission Record & Patient Context", section_style))
    
    demographics_text = (
        "<b>Patient Name:</b> Alan Turing &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; "
        "<b>Patient ID:</b> 99322 &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; "
        "<b>Age/Gender:</b> 42 / Male<br/>"
        "<b>Date of Admission:</b> 2026-05-10 &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; "
        "<b>Admitting Clinician:</b> Dr. House"
    )
    story.append(Paragraph(demographics_text, body_style))
    story.append(Spacer(1, 10))
    
    cc_text = (
        "<b>Chief Complaints & Presentation:</b> Patient presented with acute respiratory distress, "
        "characterized by a persistent productive cough, high-grade fever lasting 3 days, and worsening shortness of breath. "
        "Chest auscultation reveals crackles in the right lower lobe. Secondary evaluation tracks an established underlying medical "
        "history of Type-2 Diabetes Mellitus and Essential Hypertension."
    )
    story.append(Paragraph(cc_text, body_style))
    story.append(Spacer(1, 10))
    
    dx_text = (
        "<b>Primary Working Diagnosis:</b> Acute Bronchitis secondary to localized pulmonary tract infection.<br/>"
        "<b>Secondary Diagnosis Manifestations:</b> Type-2 Diabetes Mellitus, Essential Hypertension."
    )
    story.append(Paragraph(dx_text, body_style))
    story.append(Spacer(1, 10))
    
    tx_text = (
        "<b>Initial Treatment Protocol Strategy:</b><br/>"
        "• Establish continuous oxygen supplementation via nasal cannula profile.<br/>"
        "• Administer regular IV fluids for metabolic rehydration support.<br/>"
        "• Begin targeted oral antibiotic coverage: <b>Amoxicillin 500mg capsules</b>, twice daily (BD).<br/>"
        "• Establish baseline glycemic control tracking: Initiate Metformin 500mg tablets, twice daily (BD) with meals."
    )
    story.append(Paragraph(tx_text, body_style))
    story.append(Spacer(1, 20))

    # Page break simulation line separation separator
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor('#CBD5E0'), spaceAfter=15))

    # =========================================================================
    # DOCUMENT 2: NURSING PROGRESS NOTES SEGMENT
    # =========================================================================
    story.append(Paragraph("2. Nursing Progressive Shift Notes Log Feed", section_style))
    story.append(Paragraph("Source Module ID: nursing_progress_log.txt", body_style))
    story.append(Spacer(1, 10))
    
    nursing_vitals = (
        "<b>Encounter Timestamp:</b> 2026-05-12 | 14:20:00 IST<br/>"
        "<b>Recorded Shift Vitals:</b> Blood Pressure: 130/85 mmHg &nbsp;&nbsp;|&nbsp;&nbsp; "
        "Temperature: 99.1°F &nbsp;&nbsp;|&nbsp;&nbsp; SpO2 Oxygenation: 97% on room air."
    )
    story.append(Paragraph(nursing_vitals, body_style))
    story.append(Spacer(1, 10))
    
    status_text = (
        "<b>Clinical Status Updates:</b> Patient is currently resting comfortably; baseline acute respiratory distress "
        "has significantly resolved. Productive cough symptoms are decreasing in frequency. Fever tracking metrics have "
        "successfully trended downward over the previous 24-hour monitoring lifecycle."
    )
    story.append(Paragraph(status_text, body_style))
    story.append(Spacer(1, 10))
    
    alert_text = (
        "<b>CRITICAL ADVERSE EVENT ALERT:</b> At approximately 13:00, the patient developed an acute, generalized "
        "maculopapular rash accompanied by severe intense pruritus across the bilateral upper extremities. Symptoms manifested "
        "shortly after completing the morning therapeutic oral medication pass. Attending clinician Dr. House paged instantly to evaluate."
    )
    story.append(Paragraph(alert_text, alert_style))
    story.append(Spacer(1, 10))
    
    orders_text = (
        "<b>Clinical Directives Executed:</b> Per definitive emergency command from Dr. House, "
        "<b>DISCONTINUE AMOXICILLIN TREATMENT PATH IMMEDIATELY</b> due to acute skin irritation occurrences indicating an allergic response "
        "reaction flare-up. Monitor vitals closely. Switch patient profile to non-penicillin classification targets for future coverages."
    )
    story.append(Paragraph(orders_text, body_style))

    # Compiles and saves the PDF file
    doc.build(story)
    print(f"[SUCCESS] Clinical verification PDF compiled at: {output_path}")

if __name__ == "__main__":
    target_filename = "blu_patient_test_records.pdf"
    build_clinical_test_pdf(target_filename)
