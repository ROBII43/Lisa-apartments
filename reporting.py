from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from xml.sax.saxutils import escape


REPORT_TIMEZONE = ZoneInfo("Africa/Nairobi")
BOOKING_STATUSES = (
    "Pending",
    "Approved",
    "Rejected",
    "Cancelled",
    "Completed",
)


def report_period(period, start_text="", end_text="", today=None):
    today = today or datetime.now(REPORT_TIMEZONE).date()
    if period == "today":
        return today, today
    if period == "this_week":
        return today - timedelta(days=today.weekday()), today
    if period == "this_month":
        return today.replace(day=1), today
    if period == "last_month":
        last_day = today.replace(day=1) - timedelta(days=1)
        return last_day.replace(day=1), last_day
    if period == "custom":
        try:
            start = date.fromisoformat(start_text)
            end = date.fromisoformat(end_text)
        except (TypeError, ValueError) as exc:
            raise ValueError("Choose valid start and end dates.") from exc
        if end < start:
            raise ValueError("The end date must not be before the start date.")
        if (end - start).days > 366:
            raise ValueError("Choose a date range of 367 days or less.")
        return start, end
    raise ValueError("Choose a valid report period.")


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _month_label(value):
    return _as_date(value).strftime("%Y-%m")


def _decimal(value):
    return Decimal(str(value)) if value is not None else Decimal("0")


def build_report(bookings, enquiries, start, end, stay_bookings=None):
    stay_bookings = bookings if stay_bookings is None else stay_bookings
    status_counts = Counter()
    booking_value = Decimal("0")
    approved_value = Decimal("0")
    unknown_value_count = 0
    apartments = defaultdict(lambda: {"count": 0, "value": Decimal("0")})
    trends = defaultdict(lambda: {"bookings": 0, "value": Decimal("0")})
    repeat_customers = Counter()
    check_ins = 0
    check_outs = 0
    occupied_nights = 0

    for booking in bookings:
        status = booking["status"]
        normalized_status = (
            "Approved" if status == "Confirmed" else status
        )
        status_counts[normalized_status] += 1
        amount = booking.get("booking_value")
        if amount is None:
            unknown_value_count += 1
            amount_value = Decimal("0")
        else:
            amount_value = _decimal(amount)
            booking_value += amount_value
            if normalized_status in ("Approved", "Completed"):
                approved_value += amount_value

        apartment_name = booking.get("apartment_name") or "Any available"
        apartments[apartment_name]["count"] += 1
        apartments[apartment_name]["value"] += amount_value

        created_at = booking["created_at"]
        month = _month_label(created_at)
        trends[month]["bookings"] += 1
        trends[month]["value"] += amount_value

        customer_key = (
            (booking.get("guest_email") or "").strip().lower()
            or (booking.get("guest_phone") or "").strip()
        )
        if customer_key:
            repeat_customers[customer_key] += 1

    for booking in stay_bookings:
        normalized_status = (
            "Approved" if booking["status"] == "Confirmed" else booking["status"]
        )
        if normalized_status not in ("Approved", "Completed"):
            continue
        check_in = _as_date(booking["check_in"])
        check_out = _as_date(booking["check_out"])
        if start <= check_in <= end:
            check_ins += 1
        if start <= check_out <= end:
            check_outs += 1
        overlap_start = max(start, check_in)
        overlap_end = min(end + timedelta(days=1), check_out)
        occupied_nights += (
            max(0, (overlap_end - overlap_start).days)
            * int(booking.get("rooms_booked") or 1)
        )

    total_bookings = len(bookings)
    successful = sum(
        status_counts[status] for status in ("Approved", "Completed")
    )
    inquiry_status_counts = Counter(item["status"] for item in enquiries)
    apartment_rows = [
        {
            "name": name,
            "count": values["count"],
            "booking_value": values["value"],
        }
        for name, values in apartments.items()
    ]
    apartment_rows.sort(key=lambda item: (-item["count"], item["name"].lower()))
    trend_rows = [
        {
            "month": month,
            "bookings": values["bookings"],
            "booking_value": values["value"],
        }
        for month, values in sorted(trends.items())
    ]

    return {
        "period_start": start,
        "period_end": end,
        "total_bookings": total_bookings,
        "status_counts": {
            status: status_counts[status] for status in BOOKING_STATUSES
        },
        "conversion_rate": (
            round(successful * 100 / total_bookings, 1)
            if total_bookings
            else 0
        ),
        "booking_value": booking_value,
        "approved_booking_value": approved_value,
        "unknown_value_count": unknown_value_count,
        "payment_tracking_available": False,
        "actual_payments_received": None,
        "apartment_rows": apartment_rows,
        "trend_rows": trend_rows,
        "inquiry_total": len(enquiries),
        "inquiry_new": inquiry_status_counts["New"],
        "inquiry_responded": inquiry_status_counts["Responded"],
        "repeat_customers": sum(
            1 for count in repeat_customers.values() if count > 1
        ),
        "check_ins": check_ins,
        "check_outs": check_outs,
        "occupied_room_nights": occupied_nights,
        "occupancy_rate": None,
        "bookings": bookings,
        "enquiries": enquiries,
    }


