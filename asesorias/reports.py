"""Local report exports and WhatsApp copy in Spanish."""

from __future__ import annotations

import csv
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import cache
import os
from pathlib import Path
from tempfile import mkstemp
from typing import Iterable
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from .operations import ATTENDANCE_STATES, SESSION_STATES


@dataclass(frozen=True)
class Report:
    title: str
    columns: tuple[str, ...]
    rows: Iterable[tuple]
    subtitle: str = ""


def pesos(cents: int) -> Decimal:
    return Decimal(cents) / 100


def money(cents: int) -> str:
    return f"${pesos(cents):,.2f} MXN"


def display(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%d/%m/%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    if isinstance(value, Decimal):
        return f"${value:,.2f} MXN"
    return str(value)


def _clean_text(value: str) -> str:
    return "".join(character for character in value if character in "\t\n\r" or ord(character) >= 32)


def _spreadsheet_text(value: str) -> str:
    # External data may begin with a spreadsheet formula.
    value = _clean_text(value)
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r")):
        return "'" + value
    return value


def _filename_sheet(title: str) -> str:
    return "".join("_" if character in '[]:*?/\\' else character for character in title)[:31].strip("'") or "Reporte"


def _fill_sheet(sheet, report: Report, system: str, generated: datetime) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    sheet.append([_spreadsheet_text(report.title)])
    sheet.append([_spreadsheet_text(f"{system} · Generado el {display(generated)}")])
    sheet.append([_spreadsheet_text(report.subtitle)] if report.subtitle else [""])
    sheet.append([_spreadsheet_text(label) for label in report.columns])
    for title_row, size, color in ((1, 19, "17343B"), (2, 10, "52646B"), (3, 10, "52646B")):
        sheet.cell(title_row, 1).font = Font(name="Calibri", size=size, color=color, bold=title_row == 1)
        if len(report.columns) > 1:
            sheet.merge_cells(start_row=title_row, start_column=1, end_row=title_row, end_column=len(report.columns))
    sheet.row_dimensions[1].height = 27
    for cell in sheet[4]:
        cell.font = Font(name="Calibri", color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="24474F")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    sheet.row_dimensions[4].height = 28
    widths = [len(label) + 2 for label in report.columns]
    for row_number, row in enumerate(report.rows, 5):
        for index, value in enumerate(row):
            cell = sheet.cell(row_number, index + 1)
            cell.value = _spreadsheet_text(value) if isinstance(value, str) else value
            if isinstance(value, datetime):
                cell.number_format = "DD/MM/YYYY HH:MM"
            elif isinstance(value, date):
                cell.number_format = "DD/MM/YYYY"
            elif isinstance(value, Decimal):
                cell.number_format = '"$"#,##0.00" MXN"'
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if row_number % 2 == 1:
                cell.fill = PatternFill("solid", fgColor="F0F6F5")
            widths[index] = max(widths[index], *(len(line) + 2 for line in display(value).split("\n")))
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(index)].width = min(max(width, 13), 48)
    sheet.freeze_panes = "A5"
    sheet.auto_filter.ref = f"A4:{get_column_letter(len(report.columns))}{sheet.max_row}"
    sheet.print_title_rows = "1:4"
    sheet.sheet_view.showGridLines = False


