from datetime import datetime, timezone
import pytest
from dataclasses import replace
from scanproof.profile import rescan_BASE_CAPACITY, rescan_AREA_NAMES
from scanproof.rescan_assignment.service import rescan_build_plan
from scanproof.rescan_assignment.redispatch import (
    rescan_redispatch, rescan_redispatch_diff, rescan_reconstruct_candidate, rescan_LOCKED_MARK)
from scanproof.scan_progress.contracts import rescan_ScanMark


def rescan_previous_map(plan):
    return {placement.candidate.reference: {
        'candidate': placement.candidate, 'state': placement.state, 'units': placement.units,
        'position': placement.position, 'resolution': placement.resolution}
        for placement in plan.queue}


def rescan_mark_for(plan, reference, revision=1):
    placement = next(item for item in plan.queue if item.candidate.reference == reference)
    return rescan_ScanMark(reference, revision, placement.units, placement.position,
                           placement.candidate.area, datetime.now(timezone.utc).isoformat())


def rescan_scheduled_refs(plan):
    return {item.candidate.reference for item in plan.queue if item.state == 'scheduled'}


def test_zero_swap_limit_reproduces_signed_plan(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    trial = rescan_redispatch(session.candidates, rescan_previous_map(plan),
                              rescan_BASE_CAPACITY, (), 0, (), 1)
    assert trial.swap_used == 0
    assert rescan_scheduled_refs(trial.plan) == rescan_scheduled_refs(plan)
    assert trial.plan.summary()['used'] == plan.summary()['used']


def test_started_volume_keeps_original_slot_even_when_area_deactivated(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    target = next(item for item in plan.queue
                  if item.state == 'scheduled' and item.candidate.area == rescan_AREA_NAMES[0])
    mark = rescan_mark_for(plan, target.candidate.reference)
    trial = rescan_redispatch(session.candidates, rescan_previous_map(plan), rescan_BASE_CAPACITY,
                              (rescan_AREA_NAMES[0],), 0, (mark,), 1)
    kept = next(item for item in trial.plan.queue if item.candidate.reference == target.candidate.reference)
    assert kept.locked and kept.state == 'scheduled'
    assert kept.units == target.units and kept.position == target.position
    assert rescan_LOCKED_MARK in kept.resolution
    assert trial.plan.summary()['used'] + trial.plan.remaining == rescan_BASE_CAPACITY


def test_swap_budget_prefers_higher_risk_within_limit(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    before = rescan_scheduled_refs(plan)
    waiting = sorted((item for item in plan.queue if item.state == 'waiting'),
                     key=lambda item: -item.candidate.priority)
    assert waiting
    trial = rescan_redispatch(session.candidates, rescan_previous_map(plan),
                              rescan_BASE_CAPACITY, (), 1, (), 1)
    after = rescan_scheduled_refs(trial.plan)
    assert trial.swap_used == 1
    gained = after - before
    assert gained <= {item.candidate.reference for item in waiting}
    evicted = before - after
    evicted_priority = next(item.candidate.priority for item in plan.queue
                            if item.candidate.reference in evicted)
    gained_priority = next(item.priority for item in session.candidates
                           if item.reference in gained)
    assert gained_priority > evicted_priority


def test_swap_limit_is_never_exceeded(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    for limit in range(0, 4):
        trial = rescan_redispatch(session.candidates, rescan_previous_map(plan),
                                  rescan_BASE_CAPACITY, (), limit, (), 1)
        assert trial.swap_used <= limit
        assert len(trial.active_swaps) <= limit
        assert trial.swap_used == len(trial.active_swaps)
        assert not set(trial.active_swaps) & set(trial.area_exits)
        assert trial.plan.summary()['used'] + trial.plan.remaining == rescan_BASE_CAPACITY


def test_area_deactivation_exits_are_not_counted_as_swaps(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    area = rescan_AREA_NAMES[0]
    trial = rescan_redispatch(session.candidates, rescan_previous_map(plan), rescan_BASE_CAPACITY,
                              (area,), 0, (), 1)
    assert trial.swap_used == 0 and trial.active_swaps == ()
    assert trial.area_exits
    assert all(next(item for item in trial.plan.queue if item.candidate.reference == ref).state == 'held'
               for ref in trial.area_exits)
    assert trial.plan.remaining > plan.remaining


def test_forced_removal_beyond_limit_fails_closed(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    # 人为给一个在排卷挂上人工复核原因，强制改派且无容量可吸收
    forced_ref = next(item.candidate.reference for item in plan.queue if item.state == 'scheduled')
    candidates = tuple(replace(item, reasons=('ORIGINAL_UNLOCATED',)) if item.reference == forced_ref else item
                       for item in session.candidates)
    with pytest.raises(ValueError, match='换单上限'):
        rescan_redispatch(candidates, rescan_previous_map(plan), rescan_BASE_CAPACITY, (), 0, (), 1)


def test_locked_placement_requires_consistent_signed_snapshot(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    target = next(item for item in plan.queue if item.state == 'scheduled')
    mark = replace(rescan_mark_for(plan, target.candidate.reference), units=target.units + 5)
    with pytest.raises(ValueError, match='开扫锁定'):
        rescan_redispatch(session.candidates, rescan_previous_map(plan), rescan_BASE_CAPACITY,
                          (), 0, (mark,), 1)


def test_redispatch_reconciles_capacity_and_positions(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    marks = tuple(rescan_mark_for(plan, item.candidate.reference)
                  for item in plan.queue if item.state == 'scheduled')[:2]
    trial = rescan_redispatch(session.candidates, rescan_previous_map(plan), rescan_BASE_CAPACITY,
                              (rescan_AREA_NAMES[1],), 2, marks, 1)
    summary = trial.plan.summary()
    assert summary['used'] + summary['remaining'] == rescan_BASE_CAPACITY
    assert summary['used'] == sum(value for _, value in trial.plan.area_usage)
    positions = [item.position for item in trial.plan.queue if item.position is not None]
    assert len(set(positions)) == len(positions)
    assert all(item.units in (0, item.candidate.request)
               for item in trial.plan.queue if not item.locked)
    assert len(trial.locked_references) == 2


def test_redispatch_diff_reports_state_and_unit_changes(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    trial = rescan_redispatch(session.candidates, rescan_previous_map(plan), rescan_BASE_CAPACITY,
                              (), 2, (), 1)
    changes = rescan_redispatch_diff(
        [item.public() for item in plan.queue], trial.plan)
    touched = {row['reference'] for row in changes}
    assert touched == set(trial.active_swaps) | (set(rescan_scheduled_refs(trial.plan)) ^
                                                 rescan_scheduled_refs(plan))


def test_reconstruct_candidate_roundtrips_public_placement(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    placement = next(item for item in plan.queue if item.state == 'scheduled')
    rebuilt = rescan_reconstruct_candidate(placement.public())
    assert rebuilt == placement.candidate


def test_wider_swap_limit_never_reduces_scheduled_coverage(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    previous = rescan_previous_map(plan)
    counts = []
    for limit in range(0, 6):
        trial = rescan_redispatch(session.candidates, previous, rescan_BASE_CAPACITY, (), limit, (), 1)
        counts.append(trial.plan.summary()['states'].get('scheduled', 0))
    assert counts == sorted(counts)
    assert counts[-1] >= counts[0]


def test_invalid_redispatch_controls_rejected(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    previous = rescan_previous_map(plan)
    with pytest.raises(ValueError, match='容量'):
        rescan_redispatch(session.candidates, previous, -1, (), 0, (), 1)
    with pytest.raises(ValueError, match='分区'):
        rescan_redispatch(session.candidates, previous, rescan_BASE_CAPACITY, ('不存在',), 0, (), 1)
    with pytest.raises(ValueError, match='换单上限'):
        rescan_redispatch(session.candidates, previous, rescan_BASE_CAPACITY, (), -1, (), 1)


def test_risk_drop_below_cutoff_counts_as_active_swap(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    target = next(item for item in plan.queue if item.state == 'scheduled')
    candidates = tuple(replace(item, prediction=0.0) if item.reference == target.candidate.reference else item
                       for item in session.candidates)
    with pytest.raises(ValueError, match='换单上限'):
        rescan_redispatch(candidates, rescan_previous_map(plan), rescan_BASE_CAPACITY, (), 0, (), 1)
    trial = rescan_redispatch(candidates, rescan_previous_map(plan), rescan_BASE_CAPACITY, (), 1, (), 1)
    assert target.candidate.reference in trial.active_swaps
    moved = next(item for item in trial.plan.queue if item.candidate.reference == target.candidate.reference)
    assert moved.state == 'monitor'


def test_trial_fingerprint_invalidates_on_scan_progress_or_controls(session):
    plan = rescan_build_plan(session.candidates, rescan_BASE_CAPACITY)
    previous_queue = [placement.public() for placement in plan.queue]
    identity, _, _ = session.redispatch_trial(1, previous_queue, rescan_BASE_CAPACITY, (), 1, (), 'scan-a')
    changed_scan, _, _ = session.redispatch_trial(1, previous_queue, rescan_BASE_CAPACITY, (), 1, (), 'scan-b')
    changed_limit, _, _ = session.redispatch_trial(1, previous_queue, rescan_BASE_CAPACITY, (), 2, (), 'scan-a')
    changed_capacity, _, _ = session.redispatch_trial(1, previous_queue, 188, (), 1, (), 'scan-a')
    assert len({identity, changed_scan, changed_limit, changed_capacity}) == 4
    # 同输入重放指纹稳定
    replayed, _, _ = session.redispatch_trial(1, previous_queue, rescan_BASE_CAPACITY, (), 1, (), 'scan-a')
    assert replayed == identity
