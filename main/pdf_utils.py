"""Generate official PDF complaint receipts using ReportLab."""
from io import BytesIO
import os

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image as RLImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _embed_image(image_field, max_w=75 * mm, max_h=55 * mm):
    """Return a ReportLab Image scaled proportionally if the file exists."""
    if not image_field:
        return None
    try:
        path = image_field.path
    except Exception:
        return None
    if not path or not os.path.exists(path):
        return None
    try:
        img = RLImage(path)
        iw, ih = img.imageWidth, img.imageHeight
        if iw and ih:
            scale = min(max_w / iw, max_h / ih, 1.0)
            img.drawWidth = iw * scale
            img.drawHeight = ih * scale
        return img
    except Exception:
        return None


def build_complaint_pdf(complaint):
    """Build a formatted PDF receipt for a Complaint instance."""
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"Complaint {complaint.ticket_id}",
    )

    styles = getSampleStyleSheet()
    navy = colors.HexColor("#0f2942")
    slate = colors.HexColor("#475569")
    light_bg = colors.HexColor("#f8fafc")
    border_col = colors.HexColor("#cbd5e1")

    title_style = ParagraphStyle(
        "PortalTitle", parent=styles["Heading1"], fontSize=15, textColor=colors.white, spaceAfter=2
    )
    sub_style = ParagraphStyle(
        "PortalSub", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#e2e8f0")
    )
    section_style = ParagraphStyle(
        "SectionHead", parent=styles["Heading2"], fontSize=11, textColor=navy, spaceBefore=10, spaceAfter=4
    )
    body_style = ParagraphStyle("Body", parent=styles["Normal"], fontSize=9.5, leading=13, textColor=colors.black)
    small_style = ParagraphStyle("Small", parent=styles["Normal"], fontSize=8.5, textColor=slate)

    elements = []

    # Header Banner
    banner = Table(
        [[
            Paragraph("ROAD DAMAGE COMPLAINT &amp; ANALYTICS PORTAL", title_style),
        ], [
            Paragraph(f"Official Complaint Registration Receipt &middot; Ticket ID: <b>{complaint.ticket_id}</b>", sub_style),
        ]],
        colWidths=[178 * mm],
    )
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), navy),
        ("TOPPADDING", (0, 0), (-1, 0), 10),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 10),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
    ]))
    elements.append(banner)
    elements.append(Spacer(1, 8))

    # Key Details Table
    reporter = complaint.reporter_name or complaint.citizen.first_name or complaint.citizen.username
    phone = complaint.reporter_phone or getattr(getattr(complaint.citizen, "profile", None), "phone", "") or "N/A"
    assigned = (
        f"{complaint.assigned_authority.code} - {complaint.assigned_authority.name}"
        if complaint.assigned_authority else "Pending Control Room Assignment"
    )
    suggested = complaint.suggested_authority.code if complaint.suggested_authority else "Manual"
    due_str = complaint.due_at.strftime("%d %b %Y, %H:%M") if complaint.due_at else "N/A"

    rows = [
        ["Ticket ID", complaint.ticket_id, "Current Status", complaint.status],
        ["Citizen Name", reporter, "Phone Number", phone],
        ["Damage Type", complaint.category.name, "Severity", complaint.severity],
        ["Road Name", complaint.road_name, "Road Type", complaint.road_type],
        ["Ward / Zone", f"{complaint.ward.name} ({complaint.ward.zone})", "Landmark", complaint.landmark or "N/A"],
        ["Live GPS", f"{complaint.latitude}, {complaint.longitude}", "Reported On", complaint.created_at.strftime("%d %b %Y, %H:%M")],
        ["Assigned Authority", assigned, "SLA Due Date", due_str],
        ["Suggested Authority", suggested, "Account Username", complaint.citizen.username],
    ]
    styled_rows = [
        [Paragraph(f"<b>{r[0]}</b>", small_style), Paragraph(str(r[1]), body_style),
         Paragraph(f"<b>{r[2]}</b>", small_style), Paragraph(str(r[3]), body_style)]
        for r in rows
    ]
    details_table = Table(styled_rows, colWidths=[34 * mm, 55 * mm, 34 * mm, 55 * mm])
    details_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, border_col),
        ("BACKGROUND", (0, 0), (0, -1), light_bg),
        ("BACKGROUND", (2, 0), (2, -1), light_bg),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(details_table)

    # Description
    elements.append(Paragraph("Complaint Description", section_style))
    elements.append(Paragraph(complaint.description.replace("\n", "<br/>"), body_style))

    # AI Road Inspection Summary
    if getattr(complaint, "is_analyzed", False):
        elements.append(Paragraph("AI Road Inspection Summary", section_style))
        conf_pct = f"{int(round((complaint.ai_confidence or 0) * 100))}%"
        sev_score_str = (
            f"{complaint.severity_score:.1f}/100 ({complaint.severity_label or complaint.severity})"
            if complaint.severity_score is not None else complaint.severity
        )
        ai_rows = [
            ["AI Detected Type", complaint.detected_damage_type or complaint.category.name,
             "AI Severity Score", sev_score_str],
            ["Model Confidence", conf_pct,
             "Detected Regions", f"{len(complaint.detections_json or [])} anomaly region(s)"],
            ["Likely Cause", complaint.detected_cause or "N/A",
             "Model Version", complaint.model_version or "opencv-precision-v3.0"],
        ]
        styled_ai_rows = [
            [Paragraph(f"<b>{r[0]}</b>", small_style), Paragraph(str(r[1]), body_style),
             Paragraph(f"<b>{r[2]}</b>", small_style), Paragraph(str(r[3]), body_style)]
            for r in ai_rows
        ]
        ai_table = Table(styled_ai_rows, colWidths=[34 * mm, 55 * mm, 34 * mm, 55 * mm])
        ai_table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.5, border_col),
            ("BACKGROUND", (0, 0), (0, -1), light_bg),
            ("BACKGROUND", (2, 0), (2, -1), light_bg),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]))
        elements.append(ai_table)

    # Evidence Photos (including AI Detection Overlay)
    ai_img = _embed_image(getattr(complaint, "ai_annotated_photo", None), max_w=55 * mm, max_h=48 * mm)
    before_img = _embed_image(complaint.photo, max_w=55 * mm, max_h=48 * mm)
    after_img = _embed_image(complaint.resolution_photo, max_w=55 * mm, max_h=48 * mm)
    if ai_img or before_img or after_img:
        elements.append(Paragraph("Photographic Evidence", section_style))
        photo_cells = []
        photo_labels = []
        if before_img:
            photo_labels.append(Paragraph("<b>Before (Citizen Upload)</b>", small_style))
            photo_cells.append(before_img)
        if ai_img:
            photo_labels.append(Paragraph("<b>AI Detection Proof</b>", small_style))
            photo_cells.append(ai_img)
        if after_img:
            photo_labels.append(Paragraph("<b>After (Authority Repair)</b>", small_style))
            photo_cells.append(after_img)
        col_w = (176 * mm) / len(photo_cells)
        photo_table = Table([photo_labels, photo_cells], colWidths=[col_w] * len(photo_cells))
        photo_table.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.5, border_col),
            ("INNERGRID", (0, 0), (-1, -1), 0.5, border_col),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        elements.append(photo_table)

    # Timeline
    updates = complaint.updates.filter(is_public=True).order_by("created_at")
    if updates.exists():
        elements.append(Paragraph("Status Timeline", section_style))
        t_rows = [[
            Paragraph("<b>Date &amp; Time</b>", small_style),
            Paragraph("<b>Transition</b>", small_style),
            Paragraph("<b>Remark</b>", small_style),
        ]]
        for u in updates:
            trans = f"{u.from_status} -> {u.to_status}" if u.from_status else u.to_status
            t_rows.append([
                Paragraph(u.created_at.strftime("%d %b %Y, %H:%M"), small_style),
                Paragraph(trans, body_style),
                Paragraph(u.remark or "-", body_style),
            ])
        t_table = Table(t_rows, colWidths=[36 * mm, 44 * mm, 98 * mm])
        t_table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.5, border_col),
            ("BACKGROUND", (0, 0), (-1, 0), light_bg),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ]))
        elements.append(t_table)

    elements.append(Spacer(1, 10))
    elements.append(Paragraph(
        "Generated electronically by the Civic Road Damage Complaint &amp; Analytics Portal.",
        small_style,
    ))

    doc.build(elements)
    buf.seek(0)
    return buf

