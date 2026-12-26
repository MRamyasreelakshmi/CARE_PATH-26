"""Record a full automated CarePath walkthrough demo video using Playwright Python.

Run with CarePath live at http://127.0.0.1:8000:
    C:\\Users\\ramya\\anaconda3\\python.exe scripts\\record_demo.py

Saves the recorded video to:
    demo_videos/carepath_demo.webm
"""
import os
import shutil
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE_URL = os.getenv("CAREPATH_URL", "http://127.0.0.1:8000")
OUT_DIR = Path(__file__).resolve().parents[1] / "demo_videos"
FINAL_VIDEO = OUT_DIR / "carepath_demo.webm"
VIEWPORT = {"width": 1280, "height": 720}


def step(msg: str):
    print(f"[DEMO] {msg}", flush=True)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tmp_dir = OUT_DIR / "_tmp"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, slow_mo=220)
        context = browser.new_context(
            viewport=VIEWPORT,
            record_video_dir=str(tmp_dir),
            record_video_size=VIEWPORT,
        )
        page = context.new_page()

        # 1. Login screen
        step("Opening CarePath login screen")
        page.goto(BASE_URL, wait_until="networkidle")
        page.wait_for_timeout(2400)

        # 2. Sign in as Admin
        step("Signing in as Admin via quick demo button")
        page.get_by_role("button", name="Admin All stages").click()
        page.wait_for_selector("header.header")
        page.wait_for_timeout(1600)

        # Reset demo state so video is repeatable
        step("Loading fresh 3-patient demo scenario")
        page.get_by_role("button", name="Load Demo").click()
        page.wait_for_timeout(2200)

        # 3. Stage 1: Reach — enter fictional patient, assign available ambulance & find best hospitals
        step("Filling emergency request for fictional patient Priya Sharma + ambulance")
        name_input = page.locator("label.field:has-text('Patient Name') input")
        name_input.fill("Priya Sharma")
        page.locator("label.field:has-text('Age') input").fill("52")
        amb_select = page.locator("label.field:has-text('Assign Available Ambulance') select")
        if amb_select.locator("option").count() > 1:
            amb_select.select_option(index=1)
        page.get_by_role("button", name="Find Best Hospitals").click()
        page.wait_for_selector(".option-card.top", timeout=15000)
        page.wait_for_timeout(1200)
        page.evaluate("window.scrollTo({top: 380, behavior: 'smooth'})")
        page.wait_for_timeout(2400)

        # Preview alternate route if available, then return to #1 and dispatch
        preview_btns = page.get_by_role("button", name="Preview Route")
        if preview_btns.count() > 0:
            step("Previewing alternate hospital route on map")
            preview_btns.first.click()
            page.wait_for_timeout(1800)

        step("Holding bed & dispatching ambulance to #1 Best Match")
        page.locator(".option-card.top button:has-text('Hold Bed')").click()
        page.wait_for_timeout(2200)

        # 4. Ambulance Crew tab
        step("Opening Ambulance Crew mobile dashboard")
        page.get_by_role("button", name="Ambulance Crew").click()
        page.wait_for_timeout(1600)
        ping_btns = page.get_by_role("button", name="Ping Simulated GPS (+25%)")
        if ping_btns.count() > 0:
            step("Sending simulated GPS ping")
            ping_btns.first.click()
            page.wait_for_timeout(1800)

        # 5. Stage 2: Wait (Hospital Ops)
        step("Opening 2 · Wait (Hospital Ops)")
        page.locator("nav.tabs button:has-text('2 · Wait')").click()
        page.wait_for_timeout(1800)
        page.evaluate("window.scrollTo({top: 420, behavior: 'smooth'})")
        page.wait_for_timeout(1800)
        page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
        page.wait_for_timeout(600)

        # 6. Stage 3: Recover (Alerts)
        step("Opening 3 · Recover (Alerts)")
        page.locator("nav.tabs button:has-text('3 · Recover')").click()
        page.wait_for_timeout(1400)
        kavitha = page.locator("tr.visit-row:has-text('Kavitha')")
        if kavitha.count() > 0:
            kavitha.first.click()
            page.wait_for_timeout(1800)
        page.evaluate("window.scrollTo({top: 420, behavior: 'smooth'})")
        page.wait_for_timeout(2000)

        # Escalate alert & open printable summary modal briefly
        esc_btns = page.get_by_role("button", name="Escalate")
        if esc_btns.count() > 0:
            step("Escalating High alert to L2 Charge Nurse")
            esc_btns.first.click()
            page.wait_for_timeout(1600)

        page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
        page.wait_for_timeout(600)
        print_btns = page.get_by_role("button", name="Print Discharge Summary")
        if print_btns.count() > 0:
            step("Opening printable Discharge Summary modal")
            print_btns.first.click()
            page.wait_for_timeout(2200)
            page.get_by_role("button", name="Close").click()
            page.wait_for_timeout(700)

        # 7. Patients Directory
        step("Opening Patients directory")
        page.locator("nav.tabs button:has-text('Patients')").click()
        page.wait_for_timeout(1600)

        # 8. Audit & FHIR R4
        step("Opening Audit & FHIR tab and previewing FHIR R4 Bundle")
        page.locator("nav.tabs button:has-text('Audit & FHIR')").click()
        page.wait_for_timeout(1000)
        page.get_by_role("button", name="Preview Bundle").click()
        page.wait_for_timeout(1600)
        page.get_by_role("button", name="Validate (Dry Run)").click()
        page.wait_for_timeout(1600)
        page.evaluate("window.scrollTo({top: 460, behavior: 'smooth'})")
        page.wait_for_timeout(1800)
        page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")

        # 9. Analytics & Ops
        step("Opening Analytics & Ops tab")
        page.locator("nav.tabs button:has-text('Analytics & Ops')").click()
        page.wait_for_timeout(1800)
        page.evaluate("window.scrollTo({top: 520, behavior: 'smooth'})")
        page.wait_for_timeout(2000)
        page.evaluate("window.scrollTo({top: 1050, behavior: 'smooth'})")
        page.wait_for_timeout(2200)

        # Finish cleanly on Analytics & Ops without extra jump
        video_path = page.video.path()
        context.close()
        browser.close()

    if FINAL_VIDEO.exists():
        FINAL_VIDEO.unlink()
    shutil.move(video_path, FINAL_VIDEO)
    shutil.rmtree(tmp_dir, ignore_errors=True)
    size_mb = FINAL_VIDEO.stat().st_size / (1024 * 1024)
    print(f"\nSaved demo video: {FINAL_VIDEO} ({size_mb:.2f} MB)", flush=True)


if __name__ == "__main__":
    main()

