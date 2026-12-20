"""Create the synthetic originals from data/corpus.json or check them without rewriting.

    python tools/corpus.py          # requires reportlab and fonts-dejavu-core
    python tools/corpus.py --check  # only the application's PDF/DOCX dependencies

The case labels in data/questions.json are authored separately. No model, query
matcher or search index is consulted by this script.
"""
import argparse
import json
import os
import re
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pdfplumber
from docx import Document
from docx.enum.text import WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

DATA = Path(__file__).resolve().parents[1] / 'data'
ORIGINALS = DATA / 'originals'
INK, GREEN, MUTED = '#142D3A', '#006D67', '#465E69'
NOTICE = 'Учебный фонд «Горизонт». Данные вымышлены.'


def local_date(d):
    return date.fromisoformat(d['date']).strftime('%d.%m.%Y')


def pdf(d, path):
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas

    fonts = Path(os.getenv('DEJAVU_DIR', '/usr/share/fonts/truetype/dejavu'))
    for face, suffix in (('R', ''), ('B', '-Bold')):
        pdfmetrics.registerFont(TTFont(face, str(fonts / f'DejaVuSans{suffix}.ttf')))

    w, h = A4
    left, right = 46, w - 46
    width = right - left
    c = Canvas(str(path), pagesize=A4, invariant=True, lang='ru-RU')
    c.setDateFormatter(lambda *_: "D:" + d["date"].replace("-", "") + "000000Z")
    c.setTitle(f"{d['title']}, {d['code']}, редакция {d['revision']}")
    c.setAuthor('Горизонт')
    c.setSubject(NOTICE)

    def lines(text):
        # Wrap before a measurement or a well number, never between its parts.
        tokens = re.findall(r'№ \d+\S*|\d+(?:,\d+)? (?:МПа|°C|м³/сут|мД|м|%)\S*|\S+', text)
        line = ''
        for token in tokens:
            candidate = (line + ' ' + token).strip()
            if pdfmetrics.stringWidth(candidate, 'R', 11.5) > width:
                yield line
                line = token
            else:
                line = candidate
        if line:
            yield line

    def label(x, y, value, size, face='R', color=INK, align='left'):
        c.setFont(face, size)
        c.setFillColor(HexColor(color))
        if align == 'right':
            c.drawRightString(x, h-y, value)
        else:
            c.drawString(x, h-y, value)

    def rule(y, color='#B8C9CE', thickness=.6):
        c.setStrokeColor(HexColor(color))
        c.setLineWidth(thickness)
        c.line(left, h-y, right, h-y)

    def grid(y, rows):
        columns = [0, .54, 1] if len(rows[0]) == 2 else [0, .54, .77, 1]
        c.setStrokeColor(HexColor('#B1C9CB'))
        c.setLineWidth(.55)
        for i, row in enumerate(rows):
            c.setFillColor(HexColor('#E7F3F1' if i == 0 else '#FFFFFF'))
            c.rect(left, h-y-30, width, 30, fill=1, stroke=1)
            for j, cell in enumerate(row):
                x = left + width*columns[j]
                face = 'B' if i == 0 else 'R'
                if pdfmetrics.stringWidth(cell, face, 10) > width*(columns[j+1]-columns[j])-20:
                    raise ValueError(f'Нет места в ячейке: {cell}')
                if j:
                    c.line(x, h-y, x, h-y-30)
                if j == 1 and len(row) == 3:
                    label(left + width*columns[j+1]-11, y+19.5, cell, 10, face, align='right')
                else:
                    label(x+11, y+19.5, cell, 10, face)
            y += 30
        return y

    n = max(chunk['page'] for chunk in d['chunks'])
    archived = d['status'] == 'archived'
    for p in range(1, n+1):
        label(left, 48, 'УЧАСТОК «СЕВЕРНЫЙ»', 10, 'B', GREEN)
        label(right, 48, f"{d['code']}   /   РЕД. {d['revision']}", 10, 'B', align='right')
        rule(63, GREEN, 1.5)
        size = min(21, 21*width/pdfmetrics.stringWidth(d['title'], 'B', 21))
        label(left, 107, d['title'], size, 'B')
        label(left, 135, f"{d['kind']} от {local_date(d)}", 10.5, color=MUTED)
        label(right, 135, 'Архивная редакция' if archived else 'Действующая редакция',
              10, 'B', '#8E4E12' if archived else GREEN, 'right')
        rule(158)
        y = 199
        for chunk in d['chunks']:
            if chunk['page'] != p:
                continue
            label(left, y, chunk['section'], 13, 'B')
            y += 26
            for line in lines(chunk['text']):
                label(left, y, line, 11.5)
                y += 18.5
            if 'table' in chunk:
                y = grid(y + 7, chunk['table']) + 12
            y += 26
        if y > 793:
            raise ValueError(f'{path}: текст не помещается на страницу {p}')
        rule(770)
        label(left, 794, NOTICE, 9, color=MUTED)
        label(right, 794, f'Страница {p} из {n}', 9, 'B', MUTED, 'right')
        c.showPage()
    c.save()


