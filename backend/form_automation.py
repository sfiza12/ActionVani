
from playwright.sync_api import sync_playwright
from pathlib import Path

with sync_playwright() as p:

    browser = p.chromium.launch(headless=False)
    page = browser.new_page()

    # Open our local HTML form
    form_path = Path(__file__).parent / "test_form.html"
    page.goto(form_path.as_uri())

    # Fill the form automatically
    page.locator("#name").fill("Fiza Salman")
    page.locator("#dob").fill("2006-03-15")
    page.locator("#gender").select_option("female")
    page.locator("#agreement").check()

    # Verify the entered information
    print("Name:", page.locator("#name").input_value())
    print("Date of Birth:", page.locator("#dob").input_value())
    print("Gender:", page.locator("#gender").input_value())
    print("Agreement:", page.locator("#agreement").is_checked())

    # Submit the form
    page.get_by_role("button", name="Submit").click()

    # Verify submission result
    print("Result:", page.locator("#result").inner_text())

    input("Press Enter to close the browser...")

    browser.close()
