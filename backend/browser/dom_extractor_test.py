
from playwright.sync_api import sync_playwright
from pathlib import Path
import json

with sync_playwright() as p:

    browser = p.chromium.launch(headless=False)
    page = browser.new_page()

    # Open our local test form
    form_path = Path(__file__).parent.parent / "test_form.html"
    page.goto(form_path.as_uri())

    # Extract all form elements
    fields = page.locator("input, select, textarea").evaluate_all("""
        elements => elements.map(element => {

            const label = element.labels?.[0]?.innerText.trim()
                || element.getAttribute("aria-label")
                || element.name
                || element.id;

            return {
                label: label,
                id: element.id,
                name: element.name,
                type: element.type,
                required: element.required,
                options: element.tagName === "SELECT"
                    ? Array.from(element.options).map(option => ({
                        text: option.text,
                        value: option.value
                    }))
                    : []
            };
        })
    """)

    # Display extracted information
    result = {"fields": fields}

    print(json.dumps(result, indent=4))

    input("Press Enter to close the browser...")

    browser.close()
