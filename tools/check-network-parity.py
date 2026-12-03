"""Ensure every reference RPC has an explicit disposition, not prove equivalence."""
import collections,csv,json,pathlib
root=pathlib.Path(__file__).resolve().parents[1];module=root/'modules/network-forensics'
data=json.loads((module/'ui/rpc-parity.json').read_text('utf-8'))
items=data['items'];assert len(items)==116
assert len({r['rpc'] for r in items})==116
reference=root.parent/'sniffmaster-review-20261008'/'RPC接口清单.csv'
if reference.is_file():
    with reference.open(encoding='utf-8-sig',newline='') as f:
        source=list(csv.reader(f))
    assert {row[0] for row in source[1:]}=={r['rpc'] for r in items},'Reference RPC names differ'
    print('PASS exact RPC names match the extracted reference inventory.')
allowed={'已接入（有边界）','部分接入','未接入','按需求排除','保留设计差异'}
for row in items:
    assert row['status'] in allowed and row['feature'] and row['verification'] and row['difference'],row
    if row['status'] not in ('未接入','按需求排除'):assert row['implementation'],row['rpc']
    for file in row['implementation']:assert (module/file).is_file(),file
with (root/'docs/SniffMaster逐项迁移核对.csv').open(encoding='utf-8-sig',newline='') as f:csv_rows=list(csv.DictReader(f))
assert [(r['rpc'],r['status']) for r in csv_rows]==[(r['rpc'],r['status']) for r in items]
print('PASS 116 unique RPCs explicitly mapped; files exist; documentation/UI statuses agree.')
print(dict(collections.Counter(r['status'] for r in items)))