def docx(d, path):
    doc = Document()
    doc.core_properties.title = d['title']
    doc.core_properties.author = 'Горизонт'
    doc.core_properties.created = doc.core_properties.modified = datetime.fromisoformat(d['date'])
    doc.core_properties.comments = NOTICE
    layout = doc.sections[0]
    layout.page_width, layout.page_height = Cm(21), Cm(29.7)
    layout.left_margin = layout.right_margin = Cm(2)
    layout.top_margin = layout.bottom_margin = Cm(2.3)
    header = layout.header.paragraphs[0]
    header.style = doc.styles['Normal']
    header.paragraph_format.tab_stops.add_tab_stop(Cm(17), WD_TAB_ALIGNMENT.RIGHT)
    head = header.add_run(f"УЧАСТОК «СЕВЕРНЫЙ»\t{d['code']}     /     {local_date(d)}")
    head.font.size = Pt(10)
    head.font.color.rgb = RGBColor.from_string('006D67')
    layout.footer.paragraphs[0].text = NOTICE
    for name, size in [('Normal', 12), ('Title', 19), ('Heading 1', 14), ('Header', 10), ('Footer', 10)]:
        s = doc.styles[name]
        s.font.name, s.font.size = 'Times New Roman', Pt(size)
        fonts = s.element.get_or_add_rPr().rFonts
        for key in ('asciiTheme', 'hAnsiTheme', 'eastAsiaTheme', 'cstheme'):
            fonts.attrib.pop(qn('w:'+key), None)
        s.font.color.rgb = RGBColor.from_string('006D67' if name == 'Header' else '142D3A')
        s.paragraph_format.space_before = Pt(10 if name == 'Heading 1' else 0)
        s.paragraph_format.space_after = Pt(6)
        s.paragraph_format.line_spacing = 1.1
    for border in doc.styles['Title'].element.xpath('./w:pPr/w:pBdr/w:bottom'):
        border.set(qn('w:val'), 'nil')
    doc.styles['Title'].font.bold = True
    doc.add_heading(d['title'], level=0)
    doc.add_paragraph(f"Редакция {d['revision']} от {local_date(d)}")
    for chunk in d['chunks']:
        doc.add_heading(chunk['section'], level=1)
        p = doc.add_paragraph(chunk['text'])
        if 'fact' in chunk:
            p.paragraph_format.right_indent = Cm(2.8)
        if 'table' not in chunk:
            continue
        rows = chunk['table']
        t = doc.add_table(rows=len(rows), cols=3)
        t.autofit = False
        t.style = 'Light Shading Accent 1'
        for col, cm in zip(t.columns, [8.4, 4.3, 4.3]):
            col.width = Cm(cm)
        for i, row in enumerate(rows):
            for j, cell in enumerate(row):
                box = t.cell(i, j)
                box.width = t.columns[j].width
                shade = OxmlElement('w:shd')
                shade.set(qn('w:fill'), 'E7F3F1' if i == 0 else 'F5F8F8')
                box._tc.get_or_add_tcPr().append(shade)
                paragraph = box.paragraphs[0]
                paragraph.alignment = 2 if j else 0
                paragraph.paragraph_format.space_before = Pt(4)
                paragraph.paragraph_format.space_after = Pt(4)
                run = paragraph.add_run(cell)
                run.bold = i == 0
                run.font.color.rgb = RGBColor.from_string('142D3A')
    # Keep ZIP timestamps stable across local builds.
    buf = BytesIO()
    doc.save(buf)
    with ZipFile(buf) as src, ZipFile(path, 'w') as dst:
        for name in src.namelist():
            dst.writestr(ZipInfo(name), src.read(name), compress_type=ZIP_DEFLATED)


