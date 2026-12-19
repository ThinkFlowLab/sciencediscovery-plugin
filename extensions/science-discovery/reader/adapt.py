"""Fit upstream chart components to a narrow reader. Only edits the build copy."""
from pathlib import Path
import sys
root=Path(sys.argv[1])/"src/views/evolve"

def change(file,edits):
    p=root/(file+".tsx")
    s=p.read_text()
    for a,b in edits:
        if a not in s:raise ValueError((file,a))
        s=s.replace(a,b)
    p.write_text(s)

change('EvolveTree',[
    ('const ROW = 200;', 'const ROW = 138;'),
    ('height: PAD * 2 + RADIUS * 2 + maxDepth * ROW,','width: PAD * 2 + RADIUS * 2 + maxDepth * ROW,'),
    ('width: PAD * 2 + RADIUS * 2 + (columns - 1) * COLUMN,','height: PAD * 2 + RADIUS * 2 + (columns - 1) * COLUMN,'),
    ('x1 = x(from.x);','x1 = y(from.depth) + RADIUS;'),
    ('y1 = y(from.depth) + RADIUS;','y1 = x(from.x);'),
    ('x2 = x(to.x);','x2 = y(to.depth) - RADIUS - 2;'),
    ('y2 = y(to.depth) - RADIUS - 2;','y2 = x(to.x);'),
    ('const cx = x(node.x);','const cx = y(node.depth);'),
    ('const cy = y(node.depth);','const cy = x(node.x);'),
    ('#{candidate.nodeIndex}', '#{candidate.displayIndex ?? candidate.nodeIndex+1}'),
])
change('ScoreChart',[
    ('import { useState }', 'import { tick } from "../../scoreScale.js";\nimport { useState }'),
    ('const bounds = boundsOf(series, view);', """const bounds = {...boundsOf(series, view), ...view.scale};
  const label = (score: number) => tick(score, bounds.max - bounds.min);"""),
    ('left: 56,', 'left: 78,'),
    ('const ticks = Array.from({ length: 5 }, (_unused, at) =>\n    Math.round((bounds.maxIndex * at) / 4));',
     """const ticks = Array.from(new Set(Array.from({ length: 5 }, (_unused, at) =>
    Math.round((bounds.maxIndex * at) / 4)))).filter(i => i < view.candidates.length);"""),
    ('{ruleLabel(view.baselineScore)}', """{Math.abs(y(view.baselineScore) - floor) > 16 &&
             y(view.baselineScore) - PAD.top > 16 &&
             (bestScore === null || Math.abs(y(view.baselineScore) - y(bestScore)) > 16)
              ? label(view.baselineScore) : null}"""),
    ('{ruleLabel(bestScore)}', '{y(bestScore) - PAD.top > 16 && floor - y(bestScore) > 16 ? label(bestScore) : null}'),
    ('y={floor + 3.5}>0</text>', 'y={floor + 3.5}>{label(bounds.min)}</text>'),
    ('{axisLabel(bounds.max, bounds.max - bounds.min)}', '{label(bounds.max)}'),
    ('y={y(view.baselineScore) + 16}', 'y={y(view.baselineScore) + (floor - y(view.baselineScore) < 19 ? -10 : 16)}'),
    ('<span className="evolve-key is-test">{TEXT.evolve.chart.test}</span>',
     '{view.bestTestScore !== undefined && <span className="evolve-key is-test">{TEXT.evolve.chart.test}</span>}'),
    ('TEXT.evolve.chart.significant', '(view.program ? "复评得分" : TEXT.evolve.chart.significant)'),

    ('TEXT.evolve.detail.nodeTitle(hoverPoint.index)', 'view.candidates[hoverPoint.index]?.displayIndex == null ? TEXT.evolve.detail.nodeTitle(hoverPoint.index) : "#" + view.candidates[hoverPoint.index].displayIndex'),
    ('const HEIGHT = 280;', 'const HEIGHT = 218;'),
    ('>\n            {index}\n','>\n            {view.candidates[index]?.displayIndex ?? index+1}\n'),
    ('#${point.index}', '#${view.candidates[point.index]?.displayIndex ?? point.index+1}'),
    ('#${bestNode.nodeIndex}', '#${view.candidates[bestNode.nodeIndex]?.displayIndex ?? bestNode.nodeIndex+1}'),
    ('#${index}', '#${view.candidates[index]?.displayIndex ?? index+1}'),
])

for component in ("EvolveTree", "EvolveNodeList", "ScoreChart"):
    path = root / (component + ".tsx")
    path.write_text(path.read_text().replace("../../text.js", "../../chartText.js"))

change("EvolveNodeList", [
    ("TEXT.evolve.detail.nodeTitle(candidate.nodeIndex)", "candidate.displayIndex == null ? TEXT.evolve.detail.nodeTitle(candidate.nodeIndex) : candidate.displayIndex === 0 ? '基线' : '候选 #' + candidate.displayIndex"),
])
model = root.parent.parent / "evolve/model.ts"
source = model.read_text()
assert "value.toFixed(4)" in source
model.write_text(source.replace("value.toFixed(4)", "(value<1 && value>0.99999 ? '1−'+(1-value).toExponential(1) : String(+value.toPrecision(7)))", 1))

# Use SD's full layout in a modal. No remote downloads, state server or
# separate fullscreen controller inside the WorkSwarm extension iframe.
viewer = root.parent/"StructureViewer.tsx"
source = viewer.read_text()
needle = "const spec = DefaultPluginUISpec();"
assert source.count(needle) == 1
# The unitcell preset can include coincident symmetry copies. Its raw
# elementCount is not the number of distinct atoms in a unit cell.
assert source.count("TEXT.molstar.atoms(atoms)") == 1
source = source.replace("TEXT.molstar.atoms(atoms)",
                        'crystal ? `晶胞展开 ${atoms} 个位置（可重合）` : TEXT.molstar.atoms(atoms)')
viewer.write_text('import { PluginConfig } from "molstar/lib/mol-plugin/config.js";\n' +
    source.replace(needle, needle + """
        spec.components = { ...spec.components, remoteState: "none", disableDragOverlay: true,
          controls: { ...spec.components?.controls, left: "none" } };
        spec.config = [...(spec.config ?? []), [PluginConfig.Viewport.ShowExpand, false]];
    """))

# Upstream's panel fetches sources over its own HTTP API. The extension already
# receives the parent and child together in the signed replay for this run.
path = root/"CandidateInspector.tsx"
raw = path.read_text()
start = raw.index("  useEffect(() => {\n    const own = candidate.codeHash;")
stop = raw.index("  // A new selection", start)
path.write_text(raw[:start] + raw[stop:])
change("CandidateInspector", [
    ('from "../../text.js"', 'from "../../chartText.js"'),
    ('import type { ApiClient } from "../../api/client.js";', ''),
    ('import { getEvolveCandidate } from "../../api/evolve.js";', ''),
    ('  client: ApiClient;', '  sources: Sources;'),
    ('  client,', '  sources,'),
    ('  parent?: EvolveCandidateView;', ''),
    ('  parent,\n  runId,', ''),
    ('  runId: string;', ''),
    ('  const [sources, setSources] = useState<Sources>("loading");', ''),
    ('TEXT.evolve.detail.nodeTitle(candidate.nodeIndex)', 'candidate.nodeIndex === 0 ? "基线" : "候选 #" + candidate.nodeIndex'),
])
