"""修正の件数の数え方(サーバーから切り出した純粋な関数。meta.json の "edits" に使う)

保存する音符と、モデルの出力(model.npz の notes・cand)を比べて数える。画面の操作の記録には頼らない。
音符の id: モデルの音は m<番号>(model.npz の notes の行)、見落としの候補は c<番号>(cand の行)、
人が足した音は u<番号>、楽譜の提案で足した音は s<番号>。
既存の MIDI を出発点にしたプロジェクト(start.py)では、比べる相手は出発点の音(i<番号>、ずれの補正の後)で、
候補はモデルの音符(m<番号>)と見落としの候補(c<番号>)のうち出発点の音と重ならないもの(cand_ids で渡す)。
"""

# 移動・長さの変更とみなす差(秒)。ベロシティは数えない
# (保存する値は float なので、数値の丸めだけの差を修正と数えないための余裕)
MOVE_TOL = 0.001      # 発音時刻がこれより動いたら「移動」
LENGTH_TOL = 0.001    # 長さ(離鍵 - 発音)がこれより変わったら「長さの変更」


def _index(id_, prefix):
    """'m12' -> 12(prefix が違う・数字でなければ None)"""
    if isinstance(id_, str) and id_.startswith(prefix) and id_[len(prefix):].isdigit():
        return int(id_[len(prefix):])
    return None


def count_edits(notes, candidates, model_notes, model_cands, judgments=None, onset_checks=None,
                base_prefix='m', cand_ids=None):
    """修正の件数。
    notes: 保存する音符(dict: id, on, off, pitch, edited, refined, weak ...)
    candidates: 保存時に残っている未確認の候補
    model_notes, model_cands: model.npz の notes・cand(行が [発音, 離鍵, 音高, ベロシティ])
    judgments: 違いごとの判定(project.json の judgments: キー -> {status, kind, ...})
    onset_checks: T10 の発音時刻の確認の記録(なければ 0 件)
    base_prefix: 比べる相手の音の id の頭文字(モデルの出力なら 'm'、出発点の MIDI なら 'i')
    cand_ids: 示した候補の id(省略時は model_cands の行の c<番号>)
    戻り値は JSON にそのまま書ける dict"""
    saved_ids = {n['id'] for n in notes}
    remain_ids = {c['id'] for c in candidates}
    kept_model = set()
    moved = pitch = length = 0
    for n in notes:
        k = _index(n['id'], base_prefix)
        if k is None or k >= len(model_notes):
            continue
        kept_model.add(k)
        on, off, p = float(model_notes[k][0]), float(model_notes[k][1]), int(model_notes[k][2])
        if abs(n['on'] - on) > MOVE_TOL:
            moved += 1
        if int(n['pitch']) != p:
            pitch += 1
        if abs((n['off'] - n['on']) - (off - on)) > LENGTH_TOL:
            length += 1
    offered = set(cand_ids) if cand_ids is not None else {f'c{i}' for i in range(len(model_cands))}
    accepted = sum(1 for n in notes if n['id'] in offered)
    rejected = sum(1 for i in offered if i not in saved_ids and i not in remain_ids)
    added = sum(1 for n in notes if _index(n['id'], base_prefix) is None and n['id'] not in offered)
    by_judgment = {}
    for j in (judgments or {}).values():
        kind, status = j.get('kind') or '不明', j.get('status') or '不明'
        by_judgment.setdefault(kind, {})
        by_judgment[kind][status] = by_judgment[kind].get(status, 0) + 1
    edited = [n for n in notes if n.get('edited')]
    return dict(
        notes=len(notes),
        added=added,
        deleted=len(model_notes) - len(kept_model),
        moved=moved, pitch_changed=pitch, length_changed=length,
        accepted_candidates=accepted, rejected_candidates=rejected,
        remaining_candidates=len(candidates),
        refined=sum(1 for n in edited if n.get('refined') and not n.get('weak')),
        no_evidence=sum(1 for n in notes if n.get('weak')),
        merged=sum(1 for n in notes if n.get('merged')),   # 割れた音をつないだ音(T22)
        judgments=by_judgment,
        judgment_total=sum(sum(v.values()) for v in by_judgment.values()),
        onset_checks=len(onset_checks or []),
    )
