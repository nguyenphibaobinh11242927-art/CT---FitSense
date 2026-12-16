"""Các thao tác lịch tập độc lập với AI và giao diện."""
import re
from copy import deepcopy
from src.exercise_library import (
    EQUIPMENT,
    FALLBACK_PAIN_MUSCLES,
    INJURIES,
    LEVELS,
    MUSCLES,
    PAIN_REGION_LABELS,
    TIMED_EXERCISE_IDS,
    resolve_exercise,
)
from src.adaptive_weekly_plan import DAYS as DEFAULT_DAYS


class ActionError(ValueError):
    pass


def validate_schedule(schedule):
    if not isinstance(schedule, list) or len(schedule) != 7 or any(
        not isinstance(d, dict) or not isinstance(d.get('exercises'), list)
        or any(not isinstance(e, dict) for e in d['exercises']) for d in schedule
    ) or [d.get('day') for d in schedule] != DEFAULT_DAYS:
        raise ActionError('Lịch tuần không hợp lệ.')


def _completed(day):
    return day.get('is_completed') or day.get('workout_status') in {'completed', 'in_progress'}


def _day(schedule, name):
    for day in schedule:
        if day['day'] == name:
            return day
    raise ActionError('Ngày tập không hợp lệ.')


_CROSS_REGION_PREFERRED_MUSCLES = frozenset({'core', 'glutes', 'calves', 'biceps', 'quads'})


def _parse_level_index(level_or_diff):
    if not isinstance(level_or_diff, str):
        return None
    head = level_or_diff.strip().partition(' ')[0]
    return LEVELS.index(head) if head in LEVELS else None


def _select_safe_replacement(original, catalog, limits, equipment, exclude_ids=(), pain_muscles=(), max_difficulty=None):
    primary, secondary = set(original['primary_muscles']), set(original['secondary_muscles'])
    excluded = set(exclude_ids)
    pain_set = set(pain_muscles)
    orig_level = LEVELS.index(original['difficulty'])
    max_level = _parse_level_index(max_difficulty)
    cap_level = min(orig_level, max_level) if max_level is not None else orig_level
    tier1, tier2_cap, tier3_cap, tier2_over, tier3_over = [], [], [], [], []
    for candidate in catalog:
        if (candidate['id'] == original['id'] or candidate['id'] in excluded
                or limits.intersection(candidate['avoid_if'])
                or not set(candidate['equipment']).issubset(equipment)
                or pain_set.intersection(candidate['primary_muscles'] + candidate['secondary_muscles'])):
            continue
        cp, cs = set(candidate['primary_muscles']), set(candidate['secondary_muscles'])
        cand_level = LEVELS.index(candidate['difficulty'])
        score = 4 * len(primary & cp) + 2 * len(primary & cs) + len(secondary & cp) + len(secondary & cs)
        if primary & cp and cand_level <= cap_level:
            tier1.append((candidate['id'] not in original['alternatives'], -score, candidate['id'], candidate))
        elif (primary | secondary) & (cp | cs):
            row = (cand_level, bool(pain_set & cs), -score, candidate['id'], candidate)
            (tier2_cap if cand_level <= cap_level else tier2_over).append(row)
        else:
            row = (
                bool(pain_set & cs),
                cand_level,
                0 if cp & _CROSS_REGION_PREFERRED_MUSCLES else 1,
                len(candidate['equipment']),
                candidate['id'],
                candidate,
            )
            (tier3_cap if (max_level is None or cand_level <= max_level) else tier3_over).append(row)
    if tier1:
        return min(tier1, key=lambda row: row[:3])[-1], 'same_muscle'
    if tier2_cap:
        return min(tier2_cap, key=lambda row: row[:4])[-1], 'secondary_muscle'
    if tier3_cap:
        return min(tier3_cap, key=lambda row: row[:5])[-1], 'cross_region'
    if tier2_over:
        return min(tier2_over, key=lambda row: row[:4])[-1], 'secondary_muscle'
    if tier3_over:
        return min(tier3_over, key=lambda row: row[:5])[-1], 'cross_region'
    return None, None


