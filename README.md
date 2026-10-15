# Automation Clipboard

A personal service-call workflow tool built to reduce repetitive data entry when creating appliance-repair appointments. It combines a browser-based **Service Clipboard** with local Python/Selenium automation to transfer customer and job details into an existing service-management website, then prepare a technician update in Slack.

> **Personal-use project:** This repository reflects one specific workflow and depends on access to the relevant company systems. It is not a plug-and-play product for other businesses.

## What it does

- **Service Clipboard form** — collect customer details, contact information, service address, appliance/problem description, service type, technician, appointment date, time window, and notes in one place.
- **Per-field copy and “Copy all”** — quickly copy individual values or a formatted summary for manual use.
- **Quick Save and local lists** — save clipboard entries and use the History / In Progress views in the page.
- **Voice input** — use browser speech recognition to transcribe spoken details, then apply the transcript to the workflow.
- **Address helper** — an AI chat helper can format an address from a natural-language description.
- **Availability lookup** — enter a ZIP code and date, then use the local Selenium process to check availability through the configured browser workflow and display the returned time windows.
- **One-click RUN automation** — read the clipboard form, open the service-management order workflow, fill customer and appointment fields, and continue through order creation.
- **Failure feedback** — show an in-page warning and play an alert if order creation fails, instead of proceeding to the Slack step.
- **Technician Slack handoff** — after a successful order, look up the order number and send a prepared message to the mapped technician channel.

The exact fields, service mappings, technician mappings, and target pages are tailored to the original workflow.

## How the project is structured

| File | Purpose |
| --- | --- |
| `automationsystem/appautomation.html` | Front-end form and interaction logic: clipboard fields, copy/save/history features, voice input, address helper, availability UI, and RUN button. |
| `launch.py` | Local HTTP launcher on `127.0.0.1:5000`. Starts automation processes and exposes availability results to the front end. |
| `script.py` | Main Selenium workflow. Reads the Service Clipboard tab, fills the order/customer flow, checks whether order creation succeeded, finds the order number, returns to the clipboard, and sends the technician Slack message. |
| `availability_api.py` | Selenium-based availability workflow. Uses the supplied ZIP/date/mode/technician inputs, interacts with the configured browser pages, and writes availability results to JSON. |
| `free_windows.json` | Runtime result file shared by the availability process and the front end. It may contain example or stale data in the repository; treat live results as valid only after a fresh successful lookup. |
| `tempCodeRunnerFile.py` | A temporary duplicate of the availability script. It appears to be an editor-generated file rather than a required application component. |

**Current repository caveat:** `launch.py` also tries to start `smart_assign.py` through `/run-smart-assign`, but that file is not present in the current repository tree. That specific route will not work until the file is added or the route is removed/updated. The regular `/run` route uses `script.py`.

## How the workflow fits together

```text
Service Clipboard page
        |
        | Click RUN
        v
Local launcher (127.0.0.1:5000)
        |
        | Starts script.py
        v
Existing Chrome session (remote debugging on port 9222)
        |
        | Read form values and create the service order
        v
Service-management website
        |
        | Verify creation and find order number
        v
Return to clipboard page -> send prepared technician message in Slack
```

Availability lookup uses a separate route through the same local launcher:

1. The page submits the ZIP code, date, mode, and optional technician selection.
2. `launch.py` passes these values to `availability_api.py` through environment variables.
3. The script uses the connected Chrome session to interact with the configured pages.
4. Results are written to `free_windows.json` and read by the page for display.

The Python process controls an **already-running Chrome session**; it does not create an independent logged-in browser profile. The target websites must be reachable and the session must already be authenticated.

## Requirements

- Windows is the expected environment for the current workflow (the main script uses the Windows `winsound` module for its failure alert).
- Python 3.10+ is a reasonable starting point; use a version compatible with your installed Selenium release.
- Google Chrome.
- Python packages:
  - `selenium`
  - `pytz`
- Valid access to the service-management website and Slack workspace/channels used by the workflow.
- API credentials for the optional AI helpers, configured securely (see **Security** below).

There is no `requirements.txt` in the current repository. Install the Python dependencies manually:

```powershell
py -m pip install selenium pytz
```

Selenium Manager can often resolve the matching ChromeDriver automatically when Chrome and Selenium are installed correctly.