def _safe_spreadsheet_value(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def create_xlsx(report):
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    summary.append(["Lisa Apartments Monthly Report"])
    summary.append(["Period", report["period_start"], report["period_end"]])
    summary.append(["Total bookings", report["total_bookings"]])
    for status, count in report["status_counts"].items():
        summary.append([f"{status} bookings", count])
    summary.append(["Booking value (not payments received)", float(report["booking_value"])])
    summary.append(["Approved/completed booking value", float(report["approved_booking_value"])])
    summary.append(["Actual payments received", "Not tracked"])
    summary.append(["Inquiries", report["inquiry_total"]])
    summary.append(["New inquiries", report["inquiry_new"]])
    summary.append(["Responded inquiries", report["inquiry_responded"]])
    summary.append(["Repeat customers", report["repeat_customers"]])
    summary.append(["Booked check-in dates", report["check_ins"]])
    summary.append(["Booked check-out dates", report["check_outs"]])
    summary.append(["Booked room nights (not verified occupancy)", report["occupied_room_nights"]])
    summary.append(["Occupancy rate", "Unavailable: inventory capacity is not recorded"])

    booking_sheet = workbook.create_sheet("Bookings")
    booking_headers = (
        "Reference",
        "Guest",
        "Email",
        "Phone",
        "Apartment",
        "Check-in",
        "Check-out",
        "Rooms",
        "Nights",
        "Guests",
        "Status",
        "Booking value",
        "Created",
    )
    booking_sheet.append(booking_headers)
    for booking in report["bookings"]:
        booking_sheet.append(
            [
                _safe_spreadsheet_value(booking.get("booking_reference")),
                _safe_spreadsheet_value(booking.get("guest_name")),
                _safe_spreadsheet_value(booking.get("guest_email")),
                _safe_spreadsheet_value(booking.get("guest_phone")),
                _safe_spreadsheet_value(booking.get("apartment_name")),
                str(booking.get("check_in")),
                str(booking.get("check_out")),
                booking.get("rooms_booked") or 1,
                booking.get("nights"),
                booking.get("guests"),
                booking.get("status"),
                (
                    float(booking["booking_value"])
                    if booking.get("booking_value") is not None
                    else None
                ),
                str(booking.get("created_at")),
            ]
        )

    apartment_sheet = workbook.create_sheet("Apartments")
    apartment_sheet.append(["Apartment", "Requests", "Booking value"])
    for item in report["apartment_rows"]:
        apartment_sheet.append(
            [
                _safe_spreadsheet_value(item["name"]),
                item["count"],
                float(item["booking_value"]),
            ]
        )

    inquiry_sheet = workbook.create_sheet("Inquiries")
    inquiry_sheet.append(["Name", "Email", "Phone", "Subject", "Status", "Created"])
    for enquiry in report["enquiries"]:
        inquiry_sheet.append(
            [
                _safe_spreadsheet_value(enquiry.get("name")),
                _safe_spreadsheet_value(enquiry.get("email")),
                _safe_spreadsheet_value(enquiry.get("phone")),
                _safe_spreadsheet_value(enquiry.get("subject")),
                enquiry.get("status"),
                str(enquiry.get("created_at")),
            ]
        )

    trend_sheet = workbook.create_sheet("Trends")
    trend_sheet.append(["Month", "Bookings", "Booking value"])
    for item in report["trend_rows"]:
        trend_sheet.append(
            [item["month"], item["bookings"], float(item["booking_value"])]
        )

    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="382416")
        for column_cells in sheet.columns:
            width = min(
                max(len(str(cell.value or "")) for cell in column_cells) + 2,
                40,
            )
            sheet.column_dimensions[column_cells[0].column_letter].width = width

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def create_pdf(report):
    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        rightMargin=14 * mm,
        leftMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title="Lisa Apartments Report",
        author="Lisa Apartments",
    )
    styles = getSampleStyleSheet()
    story = [
        Paragraph("Lisa Apartments — Performance Report", styles["Title"]),
        Paragraph(
            f"Period: {report['period_start']} to {report['period_end']}",
            styles["Normal"],
        ),
        Spacer(1, 8 * mm),
    ]
    summary_rows = [
        ["Measure", "Result"],
        ["Total bookings", str(report["total_bookings"])],
    ]
    summary_rows.extend(
        [f"{status} bookings", str(count)]
        for status, count in report["status_counts"].items()
    )
    summary_rows.extend(
        [
            ["Booking value (not payments received)", f"KSh {report['booking_value']:,.2f}"],
            ["Approved/completed booking value", f"KSh {report['approved_booking_value']:,.2f}"],
            ["Actual payments received", "Not tracked"],
            ["Inquiries", str(report["inquiry_total"])],
            ["New inquiries", str(report["inquiry_new"])],
            ["Responded inquiries", str(report["inquiry_responded"])],
            ["Repeat customers", str(report["repeat_customers"])],
            ["Booked check-ins / check-outs", f"{report['check_ins']} / {report['check_outs']}"],
            ["Booked room nights (not verified occupancy)", str(report["occupied_room_nights"])],
            ["Occupancy rate", "Unavailable: inventory capacity is not recorded"],
        ]
    )
    story.append(_styled_table(summary_rows, [100 * mm, 150 * mm]))
    story.extend([Spacer(1, 7 * mm), Paragraph("Apartment popularity", styles["Heading2"])])
    apartment_rows = [["Apartment", "Requests", "Booking value"]]
    apartment_rows.extend(
        [
            item["name"],
            str(item["count"]),
            f"KSh {item['booking_value']:,.2f}",
        ]
        for item in report["apartment_rows"]
    )
    story.append(_styled_table(apartment_rows, [150 * mm, 35 * mm, 65 * mm]))
    story.extend([Spacer(1, 7 * mm), Paragraph("Booking trends", styles["Heading2"])])
    trend_rows = [["Month", "Bookings", "Booking value"]]
    trend_rows.extend(
        [
            item["month"],
            str(item["bookings"]),
            f"KSh {item['booking_value']:,.2f}",
        ]
        for item in report["trend_rows"]
    )
    story.append(_styled_table(trend_rows, [100 * mm, 50 * mm, 100 * mm]))
    story.extend(
        [Spacer(1, 7 * mm), Paragraph("Booking details", styles["Heading2"])]
    )
    booking_rows = [[
        "Reference",
        "Guest",
        "Apartment",
        "Check-in",
        "Check-out",
        "Status",
        "Guests",
        "Booking value",
    ]]
    booking_rows.extend(
        [
            booking.get("booking_reference") or "",
            booking.get("guest_name") or "",
            booking.get("apartment_name") or "Any available",
            str(booking.get("check_in") or ""),
            str(booking.get("check_out") or ""),
            booking.get("status") or "",
            str(booking.get("guests") or ""),
            (
                f"KSh {booking['booking_value']:,.2f}"
                if booking.get("booking_value") is not None
                else "Not available"
            ),
        ]
        for booking in report["bookings"]
    )
    story.append(
        _styled_table(
            booking_rows,
            [32 * mm, 40 * mm, 43 * mm, 27 * mm, 27 * mm, 25 * mm, 17 * mm, 42 * mm],
        )
    )
    story.extend(
        [Spacer(1, 7 * mm), Paragraph("Inquiry details", styles["Heading2"])]
    )
    inquiry_rows = [["Name", "Email", "Phone", "Subject", "Status", "Received"]]
    inquiry_rows.extend(
        [
            enquiry.get("name") or "",
            enquiry.get("email") or "",
            enquiry.get("phone") or "",
            enquiry.get("subject") or "",
            enquiry.get("status") or "",
            str(enquiry.get("created_at") or ""),
        ]
        for enquiry in report["enquiries"]
    )
    story.append(
        _styled_table(
            inquiry_rows,
            [36 * mm, 45 * mm, 30 * mm, 65 * mm, 27 * mm, 42 * mm],
        )
    )
    document.build(story)
    return output.getvalue()


def _styled_table(rows, widths):
    styles = getSampleStyleSheet()
    cell_style = ParagraphStyle(
        "ReportCell",
        parent=styles["BodyText"],
        fontSize=8,
        leading=9,
    )
    header_style = ParagraphStyle(
        "ReportHeader",
        parent=cell_style,
        fontName="Helvetica-Bold",
        textColor=colors.white,
    )
    safe_rows = [
        [
            Paragraph(
                escape(str(value)),
                header_style if row_index == 0 else cell_style,
            )
            for value in row
        ]
        for row_index, row in enumerate(rows)
    ]
    table = Table(safe_rows, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#382416")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#EBD9B8")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8F0DF")]),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    return table
