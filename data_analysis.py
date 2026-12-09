"""BEYOND THE MACHINE | Phase 3: SQL analysis, DPI and charts.
Run: python data_analysis.py
The warehouse is opened read-only. Outputs are regenerated under analysis/.
"""
import argparse
from pathlib import Path
from contextlib import closing
import sqlite3
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import seaborn as sns

WEIGHTS = {'qual_score': .25, 'race_score': .25, 'pace_score': .20,
           'stability_score': .15, 'gain_score': .15}
MIN_RACES = 5
DRY = ['SOFT', 'MEDIUM', 'HARD']


def teammate_pairs(df):
    """Use race-specific team membership; never pair a driver with themselves."""
    pairs = df.merge(df, on=['race_id', 'team_id'], suffixes=('', '_mate'))
    return pairs.loc[pairs.driver_id.ne(pairs.driver_id_mate)].copy()


def win_score(a, b):
    return np.where(a < b, 1., np.where(a == b, .5, 0.))


def robust_mad(s):
    return float(np.median(np.abs(s - np.median(s))))


def caution_laps(control, laps):
    """Conservative race-lap-number mask, not an exact green-flag detector."""
    limits = laps.groupby('race_id').lap_number.max().to_dict()
    rows = []
    for rid, g in control.sort_values('date').groupby('race_id'):
        blocked = set(); active = {}; maximum = int(limits[rid])
        for rec in g.itertuples():
            if pd.isna(rec.lap_number):
                continue
            n = int(rec.lap_number); msg = str(rec.message).upper()
            if msg in ('SAFETY CAR DEPLOYED', 'VIRTUAL SAFETY CAR DEPLOYED'):
                k = 'VSC' if msg.startswith('VIRTUAL') else 'SC'
                active.setdefault(k, n)
            elif msg in ('SAFETY CAR IN THIS LAP', 'VIRTUAL SAFETY CAR ENDING'):
                k = 'VSC' if msg.startswith('VIRTUAL') else 'SC'
                start = active.pop(k, n)
                blocked.update(range(start, n+2))
            elif rec.flag == 'RED' or msg == 'SESSION ABORTED':
                active.setdefault('RED', n)
                for k in ('SC', 'VSC'):
                    if k in active:
                        blocked.update(range(active.pop(k), n+2))
            elif msg == 'SESSION STARTED' and 'RED' in active:
                blocked.update(range(active.pop('RED'), n+2))
            if rec.flag in ('YELLOW', 'DOUBLE YELLOW'):
                blocked.update((n, n+1))
        for start in active.values():
            blocked.update(range(start, maximum+1))
        rows.extend((rid, n) for n in sorted(blocked) if 1 <= n <= maximum)
    return pd.DataFrame(rows, columns=['race_id', 'lap_number'])


