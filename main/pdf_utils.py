"""Generate single-page official PDF complaint receipts using ReportLab."""
from io import BytesIO
import os
from urllib.request import urlopen

from PIL import Image, ImageOps
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image as RLImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _read_image_bytes(image_field):
    """Read raw image bytes from local disk, Django storage (Cloudinary), or URL."""
    if not image_field:
        return None

    # 1. Local filesystem (when using FileSystemStorage)
    try:
        path = image_field.path
        if path and os.path.exists(path):
            with open(path, "rb") as fh:
                return fh.read()
    except Exception:
        pass

    # 2. Django storage backend stream (works with Cloudinary storage)
    try:
        with image_field.open("rb") as fh:
            data = fh.read()
            if data:
                return data
    except Exception:
        pass

    # 3. Direct HTTP(S) URL fallback (e.g., Cloudinary public URL)
    try:
        url = image_field.url
        if url and url.startswith(("http://", "https://")):
            with urlopen(url, timeout=10) as resp:
                data = resp.read()
                if data:
                    return data
    except Exception:
        pass

    return None


def _embed_image(image_field, max_w=54 * mm, max_h=40 * mm):
    """Return a ReportLab Image scaled proportionally from any storage backend."""
    raw = _read_image_bytes(image_field)
    if not raw:
        return None
    try:
        with Image.open(BytesIO(raw)) as pil_img:
            pil_img = ImageOps.exif_transpose(pil_img)
            if pil_img.mode not in ("RGB", "L"):
                pil_img = pil_img.convert("RGB")
            elif pil_img.mode == "L":
                pil_img = pil_img.convert("RGB")
            pil_img.thumbnail((900, 900), Image.Resampling.LANCZOS)
            img_buf = BytesIO()
            pil_img.save(img_buf, format="JPEG", quality=85, optimize=True)
            img_buf.seek(0)
            iw, ih = pil_img.size

        img = RLImage(img_buf)
        if iw and ih:
            scale = min(max_w / iw, max_h / ih)
            img.drawWidth = iw * scale
            img.drawHeight = ih * scale
        return img
    except Exception:
        return None


