"""Subway stations the map shows as landmarks -> frontend/src/stations.ts.

    .venv/Scripts/python.exe -X utf8 scripts/build_stations.py

Each name is looked up once with Kakao's place search (subway stations only); the first tier is
shown from a middle zoom, the second only close up. Needs KAKAO_REST_API_KEY in .env.
"""
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from eqa import places          # noqa: E402

# Interchanges and the stations people name a neighbourhood by.
FIRST = ('서울역 시청 광화문 종로3가 동대문역사문화공원 혜화 홍대입구 신촌 공덕 여의도 영등포 용산 이태원 '
         '사당 강남 고속터미널 압구정 삼성 잠실 건대입구 성수 왕십리 청량리 노원 수유 연신내 '
         '디지털미디어시티 김포공항 신도림 서울대입구 천호 수서 양재').split()
SECOND = ('경복궁 안국 종각 을지로입구 을지로3가 을지로4가 명동 충무로 회현 서대문 독립문 한성대입구 성신여대입구 '
          '동대문 신당 약수 한강진 녹사평 삼각지 숙대입구 효창공원앞 합정 망원 상수 이대 마포구청 불광 구파발 '
          '옥수 금호 뚝섬 서울숲 강변 군자 회기 태릉입구 창동 쌍문 미아사거리 길음 상봉 '
          '신사 논현 교대 역삼 선릉 청담 강남구청 학동 신논현 남부터미널 방배 이수 노량진 대방 신림 '
          '구로디지털단지 가산디지털단지 당산 문래 목동 오목교 마곡나루 발산 까치산 '
          '석촌 올림픽공원 몽촌토성 강동 암사 복정 양재시민의숲 한티 도곡').split()


def main():
    key = places.secret('KAKAO_REST_API_KEY')
    found, missed = [], []
    with httpx.Client(timeout=15, headers={'User-Agent': places.AGENT}) as client:
        for tier, names in ((1, FIRST), (2, SECOND)):
            for name in names:
                query = name if name.endswith('역') else name + '역'
                response = client.get(places.KAKAO_PLACES, headers={'Authorization': 'KakaoAK ' + key},
                                      params={'query': query, 'category_group_code': 'SW8', 'size': 5})
                response.raise_for_status()
                hit = next((d for d in response.json().get('documents') or []
                            if d['place_name'].split()[0] == query and d['address_name'].startswith('서울')), None)
                if hit:
                    found.append({'name': name, 'tier': tier, 'at': [round(float(hit['x']), 4), round(float(hit['y']), 4)]})
                else:
                    missed.append(name)
    out = Path(__file__).resolve().parents[1] / 'frontend' / 'src' / 'stations.ts'
    out.write_text('// Written by scripts/build_stations.py; do not edit by hand.\n'
                   'export const stations: { name: string; tier: 1 | 2; at: [number, number] }[] = '
                   + json.dumps(found, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8', newline='\n')
    print('%d stations -> %s' % (len(found), out))
    if missed:
        print('not found:', ' '.join(missed))


if __name__ == '__main__':
    main()
