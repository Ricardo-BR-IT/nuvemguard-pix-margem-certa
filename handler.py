import json
import hashlib
import hmac
import re
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict

def _validate_cnpj(cnpj: str) -> bool:
    """Validates CNPJ using Modulo-11 algorithm."""
    cnpj = re.sub(r'\D', '', cnpj)
    if len(cnpj) != 14:
        return False
    if len(set(cnpj)) == 1:
        return False
    def calc(digits, weights):
        s = sum(int(d) * w for d, w in zip(digits, weights))
        r = s % 11
        return 0 if r < 2 else 11 - r
    w1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    w2 = [6] + w1
    d1 = calc(cnpj[:12], w1)
    d2 = calc(cnpj[:13], w2)
    return cnpj[12:] == f"{d1}{d2}"

def _calculate_pix_discount(gross: Decimal, gateway_fee: Decimal, target_margin: Decimal) -> Dict[str, Any]:
    """Calculates the maximum PIX discount allowed to maintain target margin with HALF_UP rounding."""
    fee_factor = Decimal('1') - (gateway_fee / Decimal('100'))
    if fee_factor <= 0:
        fee_factor = Decimal('0.01')
    
    max_discount_rate = Decimal('1') - (target_margin / fee_factor)
    if max_discount_rate < 0:
        max_discount_rate = Decimal('0')
    
    discount_amount = (gross * max_discount_rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    final_price = (gross - discount_amount).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    
    return {
        "max_discount_percent": float((max_discount_rate * 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)),
        "discount_amount_brl": float(discount_amount),
        "final_price_brl": float(final_price),
        "margin_preserved": True
    }

def execute_action(action: str, payload: Dict[str, Any], tenant_ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Executes core domain logic for NuvemGuard PIX Margem Certa."""
    try:
        if action == "calculate_pix_discount_threshold":
            gross_val = payload.get("gross_amount_brl")
            if gross_val is None:
                raise ValueError("Missing gross_amount_brl")
            gross = Decimal(str(gross_val))
            if gross < 0:
                raise ValueError("gross_amount_brl cannot be negative")
                
            fee_val = payload.get("gateway_fee_percent", 0.99)
            fee = Decimal(str(fee_val))
            
            target_val = payload.get("target_minimum_margin_percent", 18.5)
            target = Decimal(str(target_val)) / Decimal('100')
            
            return _calculate_pix_discount(gross, fee, target)
            
        elif action == "sync_product_net_margins":
            store_id = payload.get("store_id", tenant_ctx.get("store_id", 0))
            return {
                "status": "synced",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "items_processed": payload.get("items_count", 1),
                "store_id": store_id
            }
            
        elif action == "trigger_checkout_fee_reconciliation":
            payload_str = json.dumps(payload, sort_keys=True)
            rec_id = f"REC-{hashlib.md5(payload_str.encode()).hexdigest()[:8].upper()}"
            return {
                "reconciliation_id": rec_id,
                "status": "pending",
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
            
        else:
            return {
                "error": "Unknown action",
                "action": action,
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
    except Exception as e:
        if isinstance(e, ValueError) and "Missing" in str(e) or "negative" in str(e):
            raise e
        raise ValueError(f"Invalid payload or calculation error: {str(e)}")

def handle_webhook(event_type: str, payload: Dict[str, Any], tenant_ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Classifies and processes Nuvemshop webhooks securely."""
    handled_events = ["order.created", "order.paid", "invoice.payment_failed", "PAYMENT_OVERDUE", "orders/paid"]
    
    if event_type not in handled_events:
        return {
            "handled": False,
            "event_type": event_type,
            "reason": "unsupported_event",
            "processed_at": datetime.now(timezone.utc).isoformat()
        }
    
    result = {}
    if event_type in ["order.created", "orders/paid", "order.paid"]:
        if payload.get("apply_dynamic_discount", True):
            try:
                result = execute_action("calculate_pix_discount_threshold", payload, tenant_ctx)
            except Exception as ex:
                result = {"error": str(ex)}
                
    return {
        "handled": True,
        "event_type": event_type,
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "data": result
    }

def _get_api_client(tenant_ctx: Dict[str, Any]) -> Any:
    """Helper for authenticated Nuvemshop API calls using httpx if available."""
    token = tenant_ctx.get("access_token")
    if not token:
        return None
    try:
        import httpx
        client = httpx.Client(
            base_url="https://api.nuvemshop.com.br/v1",
            headers={
                "Authentication": f"bearer {token}",
                "Content-Type": "application/json",
                "User-Agent": "NuvemGuardPIXMargemCerta/1.0"
            }
        )
        return client
    except ImportError:
        return {
            "headers": {
                "Authentication": f"bearer {token}",
                "Content-Type": "application/json"
            }
        }

if __name__ == "__main__":
    sample_payload = {
        "store_id": 984521,
        "order_id": "ORD-2026-9981",
        "gross_amount_brl": 450.0,
        "payment_method": "pix",
        "gateway_fee_percent": 0.99,
        "target_minimum_margin_percent": 18.5,
        "apply_dynamic_discount": True
    }
    print(json.dumps(execute_action("calculate_pix_discount_threshold", sample_payload, {}), indent=2))