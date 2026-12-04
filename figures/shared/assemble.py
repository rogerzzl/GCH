"""Compose true-size panels into one figure (PDF and SVG with editable text, PNG at 450 dpi)."""
from pathlib import Path
import json
import math
import xml.etree.ElementTree as ET
from PIL import Image
from pypdf import PdfReader, PdfWriter, Transformation

PT = 72 / 25.4
DPI = 450
SVG = 'http://www.w3.org/2000/svg'
ET.register_namespace('', SVG)
ET.register_namespace('xlink', 'http://www.w3.org/1999/xlink')


def _prefix_ids(node, prefix):
    ids = {n.attrib['id']: prefix + n.attrib['id'] for n in node.iter() if 'id' in n.attrib}
    for n in node.iter():
        for key, value in list(n.attrib.items()):
            if key == 'id':
                n.set(key, ids[value])
                continue
            for old, new in ids.items():
                value = value.replace('url(#' + old + ')', 'url(#' + new + ')')
                if value == '#' + old:
                    value = '#' + new
            n.set(key, value)


def assemble(folder, stem):
    """Place the panels listed in folder/placement.json (millimetres from the bottom-left corner)."""
    folder = Path(folder)
    config = json.loads((folder / 'placement.json').read_text())
    width, height = config['width_mm'], config['height_mm']
    writer = PdfWriter()
    page = writer.add_blank_page(width=width * PT, height=height * PT)
    canvas = Image.new('RGB', (math.ceil(width / 25.4 * DPI), math.ceil(height / 25.4 * DPI)), 'white')
    svg = ET.Element('{' + SVG + '}svg', {'width': f'{width}mm', 'height': f'{height}mm',
                                         'viewBox': f'0 0 {width * PT} {height * PT}', 'version': '1.1'})
    ET.SubElement(svg, '{' + SVG + '}rect', {'width': '100%', 'height': '100%', 'fill': 'white'})
    placed = []
    for p in config['panels']:
        x, y, w, h = [p[k] for k in ['x_mm', 'y_mm', 'width_mm', 'height_mm']]
        assert x >= 0 and y >= 0 and x + w <= width + .01 and y + h <= height + .01, p
        for a, b, c, d in placed:
            assert not (x < a + c - .01 and x + w > a + .01 and y < b + d - .01 and y + h > b + .01), 'overlapping panels'
        placed.append((x, y, w, h))
        pdf = folder / p['pdf']
        qa = json.loads(pdf.with_suffix('.qa.json').read_text())
        assert not any(qa[k] for k in ['text_overlaps', 'text_outside_page', 'text_spine_overlaps']), (pdf, qa)
        assert all(abs(a - b) < .01 for a, b in zip(qa['dimensions_mm'], [w, h]))
        panel_page = PdfReader(pdf).pages[0]
        page.merge_transformed_page(panel_page, Transformation().translate(tx=x * PT, ty=y * PT))
        source = ET.parse(folder / p['svg']).getroot()
        _prefix_ids(source, pdf.stem + '_')
        source.set('x', str(x * PT))
        source.set('y', str((height - y - h) * PT))
        source.set('width', str(w * PT))
        source.set('height', str(h * PT))
        svg.append(source)
        with Image.open(folder / p['png']) as im:
            canvas.paste(im.convert('RGB'), (round(x / 25.4 * DPI), round((height - y - h) / 25.4 * DPI)))
    stem = Path(stem)
    stem.parent.mkdir(parents=True, exist_ok=True)
    writer.add_metadata({'/Title': stem.name.replace('_', ' ')})
    writer.write(stem.with_suffix('.pdf'))
    ET.ElementTree(svg).write(stem.with_suffix('.svg'), encoding='utf-8', xml_declaration=True)
    canvas.save(stem.with_suffix('.png'), dpi=(DPI, DPI))
    return [stem.with_suffix('.' + e) for e in ('pdf', 'svg', 'png')]