def _replacement(original, catalog, limits, equipment, exclude_ids=()):
    candidate, _tier = _select_safe_replacement(original, catalog, limits, equipment, exclude_ids=exclude_ids)
    return candidate


def _scaled_reps_for_replacement(old_reps, candidate_id, max_difficulty=None):
    level_idx = _parse_level_index(max_difficulty)
    if level_idx is None:
        level_idx = 0
    default_strength = (12, 14, 16)[level_idx]
    default_timed = ('35s', '45s', '60s')[level_idx]

    old_str = str(old_reps).strip() if old_reps is not None else ''
    old_timed = bool(re.search(r'^\d+\s*(s|sec|giây)\b', old_str, re.I))
    old_int = None
    if isinstance(old_reps, int) and not isinstance(old_reps, bool):
        old_int = old_reps
    elif isinstance(old_reps, str) and old_reps.strip().isdigit():
        old_int = int(old_reps.strip())
    cand_timed = candidate_id in TIMED_EXERCISE_IDS

    if cand_timed and not old_timed:
        return default_timed
    if not cand_timed and (old_timed or (old_int is not None and old_int > 20)):
        return str(default_strength) if isinstance(old_reps, str) and not old_timed else default_strength
    return old_reps if old_reps is not None else default_strength


def _prescription(old, candidate, max_difficulty=None):
    # Không giữ metadata kỹ thuật hoặc phương án thay thế của bài gây đau
    reps = _scaled_reps_for_replacement(old.get('reps'), candidate['id'], max_difficulty=max_difficulty)
    return {'id': candidate['id'], 'name': f"{candidate['name']} ({candidate['name_en']})",
            'sets': old.get('sets', 3), 'reps': reps,
            'rest_sec': old.get('rest_sec', 60),
            'primary_muscle': ', '.join(MUSCLES[m] for m in candidate['primary_muscles']),
            'secondary_muscle': ', '.join(MUSCLES[m] for m in candidate['secondary_muscles']) or 'Không',
            'equipment': ', '.join(EQUIPMENT[e] for e in candidate['equipment']) or 'Bodyweight',
            'difficulty': candidate['difficulty'], 'form_tip': candidate['steps'][0]}


def swap_exercise_for_injury(
    schedule, injury, catalog, today_index, equipment, existing_limits=(), *, affected_muscles=None, max_difficulty=None,
):
    validate_schedule(schedule)
    pain_muscles = set(affected_muscles or FALLBACK_PAIN_MUSCLES.get(injury, ()))
    if (injury not in INJURIES and not pain_muscles) or not 0 <= today_index < 7:
        raise ActionError('Chấn thương hoặc ngày không được hỗ trợ.')
    limits = set(existing_limits) | ({injury} if injury in INJURIES else set())
    region_label = PAIN_REGION_LABELS.get(injury, injury)
    plan, diff = deepcopy(schedule), []
    for day in plan:
        if DEFAULT_DAYS.index(day['day']) < today_index or _completed(day) or day.get('is_rest'):
            continue
        day_ids = [
            (resolve_exercise(ex.get('id') or ex.get('name', ''), catalog) or {}).get('id') or ex.get('id')
            for ex in day['exercises']
        ]
        for i, old in enumerate(day['exercises']):
            original = resolve_exercise(old.get('id') or old.get('name', ''), catalog)
            if original:
                injury_hit = bool(limits.intersection(original['avoid_if']))
                muscle_hit = bool(pain_muscles.intersection(original['primary_muscles'] + original['secondary_muscles']))
                if not injury_hit and not muscle_hit:
                    continue
            if old.get('paused'):
                continue
            exclude_ids = {eid for idx, eid in enumerate(day_ids) if idx != i and eid}
            candidate, swap_tier = (
                _select_safe_replacement(
                    original, catalog, limits, equipment,
                    exclude_ids=exclude_ids, pain_muscles=pain_muscles, max_difficulty=max_difficulty,
                )
                if original else (None, None)
            )
            if candidate:
                new = _prescription(old, candidate, max_difficulty=max_difficulty)
                new['injury_swap_origin'] = {
                    'injury': injury,
                    'equipment_snapshot': sorted(equipment),
                    'original_exercise': deepcopy(old),
                }
                if swap_tier == 'cross_region':
                    new['substitute'] = f'Chuyển sang bài bổ trợ an toàn ngoài vùng đau ({region_label})'
            else:
                new = {
                    **old,
                    'paused': True,
                    'pause_reason': f'Chưa xác định bài thay thế an toàn cho vùng {region_label}; không thực hiện khi đang đau.',
                    'injury_swap_origin': {
                        'injury': injury,
                        'equipment_snapshot': sorted(equipment),
                        'original_exercise': deepcopy(old),
                    },
                }
            day['exercises'][i] = new
            if candidate:
                day_ids[i] = candidate['id']
            diff.append({
                'target_day': day['day'],
                'exercise_index': i,
                'old_exercise': old,
                'new_exercise': new if candidate else None,
                'status': 'replaced' if candidate else 'paused',
                'swap_tier': swap_tier,
                'injury': injury,
            })
    return plan, diff


