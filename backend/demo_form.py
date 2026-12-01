
from pathlib import Path
import json

from browser import (
    BrowserManager,
    NavigationManager,
    SecurityPolicy,
    DOMExtractor,
    FormFiller,
    FormValidator,
)

# Locate the local HTML test form
form_path = Path(__file__).parent / "test_form.html"

# Allow file access only for this local test
policy = SecurityPolicy(allow_file_scheme=True)

# Launch a visible Chromium browser
with BrowserManager(headless=False, slow_mo=500) as manager:

    page = manager.new_page()

    # Navigate to the local form
    navigator = NavigationManager(security_policy=policy)
    navigation_result = navigator.navigate(page, form_path.as_uri())

    print("\n1. NAVIGATION RESULT")
    print(navigation_result)

    if not navigation_result.success:
        raise RuntimeError("Could not open the test form")

    # Extract form structure
    extractor = DOMExtractor(page)
    fields = extractor.extract_fields()

    print("\n2. EXTRACTED FORM FIELDS")
    print(json.dumps(fields, indent=2))

    # Check the form before filling
    validator = FormValidator(page)

    before = validator.validate(fields)

    print("\n3. VALIDATION BEFORE FILLING")
    print(json.dumps(before, indent=2))

    # Sample information
    requested_values = {
        "name": "Asha Rao",
        "dob": "2002-04-23",
        "gender": "female",
        "agreement": True,
    }

    # Fill supported fields
    filler = FormFiller(page)
    fill_result = filler.fill_fields(fields, requested_values)

    print("\n4. FORM FILLING RESULT")
    print(json.dumps(fill_result, indent=2))

    # Validate after filling
    after = validator.validate(fields, requested_values)

    print("\n5. VALIDATION AFTER FILLING")
    print(json.dumps(after, indent=2))

    print("\nDemo completed. No submit button was clicked.")

    input("\nPress ENTER to close the browser...")
