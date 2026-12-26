import json, statistics, random
from pathlib import Path
rows = [json.loads(s) for s in Path('observations.jsonl').read_text().splitlines()]
rng = random.Random(5)
sizes=[3,10,30,60]
assert [(r['block'],r['tools']) for r in rows] == [(b,n) for b in range(3) for n in rng.sample(sizes,4)]
assert len({r['model'] for r in rows})==1
for row in rows:
    u=row['usage']
    assert u['prompt_tokens']==u['prompt_cache_hit_tokens']+u['prompt_cache_miss_tokens']
    assert row['elapsed_s']>0 and type(row['correct'])==bool
    row['usd_low']=(u['prompt_cache_hit_tokens']*.003+u['prompt_cache_miss_tokens']*.15+u['completion_tokens']*.6)/1e6
for n in sizes:
    group=[r for r in rows if r['tools']==n]
    print(n,[r['usage'] for r in group],sum(r['correct'] for r in group),statistics.median(r['elapsed_s'] for r in group),sum(r['usd_low'] for r in group))
print(rows[0]['model'],sum(r['usd_low'] for r in rows))
import csv
with open('summary.csv','w',newline='') as out:
    writer=csv.writer(out,lineterminator='\n')
    writer.writerow(['tools','requests','correct','prompt_each','hits_total','misses_total','output_total','median_seconds','estimated_usd_total'])
    for n in sizes:
        g=[r for r in rows if r['tools']==n]
        assert len({r['usage']['prompt_tokens'] for r in g})==1
        counts=[sum(r['usage'][k] for r in g) for k in ('prompt_cache_hit_tokens','prompt_cache_miss_tokens','completion_tokens')]
        writer.writerow([n,len(g),sum(r['correct'] for r in g),g[0]['usage']['prompt_tokens'],*counts,round(statistics.median(r['elapsed_s'] for r in g),4),f"{sum(r['usd_low'] for r in g):.9f}"])
