from collections import Counter
from .contracts import rescan_Candidate, rescan_Placement, rescan_Plan, rescan_Trial
from .solver import rescan_ranking
from ..profile import rescan_AREA_NAMES

rescan_LOCKED_MARK = 'SCAN_LOCKED'
rescan_AREA_EXIT = 'AREA_UNAVAILABLE'


def rescan_reconstruct_candidate(row):
    """从已签发快照重建候选对象，用于已离开待办批但仍占位的开扫卷。"""
    return rescan_Candidate(row['reference'], row['area'], row['prediction'], tuple(row['band']),
                            row['request'], row['priority'], tuple(row['reasons']), row['cutoff'],
                            tuple(row['signals']), row['deadline'], row['source_revision'])


def rescan_validate_controls(budget, unavailable, swap_limit):
    if not isinstance(budget, int) or isinstance(budget, bool) or not 0 <= budget <= 5000:
        raise ValueError('可用容量须为 0 至 5000 的整数')
    if set(unavailable).difference(rescan_AREA_NAMES):
        raise ValueError('不可用分区不存在')
    if not isinstance(swap_limit, int) or isinstance(swap_limit, bool) or not 0 <= swap_limit <= 5000:
        raise ValueError('换单上限须为 0 至 5000 的整数')


def rescan_locked_placements(previous, marks):
    placements = []
    locked_used = 0
    locked_refs = set()
    for mark in marks:
        reference = mark.reference
        prior = previous.get(reference)
        if prior is None or prior['state'] != 'scheduled' or prior['units'] != mark.units:
            raise ValueError('开扫锁定卷与已签发方案不一致')
        locked_refs.add(reference)
        locked_used += mark.units
        resolution = tuple(prior['resolution']) + (rescan_LOCKED_MARK,)
        placements.append(rescan_Placement(prior['candidate'], 'scheduled', mark.units,
                                           mark.position, resolution, True))
    if locked_used > 5000:
        raise ValueError('开扫占位超出容量上限')
    return tuple(placements), locked_used, locked_refs


