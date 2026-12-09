"""BEYOND THE MACHINE | F1 batch data collector (historical races only)."""
import argparse
import json
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

import pandas as pd
import requests
from bs4 import BeautifulSoup

OPEN = 'https://api.openf1.org/v1/'
JOL = 'https://api.jolpi.ca/ergast/f1/'
F1 = 'https://www.formula1.com'
ENDPOINTS = {
    'drivers': ['driver_number', 'session_key'],
    'laps': ['driver_number', 'session_key', 'lap_number', 'lap_duration'],
    'stints': ['driver_number', 'session_key', 'lap_start', 'lap_end', 'compound'],
    'pit': ['driver_number', 'session_key', 'lap_number'],
    'weather': ['session_key', 'date', 'rainfall'],
    'race_control': ['session_key', 'date', 'category', 'message'],
}


def validate(rows, required):
    if not isinstance(rows, list) or not rows:
        raise ValueError('No records returned')
    frame = pd.DataFrame(rows)
    missing = set(required) - set(frame.columns)
    if missing:
        raise ValueError(f'Missing fields: {sorted(missing)}')
    return frame


def parse_official_results(html):
    soup = BeautifulSoup(html, 'html.parser')
    for table in soup.select('table'):
        headers = [x.get_text(' ', strip=True) for x in table.select('thead th')]
        if not {'No.', 'Driver', 'Pts.'}.issubset(headers):
            continue
        rows = []
        for tr in table.select('tbody tr'):
            cells = [x.get_text(' ', strip=True) for x in tr.select('td')]
            if len(cells) == len(headers):
                rows.append(dict(zip(headers, cells)))
        if rows:
            return rows
    raise ValueError('Official results table not found')


def parse_official_calendar(html, year):
    soup = BeautifulSoup(html, 'html.parser')
    for table in soup.select('table'):
        headers = [x.get_text(' ', strip=True) for x in table.select('thead th')]
        if not {'Grand Prix', 'Date'}.issubset(headers):
            continue
        races = []
        for tr in table.select('tbody tr'):
            cells = tr.select('td')
            if len(cells) != len(headers):
                continue
            link = cells[headers.index('Grand Prix')].select_one('a[href]')
            if link is None:
                continue
            url = urljoin(F1, link['href'])
            path = urlparse(url).path
            if urlparse(url).netloc != 'www.formula1.com' or not re.fullmatch(rf'/en/results/{year}/races/\d+/[^/]+/race-result/?', path):
                continue
            date = pd.to_datetime(cells[headers.index('Date')].get_text(' ', strip=True) + f' {year}', format='%d %b %Y').date().isoformat()
            races.append({'date': date, 'url': url, 'name': link.get_text(' ', strip=True)})
        if races:
            return races
    raise ValueError('Official calendar table not found')


def match_date(rows, target, field):
    # Prefer an exact UTC date. A local/UTC date difference of one day is allowed only when unique.
    t = pd.Timestamp(target).date()
    distances = [(abs((pd.Timestamp(row[field]).date() - t).days), row) for row in rows]
    exact = [row for d, row in distances if d == 0]
    near = [row for d, row in distances if d <= 1]
    candidates = exact or near
    if len(candidates) != 1:
        raise ValueError(f'Cannot uniquely match date {target}: {len(candidates)} candidates')
    return candidates[0]


def flatten_jolpica(race, field):
    return [{'year': int(race['season']), 'round': int(race['round']), 'date': race['date'],
             'driver_number': int(item['number']), 'driver_id': item['Driver']['driverId'],
             'driver_code': item['Driver'].get('code'),
             'team_id': item.get('Constructor', {}).get('constructorId'),
             **{k: v for k, v in item.items() if k not in ('Driver', 'Constructor', 'number')}}
            for item in race[field]]


