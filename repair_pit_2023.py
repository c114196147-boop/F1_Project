"""Temporary ETL repair tool: supplement missing 2023 R01-R06 pit data.
Run from project root. Original OpenF1 files and audit logs are not modified.
"""
from pathlib import Path
import json
import math
import pandas as pd
from data_collector import DataCollector, JOL

ROOT = Path('data/raw')


def duration_seconds(value):
    if value is None or str(value).strip() == '':
        return None
    try:
        parts = str(value).split(':')
        if len(parts) not in (1, 2):
            return None
        seconds = float(parts[-1]) + (60 * int(parts[0]) if len(parts) == 2 else 0)
        return seconds if math.isfinite(seconds) and seconds >= 0 else None
    except (TypeError, ValueError):
        return None


def fetch_pits(collector, round_no, drivers):
    mapping = {str(row['driver_id']): int(row['driver_number']) for row in drivers}
    if len(mapping) != len(drivers):
        raise ValueError('Duplicate driver IDs in race results')
    records, pages = [], []
    offset, total = 0, None
    url = f'{JOL}2023/{round_no}/pitstops/'
    while total is None or offset < total:
        payload = collector.fetch(url, {'limit': 100, 'offset': offset}).json()
        data = payload['MRData']
        actual_total = int(data['total'])
        if total is not None and total != actual_total:
            raise ValueError('Pagination total changed')
        total = actual_total
        if int(data['offset']) != offset:
            raise ValueError('Pagination offset mismatch')
        races = data['RaceTable']['Races']
        if len(races) != 1:
            raise ValueError('No unique pit-stop race')
        race = races[0]
        if int(race['season']) != 2023 or int(race['round']) != round_no:
            raise ValueError('Race identity mismatch')
        stops = race.get('PitStops', race.get('Pitstops', []))
        if not stops:
            raise ValueError('Empty pit-stop page')
        pages.append(payload)
        for stop in stops:
            driver_id = stop['driverId']
            lap = int(stop['lap'])
            stop_no = int(stop['stop'])
            if lap < 1 or stop_no < 1:
                raise ValueError('Invalid lap or stop number')
            records.append({'year': 2023, 'round': round_no, 'driver_id': driver_id,
                'driver_number': mapping[driver_id], 'lap_number': lap,
                'stop_number': stop_no, 'time_raw': stop.get('time'),
                'duration_raw': stop.get('duration'),
                'lane_duration': duration_seconds(stop.get('duration')),
                'stop_duration': None, 'source': 'jolpica'})
        offset += len(stops)
    if len(records) != total or not records:
        raise ValueError('Incomplete pit-stop download')
    frame = pd.DataFrame(records)
    if frame.duplicated(['driver_id', 'stop_number']).any():
        raise ValueError('Duplicate pit-stop key')
    return frame, pages


def main():
    collector = DataCollector(ROOT)
    audit = []
    for round_no in range(1, 7):
        folder = ROOT / '2023' / f'round_{round_no:02d}'
        print(f'2023 R{round_no:02d}', flush=True)
        try:
            drivers = json.loads((folder / 'jolpica_results.json').read_text(encoding='utf-8'))
            frame, pages = fetch_pits(collector, round_no, drivers)
            (folder / 'jolpica_pit_raw.json').write_text(json.dumps(pages, indent=2, ensure_ascii=False), encoding='utf-8')
            frame.to_json(folder / 'jolpica_pit.json', orient='records', indent=2, force_ascii=False)
            frame.to_csv(folder / 'jolpica_pit.csv', index=False, encoding='utf-8-sig')
            missing = int(frame['lane_duration'].isna().sum())
            detail = f'Jolpica fallback; missing lane duration: {missing}'
            status, rows = ('WARN' if missing else 'PASS'), len(frame)
        except Exception as exc:
            status, rows, detail = 'FAIL', 0, str(exc)
        audit.append({'year': 2023, 'round': round_no, 'source': 'jolpica_pit', 'status': status, 'rows': rows, 'detail': detail})
        print(f'  {status}: {rows} rows | {detail}', flush=True)
    frame = pd.DataFrame(audit)
    path = ROOT / 'audit_pit_repair.csv'
    frame.to_csv(path, index=False, encoding='utf-8-sig')
    print('SUMMARY:', frame['status'].value_counts().to_dict(), flush=True)
    print('Audit:', path, flush=True)
    return int((frame['status'] != 'PASS').any())


if __name__ == '__main__':
    raise SystemExit(main())