def rescan_redispatch(candidates, previous, budget, unavailable=(), swap_limit=0, marks=(), base_revision=0):
    """在上一版已签发安排上试算重派。

    已开扫卷（marks）保留原占位；停用分区的未开扫卷无偿退出；其余改派计入换单上限，
    在上限内优先覆盖高漏页风险的候选卷。
    """
    rescan_validate_controls(budget, tuple(unavailable), swap_limit)
    scope = set(unavailable)
    candidate_map = {item.reference: item for item in candidates}
    if len(candidate_map) != len(tuple(candidates)):
        raise ValueError('待比较方案存在重复单号')

    locked_placements, locked_used, locked_refs = rescan_locked_placements(previous, marks)
    if locked_used > budget:
        raise ValueError('已开扫占位超过当前扫描台分钟')

    active = [item for item in rescan_ranking(candidates) if item.reference not in locked_refs]
    forced = {}
    eligible = []
    for item in active:
        if item.reasons:
            forced[item.reference] = rescan_Placement(item, 'manual', 0, None, item.reasons)
        elif item.area in scope:
            forced[item.reference] = rescan_Placement(item, 'held', 0, None, (rescan_AREA_EXIT,))
        elif item.prediction < item.cutoff:
            forced[item.reference] = rescan_Placement(item, 'monitor', 0, None, ('BELOW_ACTION_THRESHOLD',))
        else:
            eligible.append(item)

    incumbent_refs = {reference for reference, row in previous.items()
                      if row['state'] == 'scheduled' and reference not in locked_refs}
    area_exits = tuple(sorted(reference for reference in incumbent_refs
                              if reference in forced and forced[reference].state == 'held'))
    active_swaps = [reference for reference in incumbent_refs
                    if reference in forced and forced[reference].state != 'held']

    if len(active_swaps) > swap_limit:
        raise ValueError(f'规则强制改派 {len(active_swaps)} 卷，超出换单上限 {swap_limit}')

    scheduled = {item.reference: item for item in eligible if item.reference in incumbent_refs}
    # 初始剩余已只扣除留任卷与开扫占位，强制退出卷腾出的分钟天然包含在内
    remaining = budget - locked_used - sum(item.request for item in scheduled.values())
    if remaining < 0:
        raise ValueError('留任卷与开扫占位超出容量')
    evicted_refs = set()

    def evict_for(challenger):
        nonlocal remaining
        victims = sorted((entry for entry in scheduled.values() if entry.reference in incumbent_refs
                          and entry.priority < challenger.priority),
                         key=lambda entry: (entry.priority, entry.reference))
        for victim in victims:
            if remaining >= challenger.request:
                break
            if len(active_swaps) >= swap_limit:
                return False
            remaining += victim.request
            del scheduled[victim.reference]
            evicted_refs.add(victim.reference)
            active_swaps.append(victim.reference)
        if remaining < challenger.request:
            return False
        remaining -= challenger.request
        scheduled[challenger.reference] = challenger
        return True

    for challenger in eligible:
        if challenger.reference in scheduled:
            continue
        if challenger.request <= remaining:
            remaining -= challenger.request
            scheduled[challenger.reference] = challenger
        elif not evict_for(challenger):
            forced[challenger.reference] = rescan_Placement(
                challenger, 'waiting', 0, None, ('CAPACITY_SHORTFALL',))

    for reference in evicted_refs:
        candidate = candidate_map[reference]
        forced[reference] = rescan_Placement(candidate, 'waiting', 0, None, ('SWAP_RELEASED',))

    locked_positions = {placement.position for placement in locked_placements if placement.position is not None}
    next_position = 1
    placements = list(locked_placements)
    quantities = Counter()
    for placement in locked_placements:
        quantities[placement.candidate.area] += placement.units

    for item in active:
        if item.reference in forced:
            placements.append(forced[item.reference])
            continue
        while next_position in locked_positions:
            next_position += 1
        quantities[item.area] += item.request
        placements.append(rescan_Placement(item, 'scheduled', item.request, next_position,
                                           ('CAPACITY_RESERVED',)))
        next_position += 1

    booked = sum(placement.units for placement in placements)
    remaining = budget - booked
    identifiers = [placement.candidate.reference for placement in placements]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError('方案中存在重复单号')
    if booked + remaining != budget or booked != sum(quantities.values()) or remaining < 0:
        raise ValueError('方案容量不守恒')
    positions = [placement.position for placement in placements if placement.state == 'scheduled']
    if len(set(positions)) != len(positions):
        raise ValueError('扫描台占位序号冲突')
    for placement in placements:
        if (placement.state == 'scheduled') != (placement.units > 0):
            raise ValueError('单据状态与预留量冲突')
        if placement.units and placement.units != placement.candidate.request and not placement.locked:
            raise ValueError('存在被拆分的业务单据')

    active_swaps = tuple(sorted(set(active_swaps)))
    if len(active_swaps) > swap_limit:
        raise ValueError(f'主动换单 {len(active_swaps)} 卷，超出换单上限 {swap_limit}')
    plan = rescan_Plan(budget, remaining, tuple(placements),
                       tuple((area, quantities[area]) for area in rescan_AREA_NAMES))
    return rescan_Trial(plan, base_revision, swap_limit, len(active_swaps), active_swaps, area_exits,
                        tuple(sorted(locked_refs)))


def rescan_redispatch_diff(previous_rows, plan):
    """对比已签发快照与试算方案，允许个别卷已离开待办批。"""
    earlier = {row['reference']: row for row in previous_rows}
    current_refs = {placement.candidate.reference for placement in plan.queue}
    changes = []
    for placement in plan.queue:
        reference = placement.candidate.reference
        before = earlier.get(reference)
        if before is None:
            changes.append({'reference': reference, 'from': None, 'to': placement.state,
                            'units_delta': placement.units, 'locked': placement.locked})
        elif before['state'] != placement.state or before['units'] != placement.units:
            changes.append({'reference': reference, 'from': before['state'], 'to': placement.state,
                            'units_delta': placement.units - before['units'], 'locked': placement.locked})
    for reference, row in earlier.items():
        if reference not in current_refs:
            changes.append({'reference': reference, 'from': row['state'], 'to': None,
                            'units_delta': -row['units'], 'locked': False})
    return changes