def build_complaint_pdf(complaint):
    """Build a compact single-page A4 PDF receipt with all evidence images."""
    buf = BytesIO()
    content_width = 186 * mm  # A4 (210mm) - 12mm left - 12mm right
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
        title=f"Complaint {complaint.ticket_id}",
    )

    styles = getSampleStyleSheet()
    navy = colors.HexColor("#0f2942")
    slate = colors.HexColor("#475569")
    muted = colors.HexColor("#64748b")
    light_bg = colors.HexColor("#f8fafc")
    border_col = colors.HexColor("#cbd5e1")

    updates_qs = complaint.updates.filter(is_public=True).order_by("created_at")
    updates = list(updates_qs)
    compact = len(updates) >= 5 or getattr(complaint, "is_analyzed", False)

    title_style = ParagraphStyle(
        "PortalTitle", parent=styles["Heading1"], fontSize=13.5, leading=16, textColor=colors.white, spaceAfter=1
    )
    sub_style = ParagraphStyle(
        "PortalSub", parent=styles["Normal"], fontSize=8.2, leading=10.5, textColor=colors.HexColor("#e2e8f0")
    )
    section_style = ParagraphStyle(
        "SectionHead",
        parent=styles["Heading2"],
        fontSize=9.5,
        leading=11.5,
        textColor=navy,
        spaceBefore=6 if compact else 8,
        spaceAfter=2.5,
    )
    body_style = ParagraphStyle(
        "Body", parent=styles["Normal"], fontSize=8 if compact else 8.6, leading=10 if compact else 11, textColor=colors.black
    )
    small_style = ParagraphStyle(
        "Small", parent=styles["Normal"], fontSize=7.4 if compact else 7.8, leading=9.2, textColor=slate
    )
    label_style = ParagraphStyle(
        "PhotoLabel", parent=styles["Normal"], fontSize=7.8, leading=9.5, textColor=navy, alignment=1
    )
    placeholder_style = ParagraphStyle(
        "Placeholder", parent=styles["Normal"], fontSize=7.5, leading=9.5, textColor=muted, alignment=1
    )

    pad_v = 2.8 if compact else 4
    elements = []

    # Header Banner
    banner = Table(
        [[
            Paragraph("ROAD DAMAGE COMPLAINT &amp; ANALYTICS PORTAL", title_style),
        ], [
            Paragraph(f"Official Complaint Registration Receipt &middot; Ticket ID: <b>{complaint.ticket_id}</b>", sub_style),
        ]],
        colWidths=[content_width],
    )
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), navy),
        ("TOPPADDING", (0, 0), (-1, 0), 7),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    elements.append(banner)
    elements.append(Spacer(1, 5))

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
    details_table = Table(styled_rows, colWidths=[33 * mm, 60 * mm, 33 * mm, 60 * mm])
    details_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, border_col),
        ("BACKGROUND", (0, 0), (0, -1), light_bg),
        ("BACKGROUND", (2, 0), (2, -1), light_bg),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), pad_v),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad_v),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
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
             "Model Version", complaint.model_version or "RoadVision AI"],
        ]
        styled_ai_rows = [
            [Paragraph(f"<b>{r[0]}</b>", small_style), Paragraph(str(r[1]), body_style),
             Paragraph(f"<b>{r[2]}</b>", small_style), Paragraph(str(r[3]), body_style)]
            for r in ai_rows
        ]
        ai_table = Table(styled_ai_rows, colWidths=[33 * mm, 60 * mm, 33 * mm, 60 * mm])
        ai_table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, border_col),
            ("BACKGROUND", (0, 0), (0, -1), light_bg),
            ("BACKGROUND", (2, 0), (2, -1), light_bg),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), pad_v),
            ("BOTTOMPADDING", (0, 0), (-1, -1), pad_v),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]))
        elements.append(ai_table)

    # Photographic Evidence (all 3 proof images side-by-side on the single page)
    max_img_h = 34 * mm if len(updates) >= 7 else (40 * mm if compact else 48 * mm)
    max_img_w = 57 * mm
    before_img = _embed_image(complaint.photo, max_w=max_img_w, max_h=max_img_h)
    ai_img = _embed_image(getattr(complaint, "ai_annotated_photo", None), max_w=max_img_w, max_h=max_img_h)
    after_img = _embed_image(complaint.resolution_photo, max_w=max_img_w, max_h=max_img_h)

    if before_img or ai_img or after_img:
        elements.append(Paragraph("Photographic Evidence", section_style))
        col_w = content_width / 3.0
        photo_labels = [
            Paragraph("<b>1. Citizen Upload (Before)</b>", label_style),
            Paragraph("<b>2. AI Detection Proof</b>", label_style),
            Paragraph("<b>3. Resolved Road (After)</b>", label_style),
        ]
        photo_cells = [
            before_img if before_img else Paragraph("No photo uploaded", placeholder_style),
            ai_img if ai_img else Paragraph("Not analyzed yet", placeholder_style),
            after_img if after_img else Paragraph("Pending repair proof", placeholder_style),
        ]
        photo_table = Table([photo_labels, photo_cells], colWidths=[col_w, col_w, col_w])
        photo_table.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.5, border_col),
            ("INNERGRID", (0, 0), (-1, -1), 0.4, border_col),
            ("BACKGROUND", (0, 0), (-1, 0), light_bg),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, 0), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 3.5),
            ("TOPPADDING", (0, 1), (-1, 1), 4),
            ("BOTTOMPADDING", (0, 1), (-1, 1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]))
        elements.append(photo_table)

    # Timeline (keep compact so everything fits on 1 page)
    if updates:
        elements.append(Paragraph("Status Timeline", section_style))
        max_rows = 8
        shown_updates = updates if len(updates) <= max_rows else [updates[0], *updates[-(max_rows - 1):]]
        t_rows = [[
            Paragraph("<b>Date &amp; Time</b>", small_style),
            Paragraph("<b>Transition</b>", small_style),
            Paragraph("<b>Remark</b>", small_style),
        ]]
        for u in shown_updates:
            trans = f"{u.from_status} &rarr; {u.to_status}" if u.from_status else u.to_status
            remark_txt = (u.remark or "-").strip()
            if len(remark_txt) > 130:
                remark_txt = remark_txt[:127].rstrip() + "..."
            t_rows.append([
                Paragraph(u.created_at.strftime("%d %b %Y, %H:%M"), small_style),
                Paragraph(trans, body_style),
                Paragraph(remark_txt, body_style),
            ])
        t_table = Table(t_rows, colWidths=[32 * mm, 42 * mm, 112 * mm])
        t_table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, border_col),
            ("BACKGROUND", (0, 0), (-1, 0), light_bg),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5 if compact else 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5 if compact else 3.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]))
        elements.append(t_table)

    elements.append(Spacer(1, 5))
    elements.append(Paragraph(
        "Generated electronically by the Civic Road Damage Complaint &amp; Analytics Portal.",
        small_style,
    ))

    doc.build(elements)
    buf.seek(0)
    return buf