def restore_exercises_for_recovered_injury(schedule, injury, catalog, today_index, equipment, remaining_limits=()):
    validate_schedule(schedule)
    if not 0 <= today_index < 7:
        raise ActionError('Ngày tập không hợp lệ.')
    limits = set(remaining_limits)
    plan, diff = deepcopy(schedule), []
    for day in plan:
        if DEFAULT_DAYS.index(day['day']) < today_index or _completed(day) or day.get('is_rest'):
            continue
        day_ids = [
            (resolve_exercise(ex.get('id') or ex.get('name', ''), catalog) or {}).get('id') or ex.get('id')
            for ex in day['exercises']
        ]
        for i, old in enumerate(day['exercises']):
            origin = old.get('injury_swap_origin')
            if not isinstance(origin, dict) or origin.get('injury') != injury:
                continue
            orig_ex = origin.get('original_exercise')
            if not isinstance(orig_ex, dict):
                continue
            orig_cat = resolve_exercise(orig_ex.get('id') or orig_ex.get('name', ''), catalog)
            if orig_cat:
                req_eq = set(orig_cat.get('equipment', []))
                snap = origin.get('equipment_snapshot')
                # Keep pre-existing default exercises restorable unless the user dropped equipment since the swap.
                eq_ok = req_eq.issubset(equipment) or (isinstance(snap, list) and set(snap).issubset(equipment))
                if limits.intersection(orig_cat.get('avoid_if', [])) or not eq_ok:
                    continue
                target_id = orig_cat['id']
            else:
                target_id = orig_ex.get('id')
            if target_id and any(eid == target_id for idx, eid in enumerate(day_ids) if idx != i):
                continue
            restored = {
                k: deepcopy(v) for k, v in orig_ex.items()
                if k not in {'paused', 'pause_reason', 'injury_swap_origin'}
            }
            day['exercises'][i] = restored
            if target_id:
                day_ids[i] = target_id
            diff.append({
                'target_day': day['day'],
                'exercise_index': i,
                'old_exercise': deepcopy(old),
                'new_exercise': restored,
                'status': 'restored',
                'injury': injury,
            })
    return plan, diff


def move_workout_day(schedule, source_day, target_day):
    validate_schedule(schedule)
    plan = deepcopy(schedule)
    source, target = _day(plan, source_day), _day(plan, target_day)
    if source is target:
        return plan, []
    if _completed(source) or _completed(target):
        raise ActionError('Không thay đổi buổi tập đã hoàn thành.')
    old_source, old_target = deepcopy(source), deepcopy(target)
    # Giữ định danh ngày, hoán đổi toàn bộ nội dung kế hoạch
    source.clear()
    source.update({**old_target, 'day': source_day})
    target.clear()
    target.update({**old_source, 'day': target_day})
    return plan, [{'target_day': source_day, 'old_day': old_source, 'new_day': deepcopy(source)},
                  {'target_day': target_day, 'old_day': old_target, 'new_day': deepcopy(target)}]