def normalize(text):
    return ' '.join(text.split())


def validate(d, path):
    if path.suffix == '.pdf':
        with pdfplumber.open(path) as doc:
            if doc.metadata['CreationDate'][2:10] != d['date'].replace('-', ''):
                raise ValueError(f'{path}: неверная дата файла')
            pages = [normalize(page.extract_text()) for page in doc.pages]
            tables = [page.extract_tables() for page in doc.pages]
    else:
        doc = Document(path)
        if doc.core_properties.created.date().isoformat() != d['date']:
            raise ValueError(f'{path}: неверная дата файла')
        pages = [normalize(' '.join(p.text for p in doc.paragraphs))]
        tables = [[[[cell.text for cell in row.cells] for row in t.rows] for t in doc.tables]]
    if len(pages) != max(c['page'] for c in d['chunks']):
        raise ValueError(f'{path}: неверное число страниц')
    for c in d['chunks']:
        i = c['page']-1
        if normalize(c['text']) not in pages[i] or c['section'] not in pages[i]:
            raise ValueError(f"{c['id']}: не найдена цитата или раздел")
        if 'table' in c and c['table'] not in tables[i]:
            raise ValueError(f"{c['id']}: таблица не совпадает с эталоном: {tables[i]}")
        if 'fact' in c:
            f = c['fact']
            if f["well"] not in c['text'] or f"{f['value']} {f['unit']}".strip() not in c['text']:
                raise ValueError(f"{c['id']}: значение отсутствует в цитате")
            if f['at'] and date.fromisoformat(f['at']).strftime('%d.%m.%Y') not in c['text']:
                raise ValueError(f"{c['id']}: дата не подтверждена")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Проверить существующие файлы')
    args = parser.parse_args()
    documents = json.loads((DATA/'corpus.json').read_text('utf-8'))
    questions = json.loads((DATA/'questions.json').read_text('utf-8'))
    citations = {}
    doc_ids = set()
    if not args.check:
        ORIGINALS.mkdir(exist_ok=True)
    for d in documents:
        path = ORIGINALS / d['file']
        if d['id'] in doc_ids or not re.fullmatch(r'[A-Za-z0-9_-]+\.(pdf|docx)', d['file']):
            raise ValueError(d['id'])
        doc_ids.add(d['id'])
        if not args.check:
            (pdf if path.suffix == '.pdf' else docx)(d, path)
        validate(d, path)
        for c in d['chunks']:
            if c['id'] in citations:
                raise ValueError(c['id'])
            citations[c['id']] = c['text']
    for q in questions:
        text = ' '.join(citations[k] for k in q['expected'])
        if (q['status'] == 'insufficient') != (not q['expected']) or not all(k in text for k in q['contains']):
            raise ValueError(q['question'])
    print(f'Проверено документов: {len(documents)}, фрагментов: {len(citations)}, вопросов: {len(questions)}.')


if __name__ == '__main__':
    main()
