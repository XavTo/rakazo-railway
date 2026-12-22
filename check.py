"""Validate the public candidate without touching live Railway resources."""
import json,re
from pathlib import Path
raw=Path('template.json').read_text()
cfg=json.loads(raw)
services={s['name']:s for s in cfg['services'].values()}
assert set(services)=={'Web','API','Worker','Postgres'}
assert len(cfg['buckets'])==1
assert all(re.search(r'@sha256:[0-9a-f]{64}$',x['source']['image']) for x in services.values())
assert len({services[k]['source']['image'] for k in ('Web','API','Worker')})==1
assert [k for k,s in services.items() if s.get('networking',{}).get('serviceDomains')]==['Web']
assert len(services['Postgres']['volumeMounts'])==1
assert raw.count('secret(64,')==6
for k,s in services.items():
 for n,v in s['variables'].items():
  assert v['description'] and (v.get('defaultValue') or n=='OWNER_EMAIL'), n
  assert not re.search(r'[a-fA-F0-9]{32,}|@example|up\.railway\.app|ghp_|-----BEGIN',v.get('defaultValue','')),n
 if k in ['API','Worker']:
  for n,x in dict(SIGNUPS_ENABLED='false',SANDBOX_PROVIDER='none',HOME_STORAGE_INCREMENTAL='false',CONTENT_ENCRYPTION='on').items():
   assert s['variables'][n]['defaultValue']==x
assert 'DATABASE_MIGRATION_URL' not in services['Worker']['variables']
print('Validated',sum(len(s['variables']) for s in services.values()),'entries and six generators')
