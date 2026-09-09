#!/usr/bin/env python3
"""Meetup Phase C — open the group's Message composer and dump its structure."""

import json

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9222"
SLUG = "newtechseattle"


def dump_composer(page):
    return page.evaluate(r"""
    () => {
      const textareas = Array.from(document.querySelectorAll('textarea')).map(e => ({
        kind: 'textarea',
        placeholder: e.placeholder || '',
        name: e.name || '',
        value: e.value || ''
      }));
      const inputs = Array.from(document.querySelectorAll('input')).map(e => ({
        kind: 'input',
        type: e.type || '',
        placeholder: e.placeholder || '',
        name: e.name || '',
        value: e.value || ''
      })).filter(x => x.type !== 'hidden');
      const editables = Array.from(document.querySelectorAll('[contenteditable="true"]')).map(e => ({
        kind: 'contenteditable',
        text: (e.innerText || '').slice(0, 60)
      }));
      const buttons = Array.from(document.querySelectorAll('button')).map(b => (b.textContent || '').trim()).filter(Boolean);
      // visible dialog text
      const dialogs = Array.from(document.querySelectorAll('[role="dialog"], [data-testid="modal"], .modal, [class*="modal"]'))
        .map(d => (d.innerText || '').slice(0, 500))
        .filter(t => t && /message|send|subject|to:/i.test(t));
      return { url: location.href, textareas, inputs, editables, buttons: buttons.slice(0, 40), dialogs };
    }
    """)


with sync_playwright() as p:
    b = p.chromium.connect_over_cdp(CDP)
    page = b.contexts[0].pages[0]

    page.goto(f"https://www.meetup.com/{SLUG}/", wait_until="domcontentloaded", timeout=40000)
    page.wait_for_timeout(5000)
    print("page title:", page.title())

    # Click the Message button.
    btn = page.get_by_role("button", name="Message")
    print("message buttons found:", btn.count())
    if btn.count() == 0:
        # fallback: any button with 'message' text
        page.click("button:has-text('Message')")
    else:
        btn.first.click()
    page.wait_for_timeout(4000)

    print(json.dumps(dump_composer(page), indent=2))
