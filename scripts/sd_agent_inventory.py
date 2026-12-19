"""Audit declared tool keys and skill files. This cannot mark an E2E as passed."""
import argparse
import ast
import csv
import hashlib
from pathlib import Path
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1] / "extensions/science-discovery/package/plugins/research"
PIN = "a9c6b3c404a31e07f565060b6f34fed5725d3d48"


def plugin_fields():
    tree = ast.parse((ROOT / "agent_tools.py").read_text(encoding="utf8"))
    specs = next(n.value for n in tree.body if isinstance(n, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == "SPECS" for t in n.targets))
    definitions = {target.id: node.value for node in tree.body if isinstance(node, ast.Assign)
                   for target in node.targets if isinstance(target, ast.Name)}

    def keys(node):
        # Resolve shared option groups without importing or executing the extension.
        if isinstance(node, ast.Name):
            return keys(definitions[node.id])
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "dict" and len(node.args) == 1 and not node.keywords):
            return keys(node.args[0])
        if not isinstance(node, ast.Dict):
            raise ValueError(f"Unsupported tool schema at line {node.lineno}")
        result = set()
        for key, value in zip(node.keys, node.values):
            if key is None:
                result.update(keys(value))
            else:
                result.add(ast.literal_eval(key))
        return result

    return {ast.literal_eval(k): keys(v.elts[1])
            for k, v in zip(specs.keys, specs.values)}


def upstream_fields(text):
    # The pinned TS uses an indented object for five tools and a one-line sixth.
    parts = re.split(r"(?m)^([ ]+)const \w+ = Type\.Object\(\{", text)
    result = {}
    for indent, chunk in zip(parts[1::2], parts[2::2]):
        name = re.search(r'(?m)^ +name: "(\w+)"', chunk)[1]
        keys = set(re.findall(r"(?m)^" + indent + r"  (\w+): ", chunk.split("\n" + indent + "});")[0]))
        if chunk.startswith("researchId:"):
            keys = {"researchId"}
        if not keys or name in result:
            raise ValueError(name)
        result[name] = keys
    if len(result) != 6:
        raise ValueError("Review new Evolve schema before comparing")
    return result


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def resource_inventory(upstream, package, output):
    """Compare companion files anywhere in the installed ZIP without extracting them."""
    matches = {}
    with zipfile.ZipFile(package) as archive:
        for item in archive.infolist():
            path = item.filename
            if item.is_dir() or "/offline/" in path:
                continue
            with archive.open(item) as stream:
                value = hashlib.file_digest(stream, "sha256").hexdigest()
            matches.setdefault(value, []).append(path)
    with output.open("x", newline="", encoding="utf-8-sig") as stream:
        write = csv.writer(stream).writerow
        write(["技能", "资源路径", "原版字节", "SHA256", "包内相同文件位置（不含离线依赖）", "说明"])
        for path in sorted(upstream.rglob("*")):
            if not path.is_file() or path.name == "SKILL.md":
                continue
            name, *parts = path.relative_to(upstream).parts
            value = digest(path)
            refs = matches.get(value, [])
            write([name, "/".join(parts), path.stat().st_size, value, " | ".join(refs),
                   "内容一致，调用待核实" if refs else "未发现相同副本，等价实现待验证"])
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--resources", type=Path, nargs=2, metavar=("PLUGIN_ZIP", "RESOURCE_CSV"),
                        help="compare skill resources in the candidate ZIP, excluding offline runtimes")
    args = parser.parse_args()
    git = ["git", "-C", str(args.upstream)]
    if (subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip() != PIN
            or subprocess.check_output(git + ["status", "--porcelain", "--", "skills", "packages/evolve/src/index.ts", "packages/workspace/src/workspace.ts"])):
        parser.error("Expected clean upstream skills and tool declarations at " + PIN)
    upstream = upstream_fields((args.upstream / "packages/evolve/src/index.ts").read_text(encoding="utf8"))
    plugin = plugin_fields()
    with args.output.open("x", newline="", encoding="utf-8-sig") as stream:
        write = csv.writer(stream).writerow
        write(["类别", "标识", "原版参数或 SHA256", "插件参数或 SHA256", "缺少的顶层字段", "静态比较", "行为验收"])
        for name, fields in upstream.items():
            present = plugin.get(name, set())
            write(["Evolve / Idea Tree", name, *(" ".join(sorted(v)) for v in (fields, present, fields - present)),
                   "已声明" if name in plugin else "缺失", "待验证"])
        workspace = (args.upstream / "packages/workspace/src/workspace.ts").read_text(encoding="utf8")
        # Host-provided tools and conditional registration need a separate runtime trace.
        for name in sorted(set(re.findall(r'\bname: "([a-z_]+)",', workspace))):
            write(["Workspace", name, "", "", "", "插件同名" if name in plugin else "需核对宿主或适配", "待验证"])
        for path in sorted((args.upstream / "skills").glob("*/SKILL.md")):
            name = path.parent.name
            orig, copy = digest(path), digest(ROOT / "resources/skills" / name / "SKILL.md")
            write(["Skill", name, orig, copy, "", ("相同" if orig == copy else "有差异") if copy else "缺失", "待验证"])
    if args.resources:
        resource_inventory(args.upstream / "skills", *args.resources)


if __name__ == "__main__":
    main()
