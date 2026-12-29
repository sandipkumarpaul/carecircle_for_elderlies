"""Draws the doctor summary PDF from already-authorized data (ReportLab, BSD licence)"""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

SECTION_TITLES = dict(medicines='Current medicines', adherence='Medicine adherence', vitals='Vital signs', symptoms='Symptom diary')
STYLES = getSampleStyleSheet()
BODY = ParagraphStyle('body', parent=STYLES['BodyText'], fontSize=9.5, leading=13)
SMALL = ParagraphStyle('small', parent=BODY, fontSize=8, leading=10.5, textColor=colors.HexColor('#555555'))
CELL = ParagraphStyle('cell', parent=BODY, fontSize=8.5, leading=11)


def p(text, style=BODY):
    return Paragraph(escape(str(text)), style)


def table(rows, widths):
    t = Table([[p(c, CELL) for c in row] for row in rows], colWidths=[w * mm for w in widths], repeatRows=1)
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e8eef2')), ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#b8c4cc')),
                           ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    return t


def percent(value):
    return 'No doses due' if value is None else f'{value}%'


def build(data: dict) -> bytes:
    """data comes from services.summaries.collect(): only sections the creator could read are present"""
    out = BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"CareCircle summary - {data['patient_name']}", author="CareCircle", invariant=True, pageCompression=0)
    story = [Paragraph('CareCircle health summary', STYLES['Title']),
             p(f"Patient: {data['patient_name']}"),
             p(f"Period: {data['period_label']} ({data['timezone']})"),
             p(f"Prepared: {data['generated_label']}"), Spacer(1, 4 * mm)]
    sections = data['sections']
    for name in ('medicines', 'adherence', 'vitals', 'symptoms'):
        if name not in sections:
            continue
        story.append(Paragraph(SECTION_TITLES[name], STYLES['Heading2']))
        body = data[name]
        if name == 'medicines':
            if data.get('allergies'):
                story.append(p('Reported allergies: ' + ', '.join(data['allergies'])))
            rows = [['Medicine', 'Dose', 'Times', 'Notes']] + [
                [f"{m['name']} ({m['generic_name']}) {m['strength']}", m['dose'], m['times'], m['notes']] for m in body]
            story.append(table(rows, [58, 28, 34, 54]) if body else p('No confirmed medicines.'))
        elif name == 'adherence':
            if body['eligible'] == 0:
                story.append(p('No doses were due in this period.'))
            else:
                story.append(p(f"Doses due: {body['eligible']}. Taken: {body['taken']} ({percent(body['adherence_percent'])}). "
                               f"Taken on time: {body['on_time']} ({percent(body['on_time_percent'])}). Skipped: {body['skipped']}. "
                               f"Missed: {body['missed']}. Not yet confirmed: {body['unconfirmed']}."))
                if body.get('by_medicine'):
                    rows = [['Medicine', 'Due', 'Taken', 'Adherence']] + [
                        [m['name'], m['eligible'], m['taken'], percent(m['adherence_percent'])] for m in body['by_medicine']]
                    story += [Spacer(1, 2 * mm), table(rows, [80, 25, 25, 44])]
            story.append(p('Same counting rule as the CareCircle adherence dashboard: skipped and missed doses stay in the total.', SMALL))
        elif name == 'vitals':
            rows = [['Measure', 'Readings', 'Latest', 'Lowest - highest']] + [
                [v['label'], v['count'], v['latest'], v['range']] for v in body]
            story.append(table(rows, [40, 22, 62, 50]) if body else p('No readings in this period.'))
        else:
            rows = [['When', 'Severity', 'Entry']] + [[s['when'], s['severity'], s['text']] for s in body]
            story.append(table(rows, [36, 22, 116]) if body else p('No symptom entries in this period.'))
            if data.get('symptoms_total', 0) > len(body):
                story.append(p(f"Showing the latest {len(body)} of {data['symptoms_total']} entries in this period.", SMALL))
            if any(s['flagged'] for s in body):
                story.append(p('"Possible link" means a person noted that a symptom might be related to a medicine. It is not a diagnosis.', SMALL))
        story.append(Spacer(1, 3 * mm))
    left = [SECTION_TITLES[s] for s in ('medicines', 'adherence', 'vitals', 'symptoms') if s not in sections]
    if left:
        story.append(p('Not included in this summary: ' + ', '.join(left) + '.', SMALL))
    story.append(p('Made by CareCircle from records kept by the patient and their care circle. It is a reminder and record-keeping '
                   'aid, not a medical device, diagnosis or advice. Adherence risk estimates are experimental and are not part of this summary.', SMALL))
    doc.build(story)
    return out.getvalue()
