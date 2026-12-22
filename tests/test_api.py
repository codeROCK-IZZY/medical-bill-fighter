import base64

from fastapi.testclient import TestClient

from itemize.api import create_app

client = TestClient(create_app())
H = {"X-Itemize": "1"}
BILL = (
    "Date        Description                         Charges        Pmts/Adjs       Patient Balance\n"
    "05/08/26    ULTRASOUND                          $359.00\n"
    "05/08/26    ULTRASOUND                          $359.00\n"
    "06/02/26    SUMMIT PPO PAYMENT                                 -$300.00\n"
    "            Visit Total                         $718.00        -$300.00        $418.00\n"
    "            Amount Due                                                         $418.00\n"
)


def test_health_and_page() -> None:
    assert client.get("/api/health").json()["ok"] is True
    r = client.get("/")
    assert r.status_code == 200 and "Check a medical bill" in r.text
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]


def test_needs_header() -> None:
    assert client.post("/api/check", json={"text": BILL}).status_code == 403


def test_text_bill_end_to_end() -> None:
    r = client.post(
        "/api/check",
        headers=H,
        json={
            "text": BILL,
            "eob_you_owe": 100,
            "answers": {
                "coverage": "private",
                "care": "emergency",
                "setting": "hospital",
                "provider_in_network": "no",
                "facility_in_network": "yes",
            },
            "household": {"size": 2, "income": 30000},
            "who": {"name": "Pat Doe"},
        },
    )
    assert r.status_code == 200, r.text
    d = r.json()
    codes = {f["code"] for f in d["findings"]}
    assert {"possible_duplicate", "eob_mismatch"} <= codes
    assert d["bill"]["amount_due"] == 41800
    assert any(x["code"] == "nsa_emergency" for x in d["rights"])
    assert d["assistance"]["percent"] == round(100 * 30000 / (15960 + 5680))
    kinds = [x["kind"] for x in d["letters"]]
    assert "dispute" in kinds and "nsa" in kinds
    assert all("Pat Doe" in x["body"] for x in d["letters"])


def test_rejects_bad_input() -> None:
    assert client.post("/api/check", headers=H, json={}).status_code == 400
    assert client.post("/api/check", headers=H, json={"file": "not base64!!"}).status_code == 400
    junk = base64.b64encode(b"\x00\x01\x02 binary junk \xff\xfe").decode()
    assert client.post("/api/check", headers=H, json={"file": junk}).status_code == 400
    assert client.post("/api/check", headers=H, json={"text": BILL, "household": {"size": 0}}).status_code == 422