def apply_instant_deload(schedule, today_index, percentage=0.30):
    validate_schedule(schedule)
    if not 0 <= today_index < 7:
        raise ActionError('Ngày tập không hợp lệ.')
    percent = round(percentage * 100) if isinstance(percentage, (int, float)) and 0.05 <= percentage <= 0.90 else None
    if percent is None:
        raise ActionError('Tỷ lệ giảm tải phải nằm trong khoảng 5–90%.')
    plan, diff = deepcopy(schedule), []
    day = _day(plan, DEFAULT_DAYS[today_index])
    if day.get('is_rest') or _completed(day) or day.get('instant_deload_applied'):
        return plan, diff
    for i, exercise in enumerate(day['exercises']):
        reps = exercise.get('reps')
        if exercise.get('paused') or isinstance(reps, bool) or not (isinstance(reps, int) or isinstance(reps, str) and reps.isascii() and reps.isdigit()):
            continue
        if int(reps) < 1:
            continue
        new = max(1, int(reps) * (100 - percent) // 100)
        if new != int(reps):
            old = deepcopy(exercise)
            exercise['reps'] = str(new) if isinstance(reps, str) else new
            diff.append({'target_day': day['day'], 'exercise_index': i, 'old_exercise': old, 'new_exercise': deepcopy(exercise)})
    if diff:
        day['instant_deload_applied'] = True
    return plan, diff


def adjust_schedule_exercises(
    schedule,
    mode,
    catalog,
    today_index,
    equipment,
    limits=(),
    *,
    target_day=None,
    exercise_id=None,
    muscle_groups=None,
    target_reps=None,
    overload_pct=None,
    max_difficulty=None,
):
    """Apply safe, preview-gated single-exercise, muscle-group, rep, or overload edits."""
    validate_schedule(schedule)
    if not 0 <= today_index < 7:
        raise ActionError('Ngày tập không hợp lệ.')
    if target_day is not None:
        if target_day not in DEFAULT_DAYS:
            raise ActionError('Ngày tập không hợp lệ.')
        target_idx = DEFAULT_DAYS.index(target_day)
        if target_idx < today_index:
            raise ActionError(f'{target_day} là ngày đã qua nên Capy giữ nguyên theo lịch sử.')

    limits_set = set(limits)
    equip_set = set(equipment)
    plan, diff = deepcopy(schedule), []
    target_ex_norm = str(exercise_id or '').strip().lower()
    pain_muscles = set(muscle_groups or ())

    def _matches_exercise(ex_dict, cat_dict):
        if not target_ex_norm:
            return False
        ex_id = str((cat_dict or ex_dict).get('id') or '').strip().lower()
        return ex_id == target_ex_norm

    def _editable_days():
        days = []
        for day in plan:
            idx = DEFAULT_DAYS.index(day['day'])
            if idx < today_index or _completed(day) or day.get('is_rest'):
                continue
            if target_day is not None and day['day'] != target_day:
                continue
            days.append(day)
        return days

    if mode == 'set_reps':
        for day in _editable_days():
            if target_reps is None and target_day is None and DEFAULT_DAYS.index(day['day']) != today_index:
                continue
            for i, old in enumerate(day['exercises']):
                if old.get('paused'):
                    continue
                cat = resolve_exercise(old.get('id') or old.get('name', ''), catalog)
                if target_ex_norm and not _matches_exercise(old, cat):
                    continue
                reps = old.get('reps')
                if isinstance(reps, bool) or not (
                    isinstance(reps, int) or (isinstance(reps, str) and reps.isascii() and reps.isdigit())
                ):
                    continue
                old_int = int(reps)
                if target_reps is not None:
                    new_int = max(1, min(100, int(target_reps)))
                elif overload_pct is not None and 0.05 <= overload_pct <= 0.50:
                    new_int = max(old_int + 1, round(old_int * (1.0 + overload_pct)))
                else:
                    continue
                if new_int != old_int:
                    old_copy = deepcopy(old)
                    old['reps'] = str(new_int) if isinstance(reps, str) else new_int
                    diff.append({
                        'target_day': day['day'],
                        'exercise_index': i,
                        'old_exercise': old_copy,
                        'new_exercise': deepcopy(old),
                        'status': 'adjusted',
                    })
            if target_ex_norm and diff:
                break
        return plan, diff

    if mode in {'swap_exercise', 'remove_exercise'}:
        if not target_ex_norm:
            return plan, diff
        for day in _editable_days():
            day_ids = [
                (resolve_exercise(ex.get('id') or ex.get('name', ''), catalog) or {}).get('id') or ex.get('id')
                for ex in day['exercises']
            ]
            new_list = []
            removed_any = False
            for i, old in enumerate(day['exercises']):
                cat = resolve_exercise(old.get('id') or old.get('name', ''), catalog)
                if not _matches_exercise(old, cat) or removed_any:
                    new_list.append(old)
                    continue
                if mode == 'remove_exercise':
                    removed_any = True
                    diff.append({
                        'target_day': day['day'],
                        'exercise_index': i,
                        'old_exercise': deepcopy(old),
                        'new_exercise': None,
                        'status': 'removed',
                    })
                    continue
                exclude_ids = {eid for idx, eid in enumerate(day_ids) if idx != i and eid}
                if cat is None:
                    raise ActionError('Chưa nhận diện được bài tập để đổi từ thư viện.')
                candidate, _tier = _select_safe_replacement(
                    cat, catalog, limits_set, equip_set, exclude_ids=exclude_ids, max_difficulty=max_difficulty,
                )
                if not candidate:
                    raise ActionError('Chưa tìm thấy bài tập thay thế phù hợp với hồ sơ và dụng cụ hiện có.')
                new_ex = _prescription(old, candidate, max_difficulty=max_difficulty)
                new_ex['substitute'] = f"Đổi thay cho {old.get('name') or old.get('id')}"
                new_list.append(new_ex)
                diff.append({
                    'target_day': day['day'],
                    'exercise_index': i,
                    'old_exercise': deepcopy(old),
                    'new_exercise': new_ex,
                    'status': 'replaced',
                })
                break
            if mode == 'remove_exercise' and removed_any:
                day['exercises'] = new_list
                if not new_list:
                    day['is_rest'] = True
                    day['focus'] = 'Nghỉ ngơi phục hồi'
                break
            if mode == 'swap_exercise' and diff:
                day['exercises'] = new_list
                break
        return plan, diff

    if mode == 'skip_muscle_week':
        if not pain_muscles:
            return plan, diff
        for day in _editable_days():
            day_ids = [
                (resolve_exercise(ex.get('id') or ex.get('name', ''), catalog) or {}).get('id') or ex.get('id')
                for ex in day['exercises']
            ]
            kept = []
            for i, old in enumerate(day['exercises']):
                cat = resolve_exercise(old.get('id') or old.get('name', ''), catalog)
                if not cat:
                    kept.append(old)
                    continue
                hit_muscles = set(cat.get('primary_muscles', []))
                if not hit_muscles & pain_muscles:
                    kept.append(old)
                    continue
                exclude_ids = {eid for idx, eid in enumerate(day_ids) if idx != i and eid}
                candidate, _tier = _select_safe_replacement(
                    cat, catalog, limits_set, equip_set,
                    exclude_ids=exclude_ids, pain_muscles=pain_muscles, max_difficulty=max_difficulty,
                )
                if candidate:
                    new_ex = _prescription(old, candidate, max_difficulty=max_difficulty)
                    new_ex['substitute'] = f"Đổi sang bài tránh nhóm cơ theo yêu cầu ({old.get('name') or old.get('id')})"
                    kept.append(new_ex)
                    day_ids[i] = candidate['id']
                    diff.append({
                        'target_day': day['day'],
                        'exercise_index': i,
                        'old_exercise': deepcopy(old),
                        'new_exercise': new_ex,
                        'status': 'replaced',
                    })
                else:
                    diff.append({
                        'target_day': day['day'],
                        'exercise_index': i,
                        'old_exercise': deepcopy(old),
                        'new_exercise': None,
                        'status': 'removed',
                    })
            day['exercises'] = kept
            if not kept:
                day['is_rest'] = True
                day['focus'] = 'Nghỉ ngơi phục hồi'
        return plan, diff

    raise ActionError('Thao tác chỉnh bài tập chưa được hỗ trợ.')