@cache
def _pdf_fonts() -> tuple[str, str]:
    from reportlab import __file__ as reportlab_file
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    windows_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    candidates = (
        (windows_fonts / "arial.ttf", windows_fonts / "arialbd.ttf"),
        (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")),
        (Path(reportlab_file).parent / "fonts/Vera.ttf", Path(reportlab_file).parent / "fonts/VeraBd.ttf"),
    )
    for regular, bold in candidates:
        if regular.is_file() and bold.is_file():
            pdfmetrics.registerFont(TTFont("Asesorias", str(regular)))
            pdfmetrics.registerFont(TTFont("AsesoriasBold", str(bold)))
            return "Asesorias", "AsesoriasBold"
    return "Helvetica", "Helvetica-Bold"


def _export_pdf(report: Report, path: Path, system: str, generated: datetime) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    regular, bold = _pdf_fonts()
    body_style = ParagraphStyle("Cuerpo", fontName=regular, fontSize=8, leading=11, splitLongWords=True)
    header_style = ParagraphStyle("Columnas", parent=body_style, fontName=bold, textColor=colors.white)
    title_style = ParagraphStyle("Título", fontName=bold, fontSize=20, leading=24, textColor=colors.HexColor("#17343B"))
    subtitle_style = ParagraphStyle("Detalle", parent=body_style, fontSize=9, leading=13, textColor=colors.HexColor("#52646B"))
    paper = landscape(A4) if len(report.columns) > 5 else A4
    doc = SimpleDocTemplate(str(path), pagesize=paper, title=report.title, author=system,
                            leftMargin=36, rightMargin=36, topMargin=42, bottomMargin=45)

    def paragraph(value, style):
        value = _clean_text(display(value))
        return Paragraph(escape(value).replace("\n", "<br/>"), style)

    story = [paragraph(report.title, title_style),
             paragraph(f"{system} · Generado el {display(generated)}", subtitle_style)]
    if report.subtitle:
        story.append(paragraph(report.subtitle, subtitle_style))
    story.append(Spacer(1, 14))
    rows = list(report.rows)
    if rows:
        weights = [min(42, max(12, len(label) + 4, *(min(42, len(display(row[index]))) for row in rows)))
                   for index, label in enumerate(report.columns)]
        width = doc.width - 12
        col_widths = [width * weight / sum(weights) for weight in weights]
        table = LongTable(
            [[paragraph(label, header_style) for label in report.columns]] +
            [[paragraph(value, body_style) for value in row] for row in rows],
            colWidths=col_widths, repeatRows=1, splitInRow=1, hAlign="LEFT",
        )
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#24474F")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#F0F6F5"), colors.white]),
            ("LINEBELOW", (0, -1), (-1, -1), 0.5, colors.HexColor("#BCCFCF")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(table)
    else:
        story.append(paragraph("Sin registros para los filtros seleccionados.", subtitle_style))

    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont(regular, 8)
        canvas.setFillColor(colors.HexColor("#52646B"))
        canvas.drawString(36, 25, system)
        canvas.drawRightString(paper[0] - 36, 25, f"Página {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)


@contextmanager
def _pending_file(destination: Path):
    fd, filename = mkstemp(dir=destination.parent, prefix=".asesorias-", suffix=destination.suffix)
    os.close(fd)
    temporary = Path(filename)
    try:
        yield temporary
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def write_report(report: Report, path: str | Path, *, system_name="Asesorias",
                 timezone="America/Hermosillo") -> None:
    """Write a Report as PDF, XLSX or CSV based on the file extension."""
    generated = datetime.now(ZoneInfo(timezone))
    path = Path(path)
    extension = path.suffix.lower()
    if extension not in {".pdf", ".xlsx", ".csv"}:
        raise ValueError("Selecciona un archivo PDF, Excel (.xlsx) o CSV.")
    with _pending_file(path) as temporary:
        _write_report(report, temporary, extension, system_name, generated)


def _write_report(report, path, extension, system_name, generated):
    if extension == ".pdf":
        _export_pdf(report, path, system_name, generated)
    elif extension == ".xlsx":
        from openpyxl import Workbook

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = _filename_sheet(report.title)
        _fill_sheet(sheet, report, system_name, generated)
        workbook.save(path)
    else:
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow([_spreadsheet_text(report.title)])
            writer.writerow([_spreadsheet_text(f"{system_name} · Generado el {display(generated)}")])
            if report.subtitle:
                writer.writerow([_spreadsheet_text(report.subtitle)])
            writer.writerow([_spreadsheet_text(label) for label in report.columns])
            for row in report.rows:
                writer.writerow([_spreadsheet_text(value) if isinstance(value, str)
                                 else f"{value:.2f}" if isinstance(value, Decimal)
                                 else display(value) for value in row])


def _local(value):
    return datetime.fromisoformat(value) if value else None


def _day(value):
    if isinstance(value, str):
        return date.fromisoformat(value[:10])
    return value.date() if isinstance(value, datetime) else value


def _duration(minutes: int) -> str:
    hours, remainder = divmod(minutes, 60)
    return f"{hours} h {remainder} min" if remainder else f"{hours} h"


FINANCIAL_METRICS = {
    "gross_service_revenue_cents": "Ingresos brutos por servicios impartidos",
    "service_revenue_cents": "Ingresos por servicios con ajustes",
    "payment_received_cents": "Dinero recibido",
    "pending_cents": "Pendiente de cobro",
    "expenses_cents": "Gastos",
    "refunds_cents": "Reembolsos",
    "net_profit_cents": "Beneficio neto",
    "credit_cents": "Saldo a favor pendiente de utilizar",
    "cash_flow_cents": "Flujo de efectivo",
    "advances_received_cents": "Anticipos recibidos",
    "penalties_cents": "Cargos por cancelación",
}

REPORT_TYPES = {
    "students": "Directorio de alumnos",
    "progress": "Historial académico",
    "attendance": "Historial de asistencia",
    "statement": "Estado de cuenta individual",
    "receipt": "Comprobante de pago",
    "finance": "Reporte financiero",
    "cash": "Ingresos, reembolsos y gastos",
    "agenda": "Agenda",
    "assessment": "Evaluación o lista de práctica",
    "solutions": "Solucionario independiente",
    "bank": "Banco de ejercicios",
    "projection": "Proyección económica",
    "rates": "Tarifas vigentes",
}
MESSAGE_TYPES = {
    "rates": "Tabla de tarifas",
    "individual_quote": "Cotización individual",
    "group_quote": "Cotización grupal",
    "confirmation": "Confirmación de asesoría",
    "reminder": "Recordatorio",
    "time_change": "Cambio de horario",
    "price_change": "Cambio de tarifa",
    "cancellation": "Cancelación",
    "reschedule": "Reprogramación",
    "payment": "Confirmación de pago",
    "debt": "Aviso de adeudo",
    "credit": "Saldo a favor",
    "academic": "Resumen académico",
}


class Reports:
    def __init__(self, db):
        self.db = db

    @property
    def system_name(self):
        return self.db.get_setting("system_name", "Asesorias")

    @property
    def timezone(self):
        return self.db.get_setting("timezone", "America/Hermosillo")

    def write(self, report: Report, path: str | Path) -> None:
        write_report(report, path, system_name=self.system_name, timezone=self.timezone)

    def _query(self, sql, params=()):
        return [dict(row) for row in self.db.query(sql, params)]

    def _row(self, table, identifier, message):
        if identifier is None:
            raise ValueError(message)
        row = self.db.one(f"SELECT * FROM {table} WHERE id = ?", (identifier,))
        if row is None:
            raise ValueError(message)
        return dict(row)

    def choices(self, entity):
        queries = {
            "student": ("SELECT id, name FROM students ORDER BY name COLLATE NOCASE, id", ("name",)),
            "session": ("""SELECT s.id, s.starts_at AS starts_at,
                           COALESCE(g.name, (SELECT GROUP_CONCAT(st.name, ', ')
                               FROM session_participants p JOIN students st ON st.id = p.student_id
                               WHERE p.session_id = s.id AND p.confirmed = 1), '') AS name
                           FROM sessions s LEFT JOIN groups g ON g.id = s.group_id
                           ORDER BY s.starts_at DESC, s.id DESC""", ("starts_at", "name")),
            "assessment": ("SELECT id, title FROM assessments ORDER BY id DESC", ("title",)),
            "payment": ("""SELECT p.id, p.occurred_at, p.amount_cents, s.name
                           FROM payments p JOIN students s ON s.id = p.student_id
                           ORDER BY p.occurred_at DESC, p.id DESC""",
                        ("occurred_at", "name", "amount_cents")),
            "group": ("SELECT id, name FROM groups ORDER BY name COLLATE NOCASE, id", ("name",)),
            "topic": ("SELECT id, name FROM topics ORDER BY name COLLATE NOCASE, id", ("name",)),
        }
        sql, keys = queries[entity]
        result = []
        for row in self._query(sql):
            labels = []
            for key in keys:
                value = row[key]
                if value in ("", None):
                    continue
                if key in {"starts_at", "occurred_at"}:
                    labels.append(display(_local(value)))
                elif key == "amount_cents":
                    labels.append(money(value))
                else:
                    labels.append(str(value))
            labels.append(f"#{row['id']}")
            result.append((row["id"], " · ".join(labels)))
        return result

    @staticmethod
    def _period(start, end):
        if start and end and _day(start) > _day(end):
            raise ValueError("La fecha inicial debe ser anterior o igual a la fecha final.")
        if start and end:
            return f"Periodo del {display(_day(start))} al {display(_day(end))}"
        if start:
            return f"Desde el {display(_day(start))}"
        if end:
            return f"Hasta el {display(_day(end))}"
        return "Todos los periodos"

    @staticmethod
    def _range(column, start, end):
        conditions = []
        params = []
        if start:
            conditions.append(f"date({column}) >= ?")
            params.append(_day(start).isoformat())
        if end:
            conditions.append(f"date({column}) <= ?")
            params.append(_day(end).isoformat())
        return conditions, params

    @staticmethod
    def _where(conditions):
        return "WHERE " + " AND ".join(conditions) if conditions else ""

    def build(self, kind, *, student_id=None, group_id=None, topic_id=None, modality=None,
              method=None, start=None, end=None, assessment_id=None, variant="A",
              payment_id=None, target_cents=31_700, available_minutes=480,
              max_sessions=5, max_participants=12):
        period = self._period(start, end)
        builders = {
            "students": lambda: self._students(start, end, period),
            "progress": lambda: self._progress(student_id, start, end, period),
            "attendance": lambda: self._attendance(student_id, start, end, period),
            "statement": lambda: self._statement(student_id, start, end, period),
            "receipt": lambda: self.payment_receipt(payment_id),
            "finance": lambda: self._finance(start, end, period, student_id=student_id, group_id=group_id,
                                             topic_id=topic_id, modality=modality, method=method),
            "cash": lambda: self._cash(start, end, period),
            "agenda": lambda: self._agenda(start, end, period),
            "assessment": lambda: self._assessment(assessment_id, variant, False),
            "solutions": lambda: self._assessment(assessment_id, variant, True),
            "bank": self._bank,
            "projection": lambda: self._projection(target_cents, available_minutes, max_sessions, max_participants),
            "rates": self._rates,
        }
        if kind not in builders:
            raise ValueError("Selecciona un tipo de reporte.")
        return builders[kind]()

    def _students(self, start, end, period):
        conditions, params = self._range("registered_on", start, end)
        rows = self._query(f"""SELECT * FROM students {self._where(conditions)}
                              ORDER BY name COLLATE NOCASE, id""", params)
        return Report(REPORT_TYPES["students"],
                      ("ID", "Alumno", "Teléfono", "Correo", "Institución", "Carrera o grado",
                       "Grupo escolar", "Registro", "Estado", "Observaciones"),
                      [(row["id"], row["name"], row["phone"], row["email"], row["institution"],
                        row["grade"], row["school_group"], _day(row["registered_on"]),
                        "Activo" if row["active"] else "Archivado", row["notes"]) for row in rows], period)

    def _progress(self, student_id, start, end, period):
        from .academic import Academic

        student = self._row("students", student_id, "Selecciona un alumno.")
        academic = Academic(self.db)
        rows = [dict(row) for row in academic.progress(student_id)]
        if start:
            rows = [row for row in rows if _day(row["recorded_on"]) >= _day(start)]
        if end:
            rows = [row for row in rows if _day(row["recorded_on"]) <= _day(end)]
        entries = [
            (_day(row["recorded_on"]), row["topic"], row["initial_level"], row["current_level"],
             f'{row["correct"]} correctos, {row["incorrect"]} incorrectos / {row["assigned"]} asignados',
             self._progress_details(row)) for row in rows
        ]
        for raw in academic.notes(student_id):
            row = dict(raw)
            entry_day = _day(row["recorded_on"])
            if (not start or entry_day >= _day(start)) and (not end or entry_day <= _day(end)):
                entries.append((entry_day, row["topic"] or "", "", "", "", row["text"]))
        for row in academic.student_results(student_id):
            entry_day = _day(row["recorded_on"])
            if (not start or entry_day >= _day(start)) and (not end or entry_day <= _day(end)):
                entries.append((entry_day, row["title"], "", "",
                                f'{row["score"]:g} / {row["total_points"]:g} puntos',
                                f'Versión {row["variant"]}\n{row["notes"]}'.strip()))
        for row in academic.assignments(student_id):
            assigned = _day(row["assigned_on"])
            reviewed = _day(row["reviewed_on"])
            if (not start or assigned >= _day(start)) and (not end or assigned <= _day(end)):
                entries.append((assigned, "Ejercicio asignado", "", "", "", row["statement"]))
            if reviewed and (not start or reviewed >= _day(start)) and (not end or reviewed <= _day(end)):
                details = "\n".join(filter(None, (row["statement"], row["notes"])))
                entries.append((reviewed, "Ejercicio revisado", "", "", row["outcome"], details))
        entries.sort(key=lambda row: row[0], reverse=True)
        return Report(REPORT_TYPES["progress"],
                      ("Fecha", "Tema o actividad", "Nivel inicial", "Nivel actual", "Práctica o calificación",
                       "Seguimiento"),
                      entries, f"{student['name']} · {period}")

    @staticmethod
    def _progress_details(row):
        fields = {"difficulties": "Dificultades", "mistakes": "Errores", "strengths": "Fortalezas",
                  "recommendations": "Recomendaciones", "objectives": "Objetivos", "notes": "Observaciones"}
        return "\n".join(f"{label} · {row[key]}" for key, label in fields.items() if row.get(key))

    def _attendance(self, student_id, start, end, period):
        conditions, params = self._range("s.starts_at", start, end)
        if student_id:
            conditions.append("p.student_id = ?")
            params.append(student_id)
        rows = self._query(f"""SELECT s.id, s.starts_at, s.status, st.name, p.attendance,
                               p.arrival_at, p.departure_at, s.actual_start_at, s.actual_end_at
                               FROM sessions s JOIN session_participants p ON p.session_id = s.id
                               JOIN students st ON st.id = p.student_id {self._where(conditions)}
                               ORDER BY s.starts_at DESC, st.name""", params)
        return Report(REPORT_TYPES["attendance"], ("Sesión", "Fecha programada", "Alumno", "Estado de sesión",
                      "Asistencia", "Llegada", "Retiro", "Inicio real", "Fin real"),
                      [(row["id"], _local(row["starts_at"]), row["name"], SESSION_STATES[row["status"]],
                        ATTENDANCE_STATES[row["attendance"]], _local(row["arrival_at"]), _local(row["departure_at"]),
                        _local(row["actual_start_at"]), _local(row["actual_end_at"])) for row in rows], period)

    def _statement(self, student_id, start, end, period):
        from .finance import CHARGE_STATUS_LABELS, Finance

        student = self._row("students", student_id, "Selecciona un alumno.")
        statement = Finance(self.db).statement(student_id)
        limits, params = self._range("s.starts_at", start, end)
        allowed = None
        if limits:
            allowed = {row["id"] for row in self._query(
                f"SELECT s.id FROM sessions s {self._where(limits)}", params)}
        rows = []
        for row in statement["charges"]:
            if allowed is None or row["session_id"] in allowed:
                rows.append((_local(row["starts_at"]), "Cargo de sesión", row["id"], row["session_id"],
                             pesos(row["amount_cents"]), pesos(row["pending_cents"]),
                             CHARGE_STATUS_LABELS[row["status"]]))
        for row in statement["movements"]:
            recorded = _local(row["occurred_at"])
            if ((start and recorded.date() < _day(start)) or (end and recorded.date() > _day(end))):
                continue
            detail = " · ".join(str(item) for item in (row.get("method"), row.get("concept")) if item)
            rows.append((recorded, row["type"], row["reference_id"],
                         row["session_id"], pesos(row["amount_cents"]), None, detail))
        rows.sort(key=lambda row: row[0], reverse=True)
        subtitle = (f"{student['name']} · {period}\nAdeudo actual {money(statement['pending_cents'])} · "
                    f"Saldo a favor actual {money(statement['credit_cents'])}")
        return Report(REPORT_TYPES["statement"],
                      ("Fecha", "Movimiento", "Folio", "Sesión", "Importe", "Adeudo de sesión", "Detalle"),
                      rows, subtitle)

    def payment_receipt(self, payment_id):
        from .finance import CHARGE_STATUS_LABELS, Finance

        if payment_id is None:
            raise ValueError("Selecciona un pago.")
        payment = Finance(self.db).payment_receipt(payment_id)
        rows = [
            ("Folio", payment["id"]), ("Alumno", payment["student_name"]),
            ("Fecha de pago", _local(payment["occurred_at"])),
            ("Método", payment["method"]), ("Importe recibido", pesos(payment["amount_cents"])),
            ("Concepto", payment["concept"]),
            ("Estado", CHARGE_STATUS_LABELS[payment["status"]]),
        ]
        if payment["session_id"]:
            rows.append(("Sesión", payment["session_id"]))
        if payment.get("starts_at"):
            rows.append(("Horario de la asesoría", _local(payment["starts_at"])))
        for key, label in (("applied_cents", "Importe aplicado"),
                           ("remaining_credit_cents", "Importe disponible del pago"),
                           ("refunded_cents", "Importe reembolsado")):
            if key in payment:
                rows.append((label, pesos(payment[key])))
        if payment["notes"]:
            rows.append(("Observaciones", payment["notes"]))
        return Report(f'Comprobante de pago #{payment["id"]}', ("Concepto", "Detalle"), rows,
                      self.db.get_setting("teacher_name", ""))

    def _finance(self, start, end, period, **filters):
        from .finance import Finance

        data = Finance(self.db).summary(start, end, **filters)
        context = []
        for key, table, label in (("student_id", "students", "Alumno"),
                                  ("group_id", "groups", "Grupo"), ("topic_id", "topics", "Tema")):
            if filters.get(key):
                entity = self._row(table, filters[key], f"Selecciona {label.lower()}.")
                context.append(f"{label} · {entity['name']}")
        for key, label in (("modality", "Modalidad"), ("method", "Método")):
            if filters.get(key):
                context.append(f"{label} · {filters[key]}")
        subtitle = "\n".join(filter(None, (period, " · ".join(context))))
        return Report(REPORT_TYPES["finance"], ("Indicador", "Importe"),
                      [(label, pesos(data[key])) for key, label in FINANCIAL_METRICS.items() if key in data],
                      subtitle)

    def _cash(self, start, end, period):
        conditions, params = self._range("source.occurred_at", start, end)
        where = self._where(conditions)
        rows = self._query(f"""
            SELECT * FROM (
                SELECT p.occurred_at, 'Pago recibido' AS kind, p.concept, p.amount_cents,
                       p.method, st.name, p.id AS reference_id, p.notes
                FROM payments p JOIN students st ON st.id = p.student_id
                UNION ALL
                SELECT e.occurred_at, 'Gasto', e.concept, -e.amount_cents, e.category,
                       st.name, e.id, e.notes
                FROM expenses e LEFT JOIN students st ON st.id = e.student_id
                UNION ALL
                SELECT r.occurred_at, 'Reembolso', r.reason, -r.amount_cents, r.method,
                       st.name, r.id, ''
                FROM refunds r JOIN payments p ON p.id = r.payment_id
                JOIN students st ON st.id = p.student_id
            ) AS source {where} ORDER BY source.occurred_at DESC, source.reference_id DESC
        """, params)
        return Report(REPORT_TYPES["cash"],
                      ("Fecha", "Tipo", "Concepto", "Importe", "Método o categoría", "Alumno", "Folio",
                       "Observaciones"),
                      [(_local(row["occurred_at"]), row["kind"], row["concept"], pesos(row["amount_cents"]),
                        row["method"], row["name"], row["reference_id"], row["notes"]) for row in rows], period)

    def _agenda(self, start, end, period):
        conditions, params = self._range("s.starts_at", start, end)
        rows = self._query(f"""SELECT s.*, g.name AS group_name,
                               (SELECT GROUP_CONCAT(t.name, ', ') FROM session_topics link
                                JOIN topics t ON t.id = link.topic_id WHERE link.session_id = s.id) AS topics,
                               (SELECT GROUP_CONCAT(st.name, ', ') FROM session_participants p
                                JOIN students st ON st.id = p.student_id
                                WHERE p.session_id = s.id AND p.confirmed = 1) AS students,
                               (SELECT SUM(p.price_cents) FROM session_participants p
                                WHERE p.session_id = s.id) AS total
                               FROM sessions s LEFT JOIN groups g ON g.id = s.group_id
                               {self._where(conditions)} ORDER BY s.starts_at, s.id""", params)
        return Report(REPORT_TYPES["agenda"], ("Sesión", "Inicio", "Fin previsto", "Grupo", "Participantes", "Temas",
                      "Modalidad / lugar", "Importe registrado", "Estado"),
                      [(row["id"], _local(row["starts_at"]),
                        _local(row["ends_at"]) + timedelta(minutes=row["extended_minutes"]), row["group_name"],
                        row["students"], row["topics"], " · ".join(filter(None, (row["modality"], row["location"]))),
                        pesos(row["total"] or 0), SESSION_STATES[row["status"]]) for row in rows], period)

    def _assessment(self, assessment_id, variant, solutions):
        from .academic import Academic

        if assessment_id is None:
            raise ValueError("Selecciona una evaluación o lista de práctica.")
        academic = Academic(self.db)
        record = academic.get_assessment(assessment_id)
        entries = academic.assessment_exercises(assessment_id, variant)
        if not entries:
            raise ValueError("La evaluación no tiene ejercicios para esta versión.")
        title = f"Solucionario · {record['title']}" if solutions else record["title"]
        columns = ("Número", "Enunciado", "Puntos", "Respuesta", "Procedimiento") if solutions else (
            "Número", "Enunciado", "Puntos")
        rows = []
        for row in entries:
            entry = (row["position"], row["statement"], row["points"])
            rows.append(entry + (row["answer"], row["procedure"]) if solutions else entry)
        subtitle = f"Versión {variant}"
        if record["instructions"] and not solutions:
            subtitle += f"\n{record['instructions']}"
        return Report(title, columns, rows, subtitle)

    def _bank(self):
        from .academic import Academic

        rows = [dict(row) for row in Academic(self.db).list_exercises()]
        return Report(REPORT_TYPES["bank"],
                      ("ID", "Tema", "Dificultad", "Enunciado", "Puntos", "Etiquetas"),
                      [(row["id"], row.get("topic"), row["difficulty"], row["statement"], row["points"],
                        row["tags"]) for row in rows])

    def _rates(self):
        from .rates import DURATIONS, Rates

        rates = Rates(self.db)
        version = rates.current_id()
        tariff = rates.tariff(version)
        return Report(REPORT_TYPES["rates"], ("Participantes", *(_duration(value) for value in DURATIONS)),
                      [("6 o más" if tier == 6 else tier, *(pesos(tariff[tier, value]) for value in DURATIONS))
                       for tier in range(1, 7)], f"Precio por persona y sesión · Versión {version}")

    def _projection(self, target_cents, available_minutes, max_sessions, max_participants):
        from .analytics import Analytics
        from .finance import Finance
        from .rates import Rates

        projection = Analytics(self.db, Rates(self.db), Finance(self.db)).optimize(target_cents, max_participants, available_minutes, max_sessions)
        summary = (f"Meta {money(target_cents)} · Ingreso estimado {money(projection.total_cents)} · "
                   f"Tiempo total {_duration(projection.elapsed_minutes)} · "
                   f"{'Meta alcanzada' if projection.reached else 'Meta sin alcanzar con las restricciones elegidas'}")
        return Report(REPORT_TYPES["projection"], ("Sesión", "Participantes", "Duración", "Ingreso estimado"),
                      [(index, scenario.participants, _duration(scenario.minutes), pesos(scenario.total_cents))
                       for index, scenario in enumerate(projection.sessions, 1)], summary)

    def export_all(self, path: str | Path) -> None:
        """Export a consistent snapshot of the operational tables to a single workbook."""
        from openpyxl import Workbook

        workbook = Workbook()
        workbook.remove(workbook.active)
        workbook.properties.title = f"{self.system_name} · Exportación completa"
        workbook.properties.creator = self.system_name
        generated = datetime.now(ZoneInfo(self.timezone))
        with self.db.transaction():
            tables = self._query("SELECT name FROM sqlite_master WHERE type = 'table' "
                                 "AND name NOT LIKE 'sqlite_%' ORDER BY name")
            for table in tables:
                name = table["name"]
                guarded_name = '"' + name.replace('"', '""') + '"'
                columns = tuple(row["name"] for row in self._query(f"PRAGMA table_info({guarded_name})"))
                rows = self._query(f"SELECT * FROM {guarded_name}")
                if name == "settings":
                    rows = [row for row in rows if not any(
                        marker in str(row.get("key", "")).lower()
                        for marker in ("password", "credential", "secret", "salt", "hash", "token")
                    )]
                sheet = workbook.create_sheet(_filename_sheet(name))
                report = Report(name, columns, [tuple(row[column] for column in columns) for row in rows])
                _fill_sheet(sheet, report, self.system_name, generated)
        with _pending_file(Path(path)) as temporary:
            workbook.save(temporary)

    def message(self, kind, *, student_id=None, session_id=None, payment_id=None,
                participants=1, minutes=60, previous_price_cents=None, detail="",
                student_name="", sessions=1):
        """Prepare text for review and copying. Does not initiate communication."""
        if kind not in MESSAGE_TYPES:
            raise ValueError("Selecciona un tipo de mensaje.")
        student_name = student_name.strip()
        if kind == "rates":
            report = self._rates()
            lines = [f"*Tarifas de {self.system_name}*", "Precio por alumno y asesoría."]
            for row in report.rows:
                tier, *amounts = row
                label = "1 participante" if tier == 1 else f"{tier} participantes"
                lines.append(f"\n*{label}*")
                lines.extend(f"• {duration} · {money(int(amount * 100))}"
                             for duration, amount in zip(report.columns[1:], amounts))
            return "\n".join(lines)
        if kind in {"individual_quote", "group_quote"}:
            from .rates import Rates

            count = 1 if kind == "individual_quote" else participants
            quote = Rates(self.db).quote(count, minutes)
            greeting = f"Hola, {student_name}." if student_name.strip() else "Hola."
            lines = [greeting, f"*{MESSAGE_TYPES[kind]}*",
                     f"• Participantes · {count}", f"• Duración por asesoría · {_duration(minutes)}",
                     f"• Precio por persona por asesoría · {money(quote.price_cents)}",
                     f"• Total por asesoría · {money(quote.total_cents)}"]
            if sessions > 1:
                lines.extend((f"• Número de asesorías · {sessions}",
                              f"• Total por el conjunto de asesorías · {money(quote.total_cents * sessions)}"))
            return "\n".join(lines + ([detail.strip()] if detail.strip() else []))
        if kind == "payment":
            from .finance import Finance

            if payment_id is None:
                raise ValueError("Selecciona un pago.")
            payment = Finance(self.db).payment_receipt(payment_id)
            lines = [f"Hola, {payment['student_name']}.", "*Confirmación de pago*",
                     f"• Folio · {payment['id']}", f"• Importe recibido · {money(payment['amount_cents'])}",
                     f"• Método de pago · {payment['method']}",
                     f"• Fecha · {display(_local(payment['occurred_at']))}"]
        elif kind in {"debt", "credit", "academic"}:
            student = self._row("students", student_id, "Selecciona un alumno.")
            lines = [f"Hola, {student['name']}.", f"*{MESSAGE_TYPES[kind]}*"]
            if kind == "academic":
                from .academic import Academic

                seen = set()
                for row in sorted(Academic(self.db).progress(student_id), key=lambda item: item["recorded_on"],
                                  reverse=True):
                    if row["topic_id"] not in seen:
                        seen.add(row["topic_id"])
                        lines.append(f"• {row['topic']} · {row['current_level']}")
                        if row["recommendations"]:
                            lines.append(f"  {row['recommendations']}")
                if not seen:
                    lines.append("Aún no hay avances registrados.")
            else:
                from .finance import Finance

                account = Finance(self.db).statement(student_id)
                amount = account["pending_cents"] if kind == "debt" else account["credit_cents"]
                if kind == "debt":
                    lines.append(f"• Importe pendiente actual · {money(amount)}")
                else:
                    lines.append(f"• Saldo disponible para próximas asesorías · {money(amount)}")
        else:
            session = self._row("sessions", session_id, "Selecciona una sesión.")
            lines = [f"Hola, {student_name}." if student_name.strip() else "Hola.", f"*{MESSAGE_TYPES[kind]}*",
                     f"• Asesoría · {display(_local(session['starts_at']))}",
                     f"• Duración · {_duration(session['duration_minutes'])}"]
            if session["modality"]:
                lines.append(f"• Modalidad · {session['modality']}")
            if session["location"]:
                lines.append(f"• Lugar · {session['location']}")
            if kind == "price_change" and previous_price_cents is not None:
                lines.extend((f"• Precio anterior por persona · {money(previous_price_cents)}",
                              f"• Diferencia por persona · {money(session['agreed_price_cents'] - previous_price_cents)}"))
            if kind in {"confirmation", "reminder", "price_change", "reschedule"}:
                lines.append(f"• Precio acordado por persona · {money(session['agreed_price_cents'])}")
            if kind == "confirmation":
                lines.append("Tu asesoría está confirmada." if session["status"] == "confirmed"
                             else "Por favor confirma tu asistencia.")
            if kind == "cancellation":
                lines.append("Se cancela la asesoría de este horario.")
            if kind == "reschedule":
                lines.append("Por favor confirma si puedes asistir en el nuevo horario.")
        if detail.strip():
            lines.append(detail.strip())
        return "\n".join(lines)
