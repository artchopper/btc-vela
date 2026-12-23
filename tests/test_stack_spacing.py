from src.brain.stack_spacing import check_stack_confirmation, check_stack_spacing
from src.brain.types import ModuleEvidence


def bars():
    # Stable 100-price market with 2-point true ranges; ATR% is about 2%.
    return [{"high": 101.0, "low": 99.0, "close": 100.0} for _ in range(20)]


def test_first_entry_allowed_without_same_side_position():
    ok, reason, distance = check_stack_spacing(direction=1, current_price=100.0, positions=[], bars=bars())
    assert ok and reason == "stack_spacing_first_entry" and distance is None


def test_same_side_entry_inside_adaptive_distance_blocked():
    ok, reason, distance = check_stack_spacing(direction=1, current_price=100.1, positions=[{"side":"BUY", "avg_entry":100.0}], bars=bars())
    assert not ok and reason.startswith("stack_spacing_too_close") and distance > 0


def test_same_side_entry_at_or_beyond_distance_allowed():
    ok, reason, _ = check_stack_spacing(direction=1, current_price=103.0, positions=[{"side":"BUY", "avg_entry":100.0}], bars=bars())
    assert ok and reason.startswith("stack_spacing_clear")


def test_opposite_side_position_does_not_block_entry():
    ok, reason, _ = check_stack_spacing(direction=1, current_price=100.0, positions=[{"side":"SELL", "avg_entry":100.0}], bars=bars())
    assert ok and reason == "stack_spacing_first_entry"


def test_missing_atr_fails_closed_only_when_same_side_exists():
    ok, reason, _ = check_stack_spacing(direction=-1, current_price=100.0, positions=[{"side":"SELL", "avg_entry":99.0}], bars=[])
    assert not ok and reason == "stack_spacing_atr_or_price_unavailable"


def test_missing_entry_price_fails_closed_for_same_side():
    ok, reason, _ = check_stack_spacing(direction=1, current_price=100.0, positions=[{"side":"BUY", "avg_entry":None}], bars=bars())
    assert not ok and reason == "stack_spacing_open_entry_price_unavailable"


def stack_evidence(fp=0.55, vp=0.05, l2=0.05, vp_notes=(), fp_quality="verified_exchange_tape", vp_quality="verified_profile", l2_quality="verified_l2", l2_conf=0.60):
    return [
        ModuleEvidence("footprint", fp, 0.65, ("aggressive_taker_volume",), fp_quality),
        ModuleEvidence("volume_profile", vp, 0.45, tuple(vp_notes), vp_quality),
        ModuleEvidence("order_flow", l2, l2_conf, ("top20_l2",), l2_quality),
    ]


def test_stack_confirmation_passes_when_fp_aligned_and_vp_l2_not_opposing():
    ok, reason = check_stack_confirmation(evidence=stack_evidence(), direction=1)
    assert ok and reason == "stack_confirmation_fp_aligned_vp_and_l2_not_opposing"


def test_stack_confirmation_requires_footprint_directional_support():
    ok, reason = check_stack_confirmation(evidence=stack_evidence(fp=0.05), direction=1)
    assert not ok and reason == "stack_confirmation_footprint_not_aligned"


def test_stack_confirmation_blocks_opposing_volume_profile_bias():
    ok, reason = check_stack_confirmation(evidence=stack_evidence(vp=-0.30), direction=1)
    assert not ok and reason == "stack_confirmation_volume_profile_opposes"


def test_stack_confirmation_blocks_opposing_poc_migration_even_if_bias_small():
    ok, reason = check_stack_confirmation(
        evidence=stack_evidence(vp=-0.05, vp_notes=("poc_migrating_down",)),
        direction=1,
    )
    assert not ok and reason == "stack_confirmation_volume_profile_opposes"


def test_stack_confirmation_blocks_strong_opposing_l2_only():
    ok, reason = check_stack_confirmation(evidence=stack_evidence(l2=-0.35), direction=1)
    assert not ok and reason == "stack_confirmation_order_flow_strongly_opposes"


def test_stack_confirmation_does_not_block_weak_opposing_l2():
    ok, reason = check_stack_confirmation(evidence=stack_evidence(l2=-0.10), direction=1)
    assert ok


def test_stack_confirmation_fails_closed_when_any_required_feed_unavailable():
    evidence = stack_evidence(vp_quality="unavailable")
    ok, reason = check_stack_confirmation(evidence=evidence, direction=1)
    assert not ok and reason == "stack_confirmation_volume_profile_unavailable"


def test_stack_confirmation_is_direction_symmetric_for_sell():
    ok, reason = check_stack_confirmation(
        evidence=stack_evidence(fp=-0.55, vp=-0.05, l2=-0.05),
        direction=-1,
    )
    assert ok and reason == "stack_confirmation_fp_aligned_vp_and_l2_not_opposing"
