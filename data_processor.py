"""BEYOND THE MACHINE | Phase 2: offline ETL and SQLite warehouse.
Run: python data_processor.py
Inputs: data/raw/{year}/round_NN/*.csv. Never modifies raw files.
"""
import argparse
from pathlib import Path
import sqlite3
from contextlib import closing
import time
import pandas as pd

YEARS = {2023: 22, 2024: 24, 2025: 24}
SOURCES = {
    'jolpica_results': 'fact_race_result',
    'jolpica_qualifying': 'fact_qualifying',
    'openf1_laps': 'fact_lap',
    'openf1_stints': 'fact_stint',
    'openf1_weather': 'fact_weather',
    'openf1_race_control': 'fact_race_control',
    'openf1_drivers': 'race_driver_metadata',
    'official_results': 'official_result',
    'driver_join_check': 'source_join_audit',
}


def time_seconds(value):
    """Convert qualifying M:SS.sss to seconds; absent times remain null."""
    if pd.isna(value):
        return None
    try:
        parts = str(value).split(':')
        return sum(float(p) * 60 ** i for i, p in enumerate(reversed(parts)))
    except ValueError:
        return None


class WarehouseBuilder:
    def __init__(self, raw, output):
        self.raw = Path(raw)
        self.output = Path(output)
        self.frames = {}
        self.audit = []

    def add(self, table, frame):
        self.frames.setdefault(table, []).append(frame)

    def read(self, path, year, rnd, race_id):
        df = pd.read_csv(path)
        before = len(df)
        df = df.drop_duplicates().copy()
        df['year'], df['round'], df['race_id'] = year, rnd, race_id
        self.audit.append({'year': year, 'round': rnd, 'file': path.name,
                           'rows_read': before, 'duplicates_removed': before-len(df),
                           'rows_loaded': len(df)})
        return df

    def extract(self):
        for year, n in YEARS.items():
            calendar = pd.read_csv(self.raw / str(year) / 'jolpica_calendar.csv')
            if set(calendar['round']) != set(range(1, n+1)):
                raise ValueError(f'Unexpected calendar: {year}')
            for rnd in range(1, n+1):
                race_id = f'{year}-{rnd:02d}'
                folder = self.raw / str(year) / f'round_{rnd:02d}'
                session = self.read(folder/'openf1_sessions.csv', year, rnd, race_id)
                if len(session) != 1 or session['is_cancelled'].astype(str).str.lower().eq('true').any():
                    raise ValueError(f'Invalid race session: {race_id}')
                session['race_name'] = calendar.loc[calendar['round'].eq(rnd), 'raceName'].iloc[0]
                self.add('dim_race', session)
                for src, table in SOURCES.items():
                    df = self.read(folder/f'{src}.csv', year, rnd, race_id)
                    if src == 'official_results':
                        df = df.rename(columns={'No.':'driver_number','Pts.':'official_points'})
                    if 'session_key' in df and not df.session_key.eq(session.session_key.iloc[0]).all():
                        raise ValueError(f'Session mismatch: {race_id} {src}')
                    self.add(table, df)
                # Prefer OpenF1; only use Jolpica when OpenF1 is absent.
                pit_path = folder/'openf1_pit.csv'
                source = 'openf1' if pit_path.exists() else 'jolpica'
                if source == 'jolpica':
                    pit_path = folder/'jolpica_pit.csv'
                pit = self.read(pit_path, year, rnd, race_id)
                pit['source'] = source
                # Keep total lane time and stationary time separate.
                for c in ['lane_duration','stop_duration']:
                    pit[c] = pd.to_numeric(pit[c], errors='coerce')
                self.add('fact_pit', pit)
                print(f'PASS read {race_id}', flush=True)
        return {k: pd.concat(v, ignore_index=True, sort=False) for k,v in self.frames.items()}

    def transform(self, t):
        r, q = t['fact_race_result'], t['fact_qualifying']
        for c in ['grid','position','points','laps']:
            r[c] = pd.to_numeric(r[c], errors='raise')
        r['race_status'] = r['status'].map(lambda s: 'DNS' if s in ['Did not start','Withdrew'] else ('DSQ' if s=='Disqualified' else ('FINISHED' if s in ['Finished','Lapped'] else 'DNF')))
        # Exclude DNS, DSQ, DNF and unknown/pit-lane grid (0) from this metric.
        r['position_gain'] = (r['grid']-r['position']).where(r.race_status.eq('FINISHED') & r.grid.gt(0))
        official = t['official_result'][['race_id','driver_number','official_points']]
        r = r.merge(official, on=['race_id','driver_number'], how='left', validate='one_to_one')
        r['official_points_match'] = (r['points']==r['official_points']).where(r.official_points.notna())
        t['fact_race_result'] = r
        for c in ['Q1','Q2','Q3']:
            q[c.lower()+'_seconds'] = q[c].map(time_seconds)
        # IDs rather than car numbers identify drivers across seasons.
        ids = r[['race_id','driver_number','driver_id','team_id']]
        t['dim_driver'] = r[['driver_id','driver_code']].drop_duplicates('driver_id').reset_index(drop=True)
        t['dim_team'] = r[['team_id']].drop_duplicates().reset_index(drop=True)
        for name in ['fact_lap','fact_stint','fact_pit','race_driver_metadata']:
            df = t[name].drop(columns=['driver_id','team_id'], errors='ignore')
            t[name] = df.merge(ids, on=['race_id','driver_number'], how='left', validate='many_to_one')
        lap = t['fact_lap']
        lap['lap_duration'] = pd.to_numeric(lap.lap_duration, errors='coerce')
        lap['has_valid_time'] = lap.lap_duration.gt(0)
        # Candidate flag, not final clean-air/green-flag lap selection.
        lap['pace_candidate'] = lap.has_valid_time & lap.lap_number.gt(1) & ~lap.is_pit_out_lap.astype(str).str.lower().eq('true')
        return t

    def load(self, t):
        self.output.mkdir(parents=True, exist_ok=True)
        processed = self.output/'processed'; processed.mkdir(exist_ok=True)
        database = self.output/'f1_warehouse.db'; tmp = self.output/'f1_warehouse.tmp.db'
        if tmp.exists(): tmp.unlink()
        keys = {'dim_race':['race_id'],'dim_driver':['driver_id'],'dim_team':['team_id'],
                'fact_race_result':['race_id','driver_number'],'fact_qualifying':['race_id','driver_number'],
                'fact_lap':['race_id','driver_number','lap_number'], 'fact_stint':['race_id','driver_number','stint_number']}
        try:
            # sqlite3 connection context manager commits/rolls back, but does not close.
            # Explicitly close before renaming the file (required on Windows).
            with closing(sqlite3.connect(tmp)) as con, con:
                for name, df in t.items():
                    df.to_sql(name, con, index=False, if_exists='replace')
                    if name in keys:
                        cols = keys[name]
                        if df[cols].isna().any().any() or df.duplicated(cols).any():
                            raise ValueError(f'Invalid logical key: {name}')
                        con.execute(f'CREATE UNIQUE INDEX ix_{name}_key ON {name} ({", ".join(cols)})')
                    if 'race_id' in df and name not in keys:
                        con.execute(f'CREATE INDEX ix_{name}_race ON {name} (race_id)')
                # Validate logical relationships with SQL (not declared FK constraints).
                for name, df in t.items():
                    if 'race_id' in df and name != 'dim_race':
                        orphan = con.execute(f'SELECT COUNT(*) FROM {name} x LEFT JOIN dim_race r ON x.race_id=r.race_id WHERE r.race_id IS NULL').fetchone()[0]
                        if orphan: raise ValueError(f'Orphan race: {name} {orphan}')
                for name in ['fact_lap','fact_stint','fact_pit','race_driver_metadata']:
                    n = con.execute(f'SELECT COUNT(*) FROM {name} WHERE driver_id IS NULL').fetchone()[0]
                    print(f'CHECK {name} unmatched driver: {n}')
                    if n: raise ValueError(f'Unmatched driver: {name}')
                con.execute('CREATE VIEW v_driver_race AS SELECT r.*, d.race_name, q.position AS qualifying_position FROM fact_race_result r JOIN dim_race d USING(race_id) LEFT JOIN fact_qualifying q ON q.race_id=r.race_id AND q.driver_number=r.driver_number')
                if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise ValueError('SQLite integrity check failed')
                con.commit()
            # Allow short-lived locks from sync software or virus scanners to clear.
            for attempt in range(5):
                try:
                    tmp.replace(database)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.5 * (attempt + 1))
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError as exc:
                # Do not hide the original exception if cleanup also fails.
                print(f'WARN temporary database cleanup: {exc}')
        for name, df in t.items():
            df.to_csv(processed/f'{name}.csv', index=False, encoding='utf-8-sig')
            print(f'PASS {name}: {len(df)} rows')
        pd.DataFrame(self.audit).to_csv(self.output/'etl_audit.csv', index=False, encoding='utf-8-sig')
        print(f'WAREHOUSE READY: {database}')

    def run(self):
        self.load(self.transform(self.extract()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--raw', default='data/raw')
    parser.add_argument('--output', default='database')
    args = parser.parse_args()
    WarehouseBuilder(args.raw, args.output).run()
