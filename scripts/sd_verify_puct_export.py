"""Check archived evidence without running model-generated code or changing CI status."""
import argparse
import ast
import csv
import hashlib
import io
import json
import math
from zipfile import ZipFile


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(archive):
    def read(name):
        return json.loads(archive.read(name))

    run = read('run-summary.json')
    meta = read('result/metadata.json')
    repeat = read('recheck.json')
    job = run['job']
    require(run['kind'] == 'program' and run['status'] == 'done' and not run['error'], 'unfinished')
    require(run['algorithm'] == job['method'] == 'puct', 'wrong engine')
    require(run['generation']['thinking'] == 'enabled' and
            run['generation']['thinkingEffort'] == 'low', 'unexpected proposal reasoning')
    require(job['provider'] == 'model' and job['calls'] == job['attempts'] == run['rounds'] == 16
            and run['workers'] == 4 and job['peakRequestBatch'] == 4, 'generation counts')
    require(job['runtimeVersion'] == run['probe']['runtimeVersion'] and
            job['runtimeChannel'] == run['probe']['runtimeChannel'] == 'host', 'MCP route')
    require(run['probe']['backend'] == repeat['backend'] and repeat['backend'] in {'bwrap','seatbelt'},
            'missing isolated replay')
    catalog = csv.reader(io.StringIO(archive.read('host-digest.csv').decode('utf-8-sig')))
    skill = next(row for row in catalog if row[0] == 'evolve-design')
    require(run['skill'] == skill[0] and skill[2] == 'True' and skill[3] == run['skillSha'],
            'missing design skill')
    require(meta['runId'] == job['id'] == repeat['runId'] and
            meta['version'] == job['version'] == repeat['version'], 'artifact identity')
    require(job['test'] == repeat['scores'] == meta['test'] and len(job['test']) == 2 and
            all(math.isfinite(x) for x in job['test']) and repeat['shards'] == meta['shards'],
            'held-out replay')
    require(meta['sha256'] == repeat['sha256'] and meta['sha256']['baseline.py'] == run['baselineSha']
            and meta['sha256']['evaluate.py'] == run['evaluatorSha'], 'changed evaluator or seed')
    for name, sha in meta['sha256'].items():
        require(hashlib.sha256(archive.read('result/' + name + '.txt')).hexdigest() == sha, name)
    selected = [n for n in run['candidateStats'] if n['index'] == job['winner']]
    require(len(selected) == 1 and selected[0]['sha'] == meta['sha256']['candidate.py'], 'winner mismatch')
    if job['runtimeVersion'] == '0.9.221':
        require(run['split'] == meta['split'] == dict(rolloutShards=6, gateShards=12, testShards=6, seed=0, shardRows=1) and len(meta['shards']) == 6,
                'tutorial shards')
        observed = read('scored/evolve-events.json')
        require(observed == meta['engineEvents'], 'persisted events')
        end, = [e['event'] for e in observed if e['event']['type'] == 'search_finished']
        require(end['bestNodeIndex'] == job['winner'] and
                end['status'] == job['searchStatus'] == meta['searchStatus'] == 'succeeded',
                'search status')
        expansion, = [e['event'] for e in observed if e['event']['type'] == 'expanded'
                      and e['event']['nodeIndex'] == job['winner']]
        require(expansion['codeHash'].removeprefix('sha256:') == selected[0]['sha'], 'event hash')
        score = read('scored/quality-scorecard.json')
        require(score['run_id'] == job['id'] and score['score'] == end.get('bestTestScore'),
                'upstream score')
        control = read('independent.json')
        require(control['source_sha256'] == selected[0]['sha'] and control['exact'] is True and
                control['freshProcess'] and control['shuffled'] and control['samples'] == 28,
                'additional out-of-process test')
    events = read('tools.json')
    calls = {e['tool_call_id']: e['name'] for e in events if e.get('event') == 'chat.tool_call'
             and json.loads(e['arguments']) == {}}
    results = {e['name']: e['result'] for e in events if e.get('event') == 'chat.tool_result'
               and calls.get(e['tool_call_id']) == e['name']}
    require(set(results) == {'get_evolve_budget', 'get_evolve_run'}, 'tool results')
    lookup, budget = results['get_evolve_run'], results['get_evolve_budget']
    require(lookup['runId'] == run['id'] and lookup['jobId'] == job['id'] and
            lookup['status'] == 'done' and lookup['version'] == job['version'] and
            lookup['modelCalls'] == job['calls'] and lookup['evaluated'] == 16 and
            [lookup['holdout'][k] for k in ('baseline','winner')] == job['test'], 'run lookup')
    require(budget['perCallCeiling']['puct'] == 96000 and budget['thinking']['effort'] == 'low',
            'budget lookup')
    code = ast.parse(archive.read('result/candidate.py.txt'))
    require({'compress','decompress'} <= {fn.name for fn in code.body if isinstance(fn, ast.FunctionDef)},
            'codec entry points')
    for node in ast.walk(code):
        names = ([i.name for i in node.names] if isinstance(node, ast.Import)
                 else [node.module or ''] if isinstance(node, ast.ImportFrom) else [])
        require(not any(m.split('.')[0] in {'zlib','bz2','lzma'} for m in names), 'forbidden import')
    return {'scope': 'export consistency only', 'run': job['id'], 'version': job['version'],
            'winner': job['winner'], 'scores': job['test'], 'host_skill_current': skill[3] == skill[4]}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive')
    with ZipFile(parser.parse_args().archive) as z:
        print(json.dumps(verify(z), ensure_ascii=False))