def driver_check(official, results, drivers):
    a = pd.DataFrame({'driver_number': pd.to_numeric(official['No.'], errors='raise'),
                      'official_points': pd.to_numeric(official['Pts.'], errors='raise')})
    b = pd.DataFrame({'driver_number': pd.to_numeric(results['driver_number'], errors='raise'),
                      'jolpica_points': pd.to_numeric(results['points'], errors='raise')})
    c = pd.DataFrame({'driver_number': pd.to_numeric(drivers['driver_number'], errors='raise'), 'openf1': True})
    merged = a.merge(b, how='outer', on='driver_number', validate='one_to_one').merge(c, how='outer', on='driver_number', validate='one_to_one')
    merged['all_three'] = merged[['official_points','jolpica_points','openf1']].notna().all(axis=1)
    merged['points_match'] = merged['official_points'].eq(merged['jolpica_points'])
    return merged


class DataCollector:
    def __init__(self, output='data/raw', refresh=False):
        self.root = Path(output)
        self.root.mkdir(parents=True, exist_ok=True)
        self.refresh = refresh
        self.http = requests.Session()
        self.http.headers['User-Agent'] = 'University F1 data project (educational research)'
        self.audit = []
        self.run_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")

    def fetch(self, url, params=None):
        for attempt in range(3):
            time.sleep(1.1)  # sequential requests; no parallel API traffic
            try:
                res = self.http.get(url, params=params, timeout=40)
                res.raise_for_status()
                return res
            except requests.RequestException as exc:
                code = getattr(exc.response, 'status_code', None)
                if attempt == 2 or (code is not None and code < 500 and code not in (408, 429)):
                    raise
                retry = exc.response.headers.get('Retry-After', '') if exc.response is not None else ''
                delay = max(5 * (attempt + 1), int(retry)) if retry.isdigit() else 5 * (attempt + 1)
                print(f'  RETRY {attempt+1}/2 after {delay}s: {url}', flush=True)
                time.sleep(delay)

    def record(self, year, round_no, name, status, rows=0, detail=''):
        self.audit.append(dict(year=year, round=round_no, source=name, status=status, rows=rows, detail=detail))
        print(f'  {status:6} {name}: {rows} rows {detail if status in ("FAIL", "SKIP", "WARN") else ""}', flush=True)

    def flush(self):
        # Preserve history; latest run also has a separate compact audit.
        frame = pd.DataFrame(self.audit, columns=['year','round','source','status','rows','detail'])
        frame.to_csv(self.root / 'audit_latest.csv', index=False, encoding='utf-8-sig')
        history = self.root / 'audit_history'
        history.mkdir(exist_ok=True)
        frame.to_csv(history / f'audit_{self.run_id}.csv', index=False, encoding='utf-8-sig')

    def table(self, folder, year, round_no, name, fn, required):
        folder.mkdir(parents=True, exist_ok=True)
        js, csv = folder / (name + '.json'), folder / (name + '.csv')
        try:
            cached = False
            if not self.refresh and js.exists():
                try:
                    rows = json.loads(js.read_text(encoding='utf-8'))
                    frame = validate(rows, required)
                    cached = True
                except (ValueError, TypeError):
                    cached = False
            if not cached:
                rows = fn()
                frame = validate(rows, required)
                tmp = js.with_suffix('.tmp')
                tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
                tmp.replace(js)
            frame.to_csv(csv, index=False, encoding='utf-8-sig')
            self.record(year, round_no, name, 'CACHED' if cached else 'PASS', len(frame))
            return frame
        except (requests.RequestException, ValueError, KeyError, TypeError, IndexError, OSError) as exc:
            self.record(year, round_no, name, 'FAIL', detail=str(exc))
            return None

    def jol_races(self, path):
        data = self.fetch(JOL + path, {'limit': 100}).json()['MRData']
        return data['RaceTable']['Races']

    def race_rows(self, year, round_no, endpoint, field):
        rows = self.jol_races(f'{year}/{round_no}/{endpoint}/')
        if len(rows) != 1 or int(rows[0]['round']) != round_no or int(rows[0]['season']) != year:
            raise ValueError('Jolpica race identity mismatch')
        return flatten_jolpica(rows[0], field)

    def collect(self, year, limit=None):
        yfolder = self.root / str(year)
        schedule = self.table(yfolder, year, 0, 'jolpica_calendar', lambda: self.jol_races(f'{year}/races/'), ['season','round','date','raceName'])
        official = self.table(yfolder, year, 0, 'official_calendar', lambda: parse_official_calendar(self.fetch(f'{F1}/en/results/{year}/races').text, year), ['date','url','name'])
        sessions = self.table(yfolder, year, 0, 'openf1_race_sessions', lambda: self.fetch(OPEN+'sessions', {'year':year,'session_name':'Race'}).json(), ['session_key','date_start'])
        self.flush()
        if schedule is None:
            return
        races = schedule.assign(_round=pd.to_numeric(schedule['round'])).sort_values('_round').to_dict('records')
        if limit is not None:
            races = races[:limit]
        for i, race in enumerate(races, 1):
            r = int(race['round'])
            date = race['date']
            folder = yfolder / f'round_{r:02d}'
            print(f'\n[{i}/{len(races)}] {year} R{r:02d} {race["raceName"]}', flush=True)
            result = self.table(folder, year, r, 'jolpica_results', lambda: self.race_rows(year,r,'results','Results'), ['driver_number','driver_id','position','grid','points','status'])
            self.table(folder, year, r, 'jolpica_qualifying', lambda: self.race_rows(year,r,'qualifying','QualifyingResults'), ['driver_number','driver_id','position'])
            off = None
            if official is not None:
                off = self.table(folder, year, r, 'official_results', lambda: parse_official_results(self.fetch(match_date(official.to_dict('records'),date,'date')['url']).text), ['No.','Driver','Pts.'])
            else:
                self.record(year,r,'official_results','SKIP',detail='Official calendar unavailable')
            dr = None
            if sessions is not None:
                sf = self.table(folder,year,r,'openf1_sessions',lambda: [match_date(sessions.to_dict('records'), date, 'date_start')], ['session_key','date_start'])
                if sf is not None and len(sf)==1:
                    key = int(sf.iloc[0]['session_key'])
                    for endpoint, required in ENDPOINTS.items():
                        frame = self.table(folder,year,r,'openf1_'+endpoint,lambda e=endpoint: self.fetch(OPEN+e, {'session_key':key}).json(),required)
                        if frame is not None and not pd.to_numeric(frame['session_key'],errors='coerce').eq(key).all():
                            self.record(year,r,'identity_'+endpoint,'FAIL',detail='Session key mismatch')
                            frame = None
                        if endpoint=='drivers':
                            dr = frame
                else:
                    for endpoint in ENDPOINTS:
                        self.record(year,r,'openf1_'+endpoint,'SKIP',detail='No unique race session')
            else:
                for endpoint in ENDPOINTS:
                    self.record(year,r,'openf1_'+endpoint,'SKIP',detail='Session calendar unavailable')
            if all(x is not None for x in (off,result,dr)):
                try:
                    check = driver_check(off,result,dr)
                    check.to_csv(folder/'driver_join_check.csv',index=False,encoding='utf-8-sig')
                    good = check['all_three'].all() and check['points_match'].all()
                    self.record(year,r,'cross_source_driver_join','PASS' if good else 'WARN',len(check),'' if good else 'Inspect driver_join_check.csv; sources may differ')
                except (ValueError, KeyError, TypeError) as exc:
                    self.record(year,r,'cross_source_driver_join','FAIL',detail=str(exc))
            else:
                self.record(year,r,'cross_source_driver_join','SKIP',detail='One or more sources unavailable')
            self.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--year', type=int, choices=[2023,2024,2025], default=2025)
    parser.add_argument('--limit', type=int, help='Download only the first N races')
    parser.add_argument('--output', default='data/raw')
    parser.add_argument('--refresh', action='store_true', help='Fetch again rather than use saved JSON')
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error('--limit must be positive')
    collector = DataCollector(args.output, args.refresh)
    try:
        collector.collect(args.year,args.limit)
    finally:
        collector.flush()
    counts = pd.Series([row['status'] for row in collector.audit]).value_counts()
    print('\nSUMMARY:', counts.to_dict())
    print('Audit:', collector.root / 'audit_latest.csv')
    return int(any(row['status'] in ('FAIL','SKIP','WARN') for row in collector.audit))


if __name__ == '__main__':
    raise SystemExit(main())
