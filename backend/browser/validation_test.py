
from playwright.sync_api import sync_playwright
from pathlib import Path
import json

with sync_playwright() as p:

    browser = p.chromium.launch(headless=False)
    page = browser.new_page()

    form_path = Path(__file__).parent.parent / "test_form.html"
    page.goto(form_path.as_uri())

    # STEP 1: Check the form before filling it
    print("\n--- BEFORE FILLING ---")

    initial_results = page.locator(
        "input, select, textarea"
    ).evaluate_all("""
        elements => elements.map(element => ({
            name: element.name,
            required: element.required,
            valid: element.checkValidity(),
            message: element.validationMessage
        }))
    """)

    print(json.dumps(initial_results, indent=4))

    # STEP 2: Fill valid sample information
    page.locator("#name").fill("Test User")
    page.locator("#dob").fill("2000-05-15")
    page.locator("#gender").select_option("female")

    # STEP 3: Validate again
    print("\n--- AFTER FILLING ---")

    final_results = page.locator(
        "input, select, textarea"
    ).evaluate_all("""
        elements => elements.map(element => ({
            name: element.name,
            required: element.required,
            valid: element.checkValidity(),
            message: element.validationMessage
        }))
    """)

    print(json.dumps(final_results, indent=4))

    # STEP 4: Check overall form validity
    form_valid = page.locator(
        "#registrationForm"
    ).evaluate("(form) => form.checkValidity()")

    print("\nOverall form valid:", form_valid)

    input("Press Enter to close...")
    browser.close()
