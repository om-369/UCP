#!/usr/bin/env python3
"""Test checkout_create functionality without MCP session overhead."""

import asyncio
import sys
import json

# Add merchant server to path
sys.path.insert(0, '.')

from mcp_server import create_checkout, get_checkout


class MockContext:
    """Mock MCP Context for testing."""
    
    async def info(self, msg: str):
        print(f"[CTX] {msg}")


async def test_checkout():
    """Test creating a checkout with mock data."""
    
    print("=" * 60)
    print("Testing Checkout Creation")
    print("=" * 60)
    
    # Test case 1: Simple checkout with one item
    print("\n[TEST 1] Single item checkout:")
    request_1 = {
        "line_items": [
            {"item": {"id": "WIDGET-001"}, "quantity": 1}
        ]
    }
    
    try:
        result_1 = await create_checkout(request_1, MockContext())
        print("Success!")
        print(f"  Checkout ID: {result_1['id']}")
        print(f"  Total: {result_1['totals'][-1]['amount']} cents")
        print(f"  Items: {len(result_1['line_items'])}")
    except Exception as e:
        print(f"Failed: {e}")
        return False
    
    # Test case 2: Multiple items
    print("\n[TEST 2] Multiple items checkout:")
    request_2 = {
        "line_items": [
            {"item": {"id": "WIDGET-001"}, "quantity": 2},
            {"item": {"id": "WIDGET-002"}, "quantity": 1},
            {"item": {"id": "WIDGET-003"}, "quantity": 3}
        ]
    }
    
    try:
        result_2 = await create_checkout(request_2, MockContext())
        print("Success!")
        print(f"  Checkout ID: {result_2['id']}")
        
        # Detailed breakdown
        for item in result_2['line_items']:
            print(f"    - {item['item']['title']}: qty={item['quantity']}, total={item['totals'][-1]['amount']}")
        
        totals = result_2['totals']
        subtotal = next(t['amount'] for t in totals if t['type'] == 'subtotal')
        tax = next(t['amount'] for t in totals if t['type'] == 'tax')
        total = next(t['amount'] for t in totals if t['type'] == 'total')
        
        print(f"\n  Subtotal: {subtotal} cents (${subtotal/100:.2f})")
        print(f"  Tax (8%): {tax} cents (${tax/100:.2f})")
        print(f"  Total: {total} cents (${total/100:.2f})")
        
    except Exception as e:
        print(f"Failed: {e}")
        return False
    
    # Test case 3: Payment handlers
    print("\n[TEST 3] Payment handler configuration:")
    if result_2.get('ucp', {}).get('payment_handlers'):
        handlers = result_2['ucp']['payment_handlers']
        for handler_id, handler_list in handlers.items():
            print(f"  Handler: {handler_id}")
            for h in handler_list:
                print(f"    Version: {h.get('version')}")
                instruments = h.get('available_instruments', [])
                for instr in instruments:
                    print(f"    Instrument: {instr.get('type')}")

    print("\n" + "=" * 60)
    print("Testing Get Checkout")
    print("=" * 60)

    # Test case 4: Get checkout - success path
    print("\n[TEST 4] Get checkout (success):")
    request_3 = {
        "id": result_1['id']
    }

    try:
        result_3 = await get_checkout(request_3["id"], MockContext())
        print("✓ Success!")
        print(f"  ID: {result_3['id']}")
        print(f"  Status: {result_3['status']}")
        print(f"  Currency: {result_3['currency']}")
        print(f"  Items: {len(result_3['line_items'])}")
        print(f"  Total: {result_3['totals'][-1]['amount']} cents")

        # Verify it matches the created checkout
        assert result_3['id'] == result_1['id'], f"ID mismatch: {result_3['id']} != {result_1['id']}"
        assert result_3['status'] == 'incomplete', f"Status should be 'incomplete', got '{result_3['status']}'"
        assert result_3['currency'] == 'USD', f"Currency should be 'USD', got '{result_3['currency']}'"
        assert len(result_3['line_items']) == 1, f"Should have 1 item, got {len(result_3['line_items'])}"
        assert len(result_3['totals']) == 3, f"Should have 3 totals, got {len(result_3['totals'])}"

    except Exception as e:
        print(f"✗ Failed: {e}")
        return False

    # Test case 5: Get checkout - multiple items
    print("\n[TEST 5] Get checkout (multiple items):")
    request_4 = {
        "id": result_2['id']
    }

    try:
        result_4 = await get_checkout(request_4["id"], MockContext())
        print("✓ Success!")
        print(f"  ID: {result_4['id']}")
        print(f"  Items: {len(result_4['line_items'])}")

        # Verify counts
        assert result_4['id'] == result_2['id'], "ID mismatch"
        assert len(result_4['line_items']) == 3, f"Should have 3 items, got {len(result_4['line_items'])}"

    except Exception as e:
        print(f"✗ Failed: {e}")
        return False

    # Test case 6: Get checkout - non-existent ID (error path)
    print("\n[TEST 6] Get checkout (non-existent ID - error path):")
    request_5 = {
        "id": "fake_checkout_12345"
    }

    try:
        result_5 = await get_checkout(request_5["id"], MockContext())
        print("✗ Should have failed but didn't!")
        return False
    except ValueError as e:
        print(f"✓ Correctly raised ValueError: {e}")
    except Exception as e:
        print(f"⚠ Raised exception, but wrong type: {type(e).__name__}: {e}")
        return False

    # Test case 7: Get checkout - missing ID (error path)
    print("\n[TEST 7] Get checkout (missing ID - error path):")

    try:
        result_6 = await get_checkout("", MockContext())
        print("✗ Should have failed but didn't!")
        return False
    except ValueError as e:
        print(f"✓ Correctly raised ValueError: {e}")
    except Exception as e:
        print(f"⚠ Raised exception, but wrong type: {type(e).__name__}: {e}")
        return False

    print("\n" + "=" * 60)
    print("All tests passed! ✓")
    print("=" * 60)
    return True


if __name__ == "__main__":
    success = asyncio.run(test_checkout())
    sys.exit(0 if success else 1)
