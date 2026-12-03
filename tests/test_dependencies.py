"""パッケージ間の依存の向きを検査する

将来リポジトリを分けられるように、依存は次の向きだけに限る。
  music_io             -> (なし)
  alignment            -> music_io(楽譜と演奏の対応付け。採譜と演奏分析の共通の土台)
  piano_transcribe     -> music_io, alignment
  score_analysis       -> music_io
  performance_analysis -> music_io, score_analysis, alignment
scripts/ の下のフォルダも、対応するパッケージと同じ規則に従う。

例外(EXCEPTIONS): 採譜 GUI の楽譜分析の帯(T36、piano_transcribe/annotator/analysis.py)だけは score_analysis を使う。
関数の中で読み込む任意の依存。使うのは「自動(auto)と専門家の注釈(expert)をその場で求める」ところだけで、
TSV の読み書きは music_io/analysis_tsv.py(T38)。score_analysis がなければ、その 2 つの推定が選べなくなるだけ。
この例外は T40(帯を読むだけにする)でなくす。
"""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
OURS = {'music_io', 'alignment', 'piano_transcribe', 'score_analysis', 'performance_analysis'}
ALLOWED = {
    'music_io': set(),
    'alignment': {'music_io'},
    'piano_transcribe': {'music_io', 'alignment'},
    'score_analysis': {'music_io'},
    'performance_analysis': {'music_io', 'score_analysis', 'alignment'},
}
SCRIPT_DIRS = {'transcribe': 'piano_transcribe', 'score': 'score_analysis', 'performance': 'performance_analysis'}
EXCEPTIONS = {'src/piano_transcribe/annotator/analysis.py': {'score_analysis'}}


def imported_packages(path):
    tree = ast.parse(path.read_text(encoding='utf-8'))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split('.')[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split('.')[0])
    return names & OURS


def check(files, pkg):
    bad = []
    for f in files:
        extra = imported_packages(f) - ALLOWED[pkg] - {pkg} - EXCEPTIONS.get(f.relative_to(ROOT).as_posix(), set())
        if extra:
            bad.append(f'{f.relative_to(ROOT)} -> {sorted(extra)}')
    return bad


def test_packages():
    bad = []
    for pkg in ALLOWED:
        bad += check((ROOT / 'src' / pkg).rglob('*.py'), pkg)
    assert not bad, '依存の向きの違反:\n' + '\n'.join(bad)


def test_scripts():
    bad = []
    for d, pkg in SCRIPT_DIRS.items():
        bad += check((ROOT / 'scripts' / d).rglob('*.py'), pkg)
    assert not bad, '依存の向きの違反:\n' + '\n'.join(bad)
