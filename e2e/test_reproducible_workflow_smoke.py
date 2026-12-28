"""Browser smoke test verifying Admin Settings published preview and AA workflow routing."""
import json
import os
import urllib.request
import urllib.error
import http.cookiejar
from pathlib import Path

from playwright.sync_api import sync_playwright

API_URL = os.getenv("E2E_API_URL", "http://localhost:8000").rstrip("/")
UI_URL = os.getenv("E2E_UI_URL", "http://localhost:5173").rstrip("/")
SCREENSHOT_DIR = Path(os.getenv("E2E_SCREENSHOT_DIR", "e2e/reports"))


def api_login(email: str, password: str = "password"):
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    req = urllib.request.Request(
        f"{API_URL}/api/auth/login",
        data=json.dumps({"email": email, "password": password}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener.open(req) as resp:
        return opener, json.loads(resp.read().decode("utf-8"))


def api_json(opener, method: str, path: str, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(f"{API_URL}{path}", data=data, headers=headers, method=method)
    try:
        with opener.open(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")


def api_multipart(opener, path: str, fields: dict, file_field: tuple):
    boundary = "----NPFSCISmokeBoundary"
    lines = []
    for k, v in fields.items():
        lines.extend([f"--{boundary}".encode(), f'Content-Disposition: form-data; name="{k}"'.encode(), b"", str(v).encode("utf-8")])
    fname, fbytes, fmime = file_field
    lines.extend([
        f"--{boundary}".encode(),
        f'Content-Disposition: form-data; name="attachment"; filename="{fname}"'.encode(),
        f"Content-Type: {fmime}".encode(),
        b"",
        fbytes,
        f"--{boundary}--".encode(),
        b"",
    ])
    req = urllib.request.Request(
        f"{API_URL}{path}",
        data=b"\r\n".join(lines),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with opener.open(req) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def ui_login(page, email: str, password: str = "password"):
    page.goto(f"{UI_URL}/login", wait_until="networkidle")
    page.fill('input[type="email"], input[name="email"]', email)
    page.fill('input[type="password"], input[name="password"]', password)
    page.click('button[type="submit"]')
    page.wait_for_url(lambda url: "/login" not in url, timeout=15000)


def navigate_spa(page, path: str):
    """Navigate client-side via React Router links so RefreshRedirect on hard reload does not bounce to /home."""
    def _open_drawer_if_needed():
        if page.locator('button[aria-label="Open navigation menu"]').count() > 0:
            btn = page.locator('button[aria-label="Open navigation menu"]').first
            if btn.is_visible():
                btn.click()

    if page.locator(f'a[href="{path}"]').count() > 0:
        page.locator(f'a[href="{path}"]').first.evaluate("el => el.click()")
        page.wait_for_load_state("networkidle")
        return

    if path == "/admin/settings":
        if page.locator('a[href="/dashboard"]').count() > 0 and page.locator('a[href="/admin/settings"]').count() == 0:
            page.locator('a[href="/dashboard"]').first.evaluate("el => el.click()")
            page.wait_for_load_state("networkidle")
        _open_drawer_if_needed()
        if page.locator('a[href="/admin/settings"]').count() == 0:
            page.screenshot(path=str(SCREENSHOT_DIR / "failure_nav.png"), full_page=True)
            hrefs = [a.get_attribute("href") for a in page.locator("a").all()]
            raise AssertionError(f"Settings link not found on {page.url}; links={hrefs}")
        page.locator('a[href="/admin/settings"]').first.evaluate("el => el.click()")
        page.wait_for_load_state("networkidle")
        return

    if path.startswith("/administrative-approvals/"):
        if page.locator('a[href="/administrative-approvals"]').count() == 0:
            if page.locator('a[href="/dashboard"]').count() > 0:
                page.locator('a[href="/dashboard"]').first.evaluate("el => el.click()")
                page.wait_for_load_state("networkidle")
            _open_drawer_if_needed()
        page.locator('a[href="/administrative-approvals"]').first.evaluate("el => el.click()")
        try:
            page.wait_for_url(lambda url: "/administrative-approvals" in url, timeout=8000)
        except Exception:
            _open_drawer_if_needed()
            page.locator('a[href="/administrative-approvals"]:visible').first.click()
            page.wait_for_url(lambda url: "/administrative-approvals" in url, timeout=10000)
        page.wait_for_load_state("networkidle")
        if "/administrative-approvals" not in page.url:
            page.locator('a[href="/administrative-approvals"]').first.evaluate("el => el.click()")
            page.wait_for_url(lambda url: "/administrative-approvals" in url, timeout=10000)
            page.wait_for_load_state("networkidle")
        try:
            page.wait_for_selector(f'a[href="{path}"]', timeout=15000)
        except Exception:
            page.screenshot(path=str(SCREENSHOT_DIR / "failure_aa_list.png"), full_page=True)
            txt = " | ".join(line.strip() for line in page.locator("body").inner_text().splitlines()[:12] if line.strip())
            raise AssertionError(f"Missing {path} on {page.url}; body={txt[:350]}")
        page.locator(f'a[href="{path}"]').first.evaluate("el => el.click()")
        page.wait_for_load_state("networkidle")
        return

    _open_drawer_if_needed()
    page.locator(f'a[href="{path}"]').first.evaluate("el => el.click()")
    page.wait_for_load_state("networkidle")


def run_smoke():
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()

        # 1. Verify Admin Settings Published Preview for GeM 3L CSE CAPEX
        ui_login(page, "admin@nitt.edu")
        navigate_spa(page, "/admin/settings")
        page.wait_for_selector("#filter-purchase-type", timeout=15000)
        proc_select = page.locator("div:has(> label:text-is('Procurement Method')) select").first
        gem_opt = proc_select.locator("option", has_text="GeM").first
        gem_val = gem_opt.get_attribute("value")
        if gem_val:
            proc_select.select_option(gem_val)
        page.select_option("#filter-purchase-type", "others")
        capex_opt = page.locator('#filter-source-of-fund option', has_text="CAPEX").first
        capex_val = capex_opt.get_attribute("value")
        if capex_val:
            page.select_option("#filter-source-of-fund", capex_val)

        page.locator('select[aria-label="Preview module"]').select_option("aa")
        cse_opt = page.locator('select[aria-label="Preview department"] option', has_text="CSE").first
        cse_val = cse_opt.get_attribute("value")
        if cse_val:
            page.locator('select[aria-label="Preview department"]').select_option(cse_val)
        page.locator('input[aria-label="Preview amount"]').fill("300000")
        page.get_by_role("button", name="Run Preview").click()

        page.wait_for_selector("text=Published Preview", timeout=10000)
        preview_box = page.locator("div.bg-slate-50", has_text="Published Preview").first
        preview_text = preview_box.inner_text()
        for expected in ("HOD", "Dean P&D", "Director"):
            assert expected in preview_text, f"Missing '{expected}' in preview: {preview_text}"
        assert ("Associate Dean P&D" in preview_text or "ADPD" in preview_text), f"Missing ADPD in preview: {preview_text}"
        assert "Internal Auditor" not in preview_text, f"Unexpected IA in preview: {preview_text}"
        page.screenshot(path=str(SCREENSHOT_DIR / "admin_preview_3l.png"), full_page=True)
        print("Verified Admin Settings Published Preview: HOD -> Associate Dean P&D -> Dean P&D -> Director")

        # 2. Create fresh matching 3L GeM CSE CAPEX budget & AA, then verify Pending With in UI
        dean_op, _ = api_login("dean.pd@nitt.edu")
        hod_op, _ = api_login("hod.cse@nitt.edu")
        pi_op, pi_u = api_login("faculty.cse@nitt.edu")
        adpd_op, _ = api_login("vg.pd@nitt.edu")
        ia_op, _ = api_login("ia@nitt.edu")
        dir_op, _ = api_login("director@nitt.edu")

        _, depts = api_json(dean_op, "GET", "/api/admin/departments")
        cse_id = next(d["id"] for d in depts if d["short_code"] == "CSE")
        _, fys = api_json(dean_op, "GET", "/api/admin/financial-years")
        fy_id = next(f["id"] for f in fys if f["is_active"])
        _, facs = api_json(hod_op, "GET", "/api/budget/all-faculties")
        experts = [f["id"] for f in facs if f.get("department_id") == cse_id and f["id"] != pi_u["id"]][:2]

        dummy_pdf = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
        st_b, b = api_multipart(
            dean_op,
            "/api/admin/budget",
            {
                "department_id": cse_id,
                "financial_year_id": fy_id,
                "source_of_fund": "CAPEX",
                "item_name": "CI Reproducible Smoke 3L GeM",
                "category": "computer",
                "unit_cost": "300000",
                "quantity": "1",
                "file_no": "AUTO",
                "remarks": "CI browser smoke test",
            },
            ("ci.pdf", dummy_pdf, "application/pdf"),
        )
        assert st_b == 200, b
        bid, fno = b["id"], b["file_no"]
        assert api_json(hod_op, "POST", f"/api/budget/files/{bid}/committee", {
            "allocated_initiator_id": pi_u["id"],
            "nominee_ids": experts,
            "expert1_id": experts[0],
            "expert2_id": experts[1],
        })[0] == 200

        st_aa, aa = api_json(pi_op, "POST", "/api/administrative-approvals", {
            "budget_file_id": bid,
            "quantity": 1,
            "item_description": "CI Reproducible Smoke 3L GeM",
            "gst_rate": 0.0,
            "mode_of_procurement": "GeM",
            "sub_procurement_method": "gem",
            "justification": "CI smoke verification",
            "item_category": "Assets",
            "stock_availability": "No",
            "generic_specification_declaration": True,
            "total_cost": 300000.0,
            "gst_amount": 0.0,
            "nominee_ids": experts,
        })
        assert st_aa == 200, aa
        aa_id = aa["id"]

        # Verify UI shows Pending with HOD for HoD
        ctx_hod = browser.new_context(viewport={"width": 1440, "height": 900})
        p_hod = ctx_hod.new_page()
        ui_login(p_hod, "hod.cse@nitt.edu")
        navigate_spa(p_hod, f"/administrative-approvals/{aa_id}")
        p_hod.wait_for_selector("text=Pending with HOD", timeout=15000)
        p_hod.screenshot(path=str(SCREENSHOT_DIR / "aa_pending_hod.png"), full_page=True)
        ctx_hod.close()

        # Progress HOD -> ADPD -> Dean P&D, verify Pending with Director in UI & IA blocked
        for lbl, op in [("HOD", hod_op), ("ADPD", adpd_op), ("Dean P&D", dean_op)]:
            st_a, res_a = api_json(op, "POST", f"/api/administrative-approvals/{aa_id}/action", {"action": "Recommend & Forward", "remarks": lbl})
            assert st_a == 200, f"{lbl} failed: {st_a} {res_a}"

        st_ia, _ = api_json(ia_op, "POST", f"/api/administrative-approvals/{aa_id}/action", {"action": "Approve", "remarks": "IA blocked"})
        assert st_ia == 403, f"Expected IA 403, got {st_ia}"

        ctx_dir = browser.new_context(viewport={"width": 1440, "height": 900})
        p_dir = ctx_dir.new_page()
        ui_login(p_dir, "director@nitt.edu")
        navigate_spa(p_dir, f"/administrative-approvals/{aa_id}")
        p_dir.wait_for_selector("text=Pending with Director", timeout=15000)
        p_dir.screenshot(path=str(SCREENSHOT_DIR / "aa_pending_director.png"), full_page=True)
        ctx_dir.close()

        st_dir, _ = api_json(dir_op, "POST", f"/api/administrative-approvals/{aa_id}/action", {"action": "Approve", "remarks": "Director ok"})
        assert st_dir == 200
        _, aa_end = api_json(pi_op, "GET", f"/api/administrative-approvals/{aa_id}")
        assert aa_end["status"] == "Administrative Approval Granted"
        assert aa_end["budget_info"]["file_no"] == fno
        print(f"Verified AA ID={aa_id} ({fno}): Pending with HOD -> ADPD -> Dean P&D -> Pending with Director -> Administrative Approval Granted")

        browser.close()


if __name__ == "__main__":
    try:
        run_smoke()
    except Exception as exc:
        import traceback
        tb = traceback.extract_tb(exc.__traceback__)
        frames = [f"{Path(f.filename).name}:{f.lineno}" for f in tb if "test_reproducible_workflow_smoke" in f.filename]
        msg = " | ".join(line.strip() for line in str(exc).splitlines()[:5] if line.strip())
        print(f"::error title=SmokeFailure::{' -> '.join(frames)} :: {type(exc).__name__}: {msg}")
        raise
