---
name: crm-outbound-call
description: >
    Initiates an outbound call to a customer in the CRM. Use when the user
    asks to call / dial / 外呼 / 拨打 a specific customer by ID. Locates the
    customer card, opens the dialer, and triggers the call.
version: 0.1.0
sites:
    - host: crm.alibaba.com
businessDomain: customer-service
preconditions:
    - customer-list-loaded
expects:
    - call-initiated
parameters:
    customerId:
        type: string
        required: true
        description: The CRM customer ID to call.
provenance:
    source: human-uploaded
    recordedAt: 2026-05-27T00:00:00Z
    selfVerified: false
---

# Outbound Call Workflow

## When to use

When the user says "拨打/外呼/打电话给客户 X" (or the English equivalent), pick this skill. It assumes the customer list is already loaded and visible.

## Steps

1. Find the customer card by `customerId` in the visible list.
2. Click the card to open the customer's detail panel.
3. Click the dial button to start the outbound call.

## Notes

This is a Phase 1 demo skill. The `atoms.json` shipped alongside contains placeholder locators only — real production atoms come from an Explorer recording session against the actual CRM. Replace the locators before relying on this in a live demo.
