"""Seoul's 25 districts -> frontend/src/seoul.ts, the drawing the map screen uses.

    .venv/Scripts/python.exe -X utf8 scripts/build_seoul_map.py <seoul_municipalities_topo_simple.json>

Source: github.com/southkorea/seoul-maps, kostat/2013/json/seoul_municipalities_topo_simple.json
(Statistics Korea district borders, 2013). Each district keeps its outer ring and a label point;
the Han river is the border shared by a district north of it and one south of it. [lng, lat], 4 places.
"""
import json
import sys
from pathlib import Path

SOUTH = {'양천구', '강서구', '구로구', '금천구', '영등포구', '동작구', '관악구', '서초구', '강남구', '송파구', '강동구'}


def main(src):
    topo = json.loads(Path(src).read_text(encoding='utf-8'))
    sx, sy = topo['transform']['scale']
    tx, ty = topo['transform']['translate']
    arcs = []
    for arc in topo['arcs']:
        x = y = 0
        points = []
        for dx, dy in arc:
            x += dx
            y += dy
            points.append([round(x * sx + tx, 4), round(y * sy + ty, 4)])
        arcs.append(points)

    def ring(indexes):
        points = []
        for i in indexes:
            arc = arcs[i] if i >= 0 else arcs[~i][::-1]
            points += arc if not points else arc[1:]
        return points

    users, districts = {}, []
    for geometry in topo['objects']['seoul_municipalities_geo']['geometries']:
        name = geometry['properties']['name']
        polygons = geometry['arcs'] if geometry['type'] == 'MultiPolygon' else [geometry['arcs']]
        rings, best = [], None
        for polygon in polygons:
            for i in polygon[0]:
                users.setdefault(i if i >= 0 else ~i, []).append(name)
            points = ring(polygon[0])
            rings.append(points)
            area = cx = cy = 0
            for (x1, y1), (x2, y2) in zip(points, points[1:]):
                cross = x1 * y2 - x2 * y1
                area += cross
                cx += (x1 + x2) * cross
                cy += (y1 + y2) * cross
            if best is None or abs(area) > best[0]:
                best = (abs(area), round(cx / (3 * area), 4), round(cy / (3 * area), 4))
        districts.append({'name': name, 'at': [best[1], best[2]], 'rings': rings})
    river = [arcs[i] for i, names in users.items() if len(names) == 2 and (names[0] in SOUTH) != (names[1] in SOUTH)]

    out = Path(__file__).resolve().parents[1] / 'frontend' / 'src' / 'seoul.ts'
    body = json.dumps({'districts': districts, 'river': river}, ensure_ascii=False, separators=(',', ':'))
    out.write_text('// Written by scripts/build_seoul_map.py; do not edit by hand.\n'
                   'export type LngLat = [number, number]\n'
                   'export const seoul: { districts: { name: string; at: LngLat; rings: LngLat[][] }[]; river: LngLat[][] } = '
                   + body + ' as never\n', encoding='utf-8', newline='\n')
    print('%d districts, %d river pieces -> %s (%d bytes)' % (len(districts), len(river), out, out.stat().st_size))


if __name__ == '__main__':
    main(sys.argv[1])
