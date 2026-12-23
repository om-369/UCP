#!/usr/bin/env python3
"""Test update_checkout, complete_checkout and cancel_checkout without MCP session overhead."""

import asyncio
import sys

sys.path.insert(0, '.')

from mcp_server import create_checkout, update_checkout, complete_checkout, cancel_checkout


class MockContext:
    """Mock MCP Context for testing."""

    async def info(self, msg: str):
        print(f"[CTX] {msg}")


async def test_checkout_lifecycle():

    print("=" * 60)
    print("Testing Checkout Lifecycle (update / complete / cancel)")
    print("=" * 60)

    # Create a checkout to update/complete/cancel.
    create_request = {
        "line_items": [
            {"item": {"id": "WIDGET-001"}, "quantity": 1}
        ]
    }
    created = await create_checkout(create_request, MockContext())
    checkout_id = created['id']
    assert created['status'] == 'incomplete'

    # Test case 1: update_checkout without buyer keeps it incomplete.
    print("\n[TEST 1] Update checkout (line items only):")
    update_body_1 = {
        "line_items": [
            {"item": {"id": "WIDGET-001"}, "quantity": 2},
            {"item": {"id": "WIDGET-002"}, "quantity": 1}
        ]
    }
    try:
        result_1 = await update_checkout(checkout_id, update_body_1, MockContext())
        print("Success!")
        print(f"  Status: {result_1['status']}")
        print(f"  Items: {len(result_1['line_items'])}")
        assert result_1['id'] == checkout_id
        assert result_1['status'] == 'incomplete'
        assert len(result_1['line_items']) == 2
    except Exception as e:
        print(f"Failed: {e}")
        return False

    # Test case 2: update_checkout with buyer moves to ready_for_complete.
    print("\n[TEST 2] Update checkout (with buyer -> ready_for_complete):")
    update_body_2 = {
        "line_items": [
            {"item": {"id": "WIDGET-001"}, "quantity": 2},
            {"item": {"id": "WIDGET-002"}, "quantity": 1}
        ],
        "buyer": {"email": "shopper@example.com", "first_name": "Ada"}
    }
    try:
        result_2 = await update_checkout(checkout_id, update_body_2, MockContext())
        print("Success!")
        print(f"  Status: {result_2['status']}")
        print(f"  Buyer: {result_2.get('buyer')}")
        assert result_2['status'] == 'ready_for_complete'
        assert result_2['buyer']['email'] == 'shopper@example.com'
    except Exception as e:
        print(f"Failed: {e}")
        return False

    # Test case 3: update_checkout - missing ID (error path)
    print("\n[TEST 3] Update checkout (missing ID - error path):")
    try:
        await update_checkout("", {"line_items": []}, MockContext())
        print("Should have failed but didn't!")
        return False
    except ValueError as e:
        print(f"Correctly raised ValueError: {e}")

    # Test case 4: complete_checkout without payment (error path)
    print("\n[TEST 4] Complete checkout (missing payment - error path):")
    try:
        await complete_checkout(checkout_id, {}, MockContext())
        print("Should have failed but didn't!")
        return False
    except ValueError as e:
        print(f"Correctly raised ValueError: {e}")

    # Test case 5: complete_checkout - success path
    print("\n[TEST 5] Complete checkout (success):")
    complete_payment = {"payment": {"instrument": {"type": "mock_instrument"}}}
    try:
        result_5 = await complete_checkout(checkout_id, complete_payment, MockContext())
        print("Success!")
        print(f"  Status: {result_5['status']}")
        print(f"  Order: {result_5.get('order')}")
        assert result_5['status'] == 'completed'
        assert result_5['order']['id']
    except Exception as e:
        print(f"Failed: {e}")
        return False

    # Test case 6: complete_checkout again - not ready (error path, already completed)
    print("\n[TEST 6] Complete checkout again (already completed - error path):")
    try:
        await complete_checkout(checkout_id, complete_payment, MockContext())
        print("Should have failed but didn't!")
        return False
    except ValueError as e:
        print(f"Correctly raised ValueError: {e}")

    # Test case 7: cancel_checkout on a completed checkout (error path)
    print("\n[TEST 7] Cancel checkout (already completed - error path):")
    try:
        await cancel_checkout(checkout_id, MockContext())
        print("Should have failed but didn't!")
        return False
    except ValueError as e:
        print(f"Correctly raised ValueError: {e}")

    # Test case 8: cancel_checkout - success path on a fresh checkout
    print("\n[TEST 8] Cancel checkout (success):")
    created_2 = await create_checkout(create_request, MockContext())
    try:
        result_8 = await cancel_checkout(created_2['id'], MockContext())
        print("Success!")
        print(f"  Status: {result_8['status']}")
        assert result_8['status'] == 'canceled'
    except Exception as e:
        print(f"Failed: {e}")
        return False

    # Test case 9: cancel_checkout - non-existent ID (error path)
    print("\n[TEST 9] Cancel checkout (non-existent ID - error path):")
    try:
        await cancel_checkout("fake_checkout_99999", MockContext())
        print("Should have failed but didn't!")
        return False
    except ValueError as e:
        print(f"Correctly raised ValueError: {e}")

    print("\n" + "=" * 60)
    print("All lifecycle tests passed!")
    print("=" * 60)
    return True


if __name__ == "__main__":
    success = asyncio.run(test_checkout_lifecycle())
    sys.exit(0 if success else 1)
