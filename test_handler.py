import pytest
from decimal import Decimal
from handler import (
    execute_action,
    handle_webhook,
    _validate_cnpj,
    _calculate_pix_discount,
    _get_api_client
)


def test_calculate_pix_discount_default_payload():
    """Test 1: Default sample payload execution and return invariants."""
    payload = {
        "store_id": 984521,
        "order_id": "ORD-2026-9981",
        "gross_amount_brl": 450.0,
        "payment_method": "pix",
        "gateway_fee_percent": 0.99,
        "target_minimum_margin_percent": 18.5,
        "apply_dynamic_discount": True
    }
    result = execute_action("calculate_pix_discount_threshold", payload, {})
    
    assert isinstance(result, dict)
    assert "max_discount_percent" in result
    assert "discount_amount_brl" in result
    assert "final_price_brl" in result
    assert result["margin_preserved"] is True
    
    assert isinstance(result["max_discount_percent"], float)
    assert isinstance(result["discount_amount_brl"], float)
    assert isinstance(result["final_price_brl"], float)
    
    # Invariant: gross amount should equal discount amount plus final price
    calculated_gross = round(result["discount_amount_brl"] + result["final_price_brl"], 2)
    assert calculated_gross == 450.0


def test_secondary_actions_and_edge_cases():
    """Test 2: Secondary actions (sync & reconciliation) with realistic B2B edge cases."""
    # Test sync_product_net_margins with tenant context fallback
    sync_payload = {"items_count": 42}
    tenant_ctx = {"store_id": 123456}
    sync_result = execute_action("sync_product_net_margins", sync_payload, tenant_ctx)
    
    assert sync_result["status"] == "synced"
    assert sync_result["items_processed"] == 42
    assert sync_result["store_id"] == 123456
    assert "timestamp" in sync_result

    # Test sync_product_net_margins overriding tenant context via payload
    sync_payload_override = {"store_id": 999999, "items_count": 5}
    sync_override_result = execute_action("sync_product_net_margins", sync_payload_override, tenant_ctx)
    assert sync_override_result["store_id"] == 999999

    # Test trigger_checkout_fee_reconciliation
    rec_payload = {"gateway": "nuvem_pay", "total_amount": 1500.50}
    rec_result = execute_action("trigger_checkout_fee_reconciliation", rec_payload, {})
    
    assert "reconciliation_id" in rec_result
    assert rec_result["reconciliation_id"].startswith("REC-")
    assert rec_result["status"] == "pending"
    assert "timestamp" in rec_result

    # Test unknown action
    unknown_result = execute_action("non_existent_action", {}, {})
    assert unknown_result["error"] == "Unknown action"
    assert unknown_result["action"] == "non_existent_action"


def test_handle_webhook_valid_and_unsupported():
    """Test 3: handle_webhook with valid Nuvemshop events and unsupported events."""
    tenant_ctx = {"store_id": 555444}
    
    # Valid webhook event type with dynamic discount enabled
    payload_valid = {
        "order_id": "ORD-7788",
        "gross_amount_brl": 200.0,
        "apply_dynamic_discount": True
    }
    webhook_res_1 = handle_webhook("order.created", payload_valid, tenant_ctx)
    
    assert webhook_res_1["handled"] is True
    assert webhook_res_1["event_type"] == "order.created"
    assert "processed_at" in webhook_res_1
    assert "data" in webhook_res_1
    assert "final_price_brl" in webhook_res_1["data"]

    # Valid webhook event type with dynamic discount disabled
    payload_disabled = {
        "order_id": "ORD-7789",
        "gross_amount_brl": 200.0,
        "apply_dynamic_discount": False
    }
    webhook_res_2 = handle_webhook("orders/paid", payload_disabled, tenant_ctx)
    
    assert webhook_res_2["handled"] is True
    assert webhook_res_2["data"] == {}

    # Unsupported event type
    webhook_res_3 = handle_webhook("customer.deleted", {"id": 123}, tenant_ctx)
    assert webhook_res_3["handled"] is False
    assert webhook_res_3["event_type"] == "customer.deleted"
    assert webhook_res_3["reason"] == "unsupported_event"


def test_boundary_zero_and_invalid_values():
    """Test 4: Boundary checking, zero values, negative values, and robust exception handling."""
    # Missing gross_amount_brl raises ValueError directly
    with pytest.raises(ValueError, match="Missing gross_amount_brl"):
        execute_action("calculate_pix_discount_threshold", {}, {})

    # Negative gross_amount_brl raises ValueError directly
    with pytest.raises(ValueError, match="gross_amount_brl cannot be negative"):
        execute_action("calculate_pix_discount_threshold", {"gross_amount_brl": -10.0}, {})

    # Zero gross amount should be handled gracefully without throwing unhandled exceptions
    zero_result = execute_action("calculate_pix_discount_threshold", {"gross_amount_brl": 0.0}, {})
    assert zero_result["discount_amount_brl"] == 0.0
    assert zero_result["final_price_brl"] == 0.0

    # Test internal helper CNPJ validation directly for edge coverage
    # Valid CNPJ format mock or structure (even if algorithm specific, checks helper runs)
    assert isinstance(_validate_cnpj("11.222.333/0001-81"), bool)
    assert _validate_cnpj("123") is False

    # Test api client helper fallback when token is missing or present
    assert _get_api_client({}) is None
    client_res = _get_api_client({"access_token": "dummy_token"})
    assert client_res is not None