## Running locally

### 1. Start Chrome with remote debugging enabled

The scripts connect to `127.0.0.1:9222`. Close any Chrome instance using the same profile first, then launch a dedicated automation profile. On Windows, a command can look like this (adjust the Chrome executable path if needed):

```powershell
& "$env:ProgramFiles\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir="$env:LOCALAPPDATA\ChromeAutomationProfile"
```

If Chrome is installed under a different path, update the executable path. Sign in to the required service-management website and Slack in this dedicated profile. Do not use this debugging profile for sensitive personal browsing.

### 2. Open the Service Clipboard page

Open `automationsystem/appautomation.html` in Chrome or open the deployed page if you have access to it. Keep the page open in the same Chrome session that was launched with remote debugging. The automation searches open tabs for the clipboard form.

### 3. Start the local launcher

From the repository root:

```powershell
py launch.py
```

The launcher listens on `http://127.0.0.1:5000`. Keep this terminal running while using the local controls.

### 4. Use the workflow

- Fill in the customer and service details on the clipboard page.
- Confirm the appointment date, start/end time, service type, and technician before running automation.
- Click **RUN** to start the customer/order workflow.
- Watch the browser and launcher terminal. Review the result in the service-management system.
- Use the availability section only after the local launcher is running; availability depends on the current browser session and configured external pages.

**Important:** This automation can create real customer/order records and send real Slack messages. Review all fields before clicking RUN. Test only with approved test data when possible.

## AI and browser features

The front end contains optional integrations for:

- **Gemini** for the address-formatting helper.
- **Groq** for extracting structured details from the voice transcript.
- **Browser speech recognition** for speech-to-text. Availability depends on browser support and permissions.

The HTML currently contains hard-coded API credential values. They are intentionally not reproduced here. Since the repository is public, treat those credentials as exposed: revoke/rotate them with the relevant providers, then move secrets out of the HTML and into a safer configuration or server-side endpoint before continuing to use those integrations. A key embedded in browser JavaScript cannot be kept secret from users.

## Important security and privacy notes

- This tool processes customer names, phone numbers, email addresses, service addresses, appliance details, appointment times, and internal notes. Use it only in an environment where you are authorized to process that information.
- Do not commit real customer data, session cookies, access tokens, or API keys.
- The current front end calls a local launcher at `127.0.0.1:5000`. The launcher binds to loopback, but the current CORS handler allows requests from any origin. Do not expose the launcher to the public internet; consider restricting allowed origins and adding request validation.
- The workflow depends on specific page selectors and external website behavior. Website changes, expired sessions, browser updates, or network issues may cause a step to fail.
- Verify that an order was actually created before assuming the automation succeeded. The script includes a failure check, but human review remains important.
- Technician names, Slack channel mappings, and business-specific field rules are hard-coded in the scripts. Review them before adapting the project for another environment.

## Known limitations / cleanup opportunities

- `smart_assign.py` is referenced by the launcher but missing from the current repository.
- `tempCodeRunnerFile.py` appears to duplicate `availability_api.py`; remove it after confirming it is not needed for your local workflow.
- The repository has no dependency lockfile or `requirements.txt`.
- AI keys should be rotated and moved out of client-side code.
- The availability workflow relies on Selenium and the current structure of the external pages, so it may need maintenance when those pages change.
- The checked-in `free_windows.json` may reflect an old run, not current availability.

## Technology

- HTML, CSS, JavaScript
- Python
- Selenium WebDriver
- Local HTTP server using Python's `http.server`
- Gemini API and Groq API for optional AI-assisted input
- Browser speech recognition
- Chrome remote debugging
- Netlify for the front-end deployment (the Python automation still runs locally)

## Project intent

This started as a practical personal automation: reduce repetitive copy/paste and form filling during appointment booking, keep job details organized in one place, and reduce the manual steps between creating an order and notifying the assigned technician. It is built around an existing workflow rather than intended as a general-purpose appointment platform.

---

**Disclaimer:** This is an unofficial personal-use automation. It is not affiliated with or endorsed by the providers of the service-management system, Slack, Google, Gemini, Groq, Selenium, or Netlify. Make sure your use complies with your employer's policies and each service's terms.