class F1Analyzer:
    def __init__(self, database='database/f1_warehouse.db', output='analysis'):
        self.database = Path(database)
        self.output = Path(output)
        self.charts = self.output / 'charts'
        self.audit = []

    def load(self):
        if not self.database.is_file():
            raise FileNotFoundError(f'Run data_processor.py first: {self.database}')
        queries = {
            'race': 'SELECT * FROM v_driver_race',
            'qual': 'SELECT * FROM fact_qualifying',
            'lap': 'SELECT race_id, year, driver_id, team_id, lap_number, lap_duration, pace_candidate FROM fact_lap',
            'stint': 'SELECT race_id, year, driver_id, stint_number, lap_start, lap_end, compound, tyre_age_at_start FROM fact_stint',
            'pit': 'SELECT * FROM fact_pit',
            'control': 'SELECT race_id, date, lap_number, category, flag, message FROM fact_race_control',
        }
        with closing(sqlite3.connect(self.database.resolve().as_uri() + '?mode=ro', uri=True)) as con:
            if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Warehouse integrity check failed')
            return {k: pd.read_sql_query(v, con) for k,v in queries.items()}

    def clean_laps(self, t):
        l = t['lap'].copy(); s = t['stint'].copy(); p = t['pit']
        self.audit.append(('raw_laps', len(l)))
        l = l.loc[l.pace_candidate.eq(1)].copy()
        self.audit.append(('initial_pace_candidates', len(l)))
        # Expand stint intervals and demand an unambiguous tyre mapping.
        expanded = s.loc[s.lap_start.notna() & s.lap_end.notna()].copy()
        expanded['lap_number'] = expanded.apply(lambda x: list(range(int(x.lap_start), int(x.lap_end)+1)), axis=1)
        expanded = expanded.explode('lap_number').dropna(subset=['lap_number'])
        expanded['lap_number'] = expanded.lap_number.astype(int)
        keys = ['race_id','driver_id','lap_number']
        expanded = expanded.loc[~expanded.duplicated(keys, keep=False)]
        l = l.merge(expanded[keys+['stint_number','lap_start','lap_end','compound','tyre_age_at_start']], on=keys, how='inner', validate='one_to_one')
        l['tyre_age'] = l.tyre_age_at_start + l.lap_number - l.lap_start
        l = l.loc[l.compound.isin(DRY) & l.tyre_age.ge(0)].copy()
        self.audit.append(('dry_tyre_mapped_laps', len(l)))
        # Exclude pit entry/exit laps and last lap before a tyre change.
        pit_laps = p[keys].dropna().copy(); pit_laps['lap_number'] = pit_laps.lap_number.astype(int)
        next_laps = pit_laps.assign(lap_number=pit_laps.lap_number+1)
        changed = s.loc[s.stint_number.gt(1), ['race_id','driver_id','lap_start']].rename(columns={'lap_start':'lap_number'}).dropna()
        mask = pd.concat([pit_laps, next_laps, changed, changed.assign(lap_number=changed.lap_number-1)]).drop_duplicates().assign(exclude=True)
        l = l.merge(mask, on=keys, how='left', validate='one_to_one')
        l = l.loc[l.exclude.isna()].drop(columns='exclude')
        self.audit.append(('after_pit_filter', len(l)))
        blocked = caution_laps(t['control'], t['lap'])
        l = l.merge(blocked.assign(exclude=True), on=['race_id','lap_number'], how='left', validate='many_to_one')
        l = l.loc[l.exclude.isna()].drop(columns='exclude')
        self.audit.append(('after_caution_filter', len(l)))
        # Compare to same race/lap/compound field median; require >=3 cars.
        # Exclude DNS/DSQ from pace and filter anomalous laps using a wide 10% band.
        valid = t['race'].loc[t['race'].race_status.isin(['FINISHED','DNF']), ['race_id','driver_id']]
        l = l.merge(valid, on=['race_id','driver_id'], validate='many_to_one')
        group = l.groupby(['race_id','lap_number','compound']).lap_duration
        l['field_median'] = group.transform('median'); l['field_n'] = group.transform('size')
        l['field_gap_pct'] = 100*(l.lap_duration/l.field_median-1)
        l = l.loc[l.field_n.ge(3) & l.field_gap_pct.abs().le(10)].copy()
        self.audit.append(('analysis_laps', len(l)))
        return l

    def metrics(self, t, laps):
        race = t['race']; q = t['qual']
        base = race[['year','driver_id','driver_code']].drop_duplicates(['year','driver_id']).copy()
        keys=['year','driver_id']
        q = q.loc[q[['q1_seconds','q2_seconds','q3_seconds']].gt(0).any(axis=1)].copy()
        qp = teammate_pairs(q)
        qp['win'] = win_score(qp.position, qp.position_mate)
        rp = teammate_pairs(race.loc[race.race_status.eq('FINISHED')])
        rp['win'] = win_score(rp.position, rp.position_mate)
        # Compare same lap, same compound, tyre age difference <=5 laps.
        lp = laps.merge(laps, on=['race_id','team_id','lap_number','compound'], suffixes=('', '_mate'))
        lp = lp.loc[lp.driver_id.ne(lp.driver_id_mate) & (lp.tyre_age-lp.tyre_age_mate).abs().le(5)].copy()
        lp['gap'] = 200*(lp.lap_duration-lp.lap_duration_mate)/(lp.lap_duration+lp.lap_duration_mate)
        pace_race = lp.groupby(keys+['race_id']).gap.agg(['median','size']).reset_index()
        pace_race = pace_race.loc[pace_race['size'].ge(5)]
        # Stability: MAD of field-relative lap gaps per race; lower is better.
        stable_race = laps.groupby(keys+['race_id']).field_gap_pct.agg(mad=robust_mad, n='size').reset_index()
        stable_race = stable_race.loc[stable_race.n.ge(10)]
        frames = [
            qp.groupby(keys).win.agg(qual_win='mean',qual_n='size'),
            rp.groupby(keys).win.agg(race_win='mean',race_n='size'),
            pace_race.groupby(keys)['median'].agg(pace_gap_pct='median',pace_n='size'),
            stable_race.groupby(keys).mad.agg(stability_mad_pct='median',stability_n='size'),
            race.dropna(subset=['position_gain']).groupby(keys).position_gain.agg(mean_gain='mean',gain_n='size'),
            race.groupby(keys).points.agg(gp_points='sum',entries='size')]
        for frame in frames:
            base = base.merge(frame.reset_index(), on=keys, how='left', validate='one_to_one')
        counts=['qual_n','race_n','pace_n','stability_n','gain_n']
        base[counts] = base[counts].fillna(0).astype(int)
        base['eligible'] = base[counts].ge(MIN_RACES).all(axis=1)
        for name in WEIGHTS: base[name] = np.nan
        e = base.eligible
        base.loc[e,'qual_score'] = base.loc[e,'qual_win']*100
        base.loc[e,'race_score'] = base.loc[e,'race_win']*100
        for col, target, lower in [('pace_gap_pct','pace_score',True),('stability_mad_pct','stability_score',True),('mean_gain','gain_score',False)]:
            # Within-season rank score, tied values get average rank.
            base.loc[e,target] = base.loc[e].groupby('year')[col].transform(lambda v: 100*(v.rank(ascending=not lower, method='average')-1)/(len(v)-1) if len(v)>1 else pd.Series(50., index=v.index))
        base['dpi'] = sum(base[c]*w for c,w in WEIGHTS.items())
        base['dpi_equal'] = base[list(WEIGHTS)].mean(axis=1, skipna=False)
        base['dpi_rank'] = base.groupby('year').dpi.rank(ascending=False,method='min')
        base['equal_rank'] = base.groupby('year').dpi_equal.rank(ascending=False,method='min')
        base['gp_points_rank'] = base.groupby('year').gp_points.rank(ascending=False,method='min')
        return base.sort_values(['year','dpi_rank','driver_id']), lp, pace_race

    def strategy(self,t,laps):
        # Descriptive slope, not causal tyre degradation: fuel/traffic remain confounders.
        rows=[]
        for k,g in laps.groupby(['year','race_id','driver_id','team_id','stint_number','compound']):
            if len(g)>=5 and g.tyre_age.nunique()>=5:
                rows.append((*k,len(g),float(np.polyfit(g.tyre_age,g.lap_duration,1)[0])))
        tyre = pd.DataFrame(rows,columns=['year','race_id','driver_id','team_id','stint_number','compound','n_laps','slope_sec_per_lap'])
        p=t['pit'].copy()
        for c in ['lane_duration','stop_duration']:
            p[c]=pd.to_numeric(p[c],errors='coerce').where(lambda s:s.gt(0))
        pit=p.groupby(['year','team_id','source']).agg(stops=('driver_id','size'),lane_n=('lane_duration','count'),lane_median=('lane_duration','median'),stationary_n=('stop_duration','count'),stationary_median=('stop_duration','median')).reset_index()
        return tyre,pit

    def save(self, name, df):
        df.to_csv(self.output/f'{name}.csv', index=False, encoding='utf-8-sig')
        print(f'PASS {name}: {len(df)} rows',flush=True)

    def plot(self, name, draw):
        fig,ax=plt.subplots(figsize=(10,6))
        draw(ax); fig.tight_layout(); fig.savefig(self.charts/f'{name}.png',dpi=160); plt.close(fig)
        print(f'PASS chart {name}',flush=True)

    def visualize(self, scores, tyre, pit):
        sns.set_theme(style='whitegrid')
        y=int(scores.year.max()); s=scores.loc[scores.year.eq(y)&scores.eligible].copy()
        if not s.empty:
            def bars(ax):
                z=s.sort_values('dpi'); ax.barh(z.driver_code,z.dpi); ax.set(xlim=(0,100),xlabel='DPI (0–100)',title=f'{y} Driver Performance Index | eligible drivers')
            self.plot('dpi_ranking',bars)
            def compare(ax):
                ax.scatter(s.gp_points_rank,s.dpi_rank)
                for r in s.itertuples(): ax.annotate(r.driver_code,(r.gp_points_rank,r.dpi_rank),fontsize=8,xytext=(3,3),textcoords='offset points')
                ax.invert_xaxis();ax.invert_yaxis();ax.set(xlabel='Grand Prix points rank (excludes sprints)',ylabel='DPI rank',title=f'{y} Points vs DPI ranks')
            self.plot('points_vs_dpi',compare)
            self.plot('driver_metrics',lambda ax:sns.heatmap(s.set_index('driver_code')[list(WEIGHTS)].rename(columns=lambda c:c.replace('_score','')),vmin=0,vmax=100,cmap='viridis',ax=ax,cbar_kws={'label':'Score'}))
        z=tyre.loc[tyre.year.eq(y)]
        if not z.empty:
            def slopes(ax):
                sns.boxplot(data=z,x='compound',y='slope_sec_per_lap',order=DRY,showfliers=False,ax=ax);ax.axhline(0,color='gray',lw=1);ax.set(title=f'{y} Observed stint lap-time slopes (not causal degradation)',ylabel='Seconds per lap of tyre age',xlabel='Compound')
            self.plot('tyre_stint_slopes',slopes)
        z=pit.loc[pit.year.eq(y)&pit.source.eq('openf1')&pit.lane_median.notna()].sort_values('lane_median')
        if not z.empty:
            def stops(ax):
                ax.barh(z.team_id,z.lane_median);ax.set(xlabel='Median pit-lane duration (s)',title=f'{y} OpenF1 pit-lane duration by team');ax.invert_yaxis()
            self.plot('pit_lane_duration',stops)

    def run(self):
        self.output.mkdir(parents=True,exist_ok=True); self.charts.mkdir(exist_ok=True)
        t=self.load(); laps=self.clean_laps(t); scores,pairs,pace_race=self.metrics(t,laps); tyre,pit=self.strategy(t,laps)
        eligible=scores.loc[scores.eligible]
        if not eligible.dpi.between(0,100).all() or scores.loc[~scores.eligible,'dpi'].notna().any():
            raise ValueError('DPI range/eligibility validation failed')
        assert not scores.duplicated(['year','driver_id']).any()
        assert pairs.driver_id.ne(pairs.driver_id_mate).all()
        assert not laps.duplicated(['race_id','driver_id','lap_number']).any()
        for name,df in [('driver_dpi',scores),('analysis_laps',laps),('teammate_pace_by_race',pace_race),('tyre_stint_analysis',tyre),('pit_team_summary',pit),('analysis_audit',pd.DataFrame(self.audit,columns=['stage','rows']))]: self.save(name,df)
        self.visualize(scores,tyre,pit)
        for y,g in scores.groupby('year'): print(f'CHECK {y}: {int(g.eligible.sum())}/{len(g)} drivers eligible')
        print(f'ANALYSIS READY: {self.output}')
        return scores


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--database',default='database/f1_warehouse.db');parser.add_argument('--output',default='analysis')
    args=parser.parse_args();F1Analyzer(args.database,args.output).run()
