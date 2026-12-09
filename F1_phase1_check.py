"""Phase 1: probe real data for the 2025 Bahrain Grand Prix. No synthetic fallback."""
import argparse
import json
from pathlib import Path
import time

import pandas as pd
import requests
from bs4 import BeautifulSoup

OPEN = 'https://api.openf1.org/v1/'
JOL = 'https://api.jolpi.ca/ergast/f1/2025/4/'
OFFICIAL = 'https://www.formula1.com/en/results/2025/races/1257/bahrain/race-result'

class SourceProbe:
    def __init__(self, output):
        self.output = Path(output)
        self.output.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()
        self.session.headers['User-Agent'] = 'University F1 data project (educational research)'
        self.audit = []

    def fetch(self, url, params=None):
        response = self.session.get(url, params=params, timeout=25)
        response.raise_for_status()
        return response

    def save(self, name, rows, required):
        frame = pd.DataFrame(rows)
        missing = sorted(set(required) - set(frame.columns))
        if frame.empty or missing:
            raise ValueError(f'No usable rows or missing fields: {missing}')
        frame.to_csv(self.output / f'{name}.csv', index=False, encoding='utf-8-sig')
        (self.output / f'{name}.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
        return frame

    def probe(self, name, fn):
        try:
            frame = fn()
            self.audit.append({'source': name, 'status': 'PASS', 'rows': len(frame), 'detail': ', '.join(map(str, frame.columns))})
            print(f'PASS {name}: {len(frame)} rows')
            return frame
        except (requests.RequestException, ValueError, KeyError, TypeError, IndexError) as exc:
            self.audit.append({'source': name, 'status': 'FAIL', 'rows': 0, 'detail': str(exc)})
            print(f'FAIL {name}: {exc}')
            return None
        finally:
            time.sleep(0.5)

    def openf1(self, endpoint, params, required):
        rows = self.fetch(OPEN + endpoint, params).json()
        if not isinstance(rows, list):
            raise ValueError('Expected JSON list')
        return self.save('openf1_' + endpoint, rows, required)

    def jolpica(self, endpoint, field):
        data = self.fetch(JOL + endpoint + '/', {'limit': 100}).json()['MRData']
        rows = []
        for race in data['RaceTable']['Races']:
            for item in race[field]:
                rows.append({'year': int(race['season']), 'round': int(race['round']),
                             'date': race['date'], 'driver_number': int(item['number']),
                             'driver_id': item['Driver']['driverId'],
                             'driver_code': item['Driver'].get('code'),
                             'team_id': item.get('Constructor', {}).get('constructorId'),
                             **{k: v for k, v in item.items() if k not in ('Driver', 'Constructor', 'number')}})
        return self.save('jolpica_' + endpoint, rows, ['driver_number', 'position', 'driver_id'])

    def official(self):
        soup = BeautifulSoup(self.fetch(OFFICIAL).text, 'html.parser')
        rows = []
        for table in soup.select('table'):
            headers = [x.get_text(' ', strip=True) for x in table.select('thead th')]
            if not headers or not {'No.', 'Driver', 'Pts.'}.issubset(headers):
                continue
            for tr in table.select('tbody tr'):
                cells = [x.get_text(' ', strip=True) for x in tr.select('td')]
                if len(cells) == len(headers):
                    rows.append(dict(zip(headers, cells)))
            if rows:
                break
        return self.save('official_results', rows, ['No.', 'Driver', 'Pts.'])

    def run(self):
        official = self.probe('official_results', self.official)
        results = self.probe('jolpica_results', lambda: self.jolpica('results', 'Results'))
        self.probe('jolpica_qualifying', lambda: self.jolpica('qualifying', 'QualifyingResults'))
        sessions = self.probe('openf1_sessions', lambda: self.openf1('sessions', {'year': 2025, 'country_name': 'Bahrain', 'session_name': 'Race'}, ['session_key', 'meeting_key', 'date_start']))
        drivers = None
        endpoints = {'drivers': ['driver_number', 'session_key'], 'laps': ['driver_number', 'lap_number', 'lap_duration'], 'stints': ['driver_number', 'lap_start', 'lap_end', 'compound'], 'pit': ['driver_number', 'lap_number'], 'weather': ['date', 'rainfall'], 'race_control': ['date', 'category', 'message']}
        if sessions is not None and len(sessions) == 1:
            key = int(sessions.iloc[0]['session_key'])
            for name, required in endpoints.items():
                frame = self.probe('openf1_' + name, lambda n=name, r=required: self.openf1(n, {'session_key': key}, r))
                if name == 'drivers':
                    drivers = frame
        else:
            for name in endpoints:
                self.audit.append({'source': 'openf1_' + name, 'status': 'SKIP', 'rows': 0, 'detail': 'Race session key not uniquely identified'})
        if results is not None and drivers is not None and official is not None:
            def compare():
                a = results[['driver_number']].assign(jolpica=True)
                b = drivers[['driver_number']].assign(openf1=True)
                c = pd.DataFrame({'driver_number': pd.to_numeric(official['No.'], errors='raise'), 'official': True})
                for x in (a,b,c):
                    x['driver_number'] = pd.to_numeric(x['driver_number'], errors='raise').astype(int)
                    if x['driver_number'].duplicated().any():
                        raise ValueError('Duplicate driver number in source')
                merged = a.merge(b, on='driver_number', how='outer', validate='one_to_one').merge(c, on='driver_number', how='outer', validate='one_to_one')
                merged['all_three'] = merged[['jolpica','openf1','official']].notna().all(axis=1)
                merged.to_csv(self.output / 'driver_join_check.csv', index=False, encoding='utf-8-sig')
                if not merged['all_three'].all():
                    raise ValueError('Unmatched driver numbers; inspect driver_join_check.csv')
                return merged
            self.probe('cross_source_driver_join', compare)
        else:
            self.audit.append({'source':'cross_source_driver_join','status':'SKIP','rows':0,'detail':'One or more source tables unavailable'})
        pd.DataFrame(self.audit).to_csv(self.output / 'audit.csv', index=False, encoding='utf-8-sig')
        return 0 if all(x['status'] == 'PASS' for x in self.audit) else 1

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='f1_probe_output')
    args = parser.parse_args()
    raise SystemExit(SourceProbe(args.output).run())
