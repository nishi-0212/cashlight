"""Tests for the pure-Python core. Run with:  python -m unittest discover -s tests -v
(also compatible with pytest)."""
import datetime as dt
import json
import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import ForecastConfig
from app.services import actions, costing, csv_import, discovery, llm, providers
from app.services.forecast import compute_delay_stats, run_forecast
from app.services.zoho import ZohoClient

AS_OF = pd.Timestamp("2026-10-16")


def day(n):
    return AS_OF + pd.Timedelta(days=n)


def history(customer, delays):
    base = pd.Timestamp("2026-01-01")
    return pd.DataFrame([{"customer_id": customer, "due_date": base + pd.Timedelta(days=10 * i),
                          "paid_date": base + pd.Timedelta(days=10 * i + d)} for i, d in enumerate(delays)])


def book():
    inv = pd.DataFrame([
        {"invoice_id": "A", "customer_id": "X", "due_date": day(20), "balance": 800000.0},
        {"invoice_id": "B", "customer_id": "Y", "due_date": day(40), "balance": 400000.0},
    ])
    hist = pd.concat([history("X", [5, 5, 5, 15, 15]), history("Y", [0, 0, 0, 10, 10])], ignore_index=True)
    return inv, hist


def payroll(n, amt=500000.0):
    return pd.DataFrame([{"date": day(n), "amount": amt, "description": "payroll", "deferrable": False}])


class ForecastTests(unittest.TestCase):
    def test_delay_stats(self):
        _, hist = book()
        per, org = compute_delay_stats(hist, ForecastConfig())
        self.assertEqual(per["X"].median, 5.0)
        self.assertEqual(per["X"].p80, 15.0)
        self.assertEqual(per["Y"].median, 0.0)
        self.assertEqual(per["Y"].p80, 10.0)

    def test_reference_case_payroll_day_30(self):
        """Hand-computed: Rs 2L cash, Rs 12L outstanding, Rs 5L payroll on day 30.
        base: A lands day 25 (+8L) -> no crisis.  stressed: A lands day 35 -> day 30 balance -3L, gap 3L."""
        inv, hist = book()
        r = run_forecast(opening_cash=200000, open_invoices=inv, paid_history=hist, outflows=payroll(30), as_of=AS_OF)
        base, stressed, severe = r.scenarios["base"], r.scenarios["stressed"], r.scenarios["severe"]
        self.assertIsNone(base.crisis_day[30])
        self.assertEqual(base.funding_gap[30], 0.0)
        self.assertEqual(base.balances[30], 200000 + 800000 - 500000)
        self.assertEqual(stressed.crisis_day[30], 30)
        self.assertEqual(stressed.crisis_date[30], day(30))
        self.assertEqual(stressed.funding_gap[30], 300000.0)
        self.assertEqual(stressed.balances[35], 500000.0)  # A arrives day 35
        self.assertEqual(severe.crisis_day[60], 30)
        self.assertEqual(severe.balances[49], -300000.0)   # A arrives day 50 (20+15+15)
        self.assertEqual(stressed.driving_invoices[30][0]["invoice_id"], "A")

    def test_payroll_day_7_crisis_in_every_scenario(self):
        inv, hist = book()
        r = run_forecast(opening_cash=200000, open_invoices=inv, paid_history=hist, outflows=payroll(7), as_of=AS_OF)
        for s in ("base", "stressed", "severe"):
            self.assertEqual(r.scenarios[s].crisis_day[30], 7)
            self.assertEqual(r.scenarios[s].funding_gap[30], 300000.0)

    def test_buffer_raises_crisis(self):
        inv, hist = book()
        r = run_forecast(opening_cash=200000, open_invoices=inv, paid_history=hist, outflows=payroll(30), as_of=AS_OF, buffer=600000)
        self.assertEqual(r.scenarios["base"].crisis_day[30], 0)   # already below buffer today
        self.assertEqual(r.scenarios["base"].funding_gap[30], 400000.0)

    def test_horizons_nest(self):
        inv, hist = book()
        # Rs 11L outflow on day 45. Stressed: A lands day 35 (+8L) -> 10L - 11L = -1L on day 45; B lands day 50.
        r = run_forecast(opening_cash=200000, open_invoices=inv, paid_history=hist, outflows=payroll(45, 1100000.0), as_of=AS_OF)
        s = r.scenarios["stressed"]
        self.assertIsNone(s.crisis_day[30])   # outflow is after the 30-day horizon
        self.assertEqual(s.crisis_day[60], 45)
        self.assertEqual(s.funding_gap[60], 100000.0)
        self.assertIsNone(r.scenarios["base"].crisis_day[60])   # base: 14L - 11L = 3L, fine

    def test_overdue_invoice_is_not_assumed_paid_today(self):
        inv = pd.DataFrame([{"invoice_id": "O", "customer_id": "X", "due_date": day(-60), "balance": 100000.0}])
        hist = history("X", [5, 5, 5, 15, 15])
        cfg = ForecastConfig(overdue_grace_days=7)
        r = run_forecast(opening_cash=0, open_invoices=inv, paid_history=hist, outflows=payroll(3, 50000), as_of=AS_OF, cfg=cfg)
        self.assertEqual(r.scenarios["base"].crisis_day[30], 3)
        self.assertEqual(r.scenarios["base"].balances[7], 50000.0)  # receipt on grace day 7

    def test_no_history_uses_prior_and_low_confidence(self):
        inv, _ = book()
        r = run_forecast(opening_cash=200000, open_invoices=inv, paid_history=pd.DataFrame(), outflows=payroll(30), as_of=AS_OF)
        self.assertEqual(r.confidence, "low")
        self.assertEqual(r.covered_share, 0.0)
        self.assertEqual(r.scenarios["base"].balances[27], 1000000.0)  # day 20 + default median 7

    def test_confidence_high_with_history(self):
        inv, hist = book()
        r = run_forecast(opening_cash=0, open_invoices=inv, paid_history=hist, outflows=pd.DataFrame(columns=["date", "amount"]), as_of=AS_OF)
        self.assertEqual(r.confidence, "high")

    def test_no_invoices_no_outflows(self):
        r = run_forecast(opening_cash=1000, open_invoices=pd.DataFrame(), paid_history=pd.DataFrame(),
                         outflows=pd.DataFrame(columns=["date", "amount"]), as_of=AS_OF)
        self.assertIsNone(r.scenarios["base"].crisis_day[90])
        json.dumps(r.summary())  # summary is JSON-serialisable

    def test_deferrable_can_be_excluded(self):
        inv, hist = book()
        out = pd.DataFrame([{"date": day(5), "amount": 150000.0, "deferrable": True}])
        a = run_forecast(opening_cash=100000, open_invoices=inv, paid_history=hist, outflows=out, as_of=AS_OF)
        b = run_forecast(opening_cash=100000, open_invoices=inv, paid_history=hist, outflows=out, as_of=AS_OF, include_deferrable=False)
        self.assertEqual(a.scenarios["base"].crisis_day[30], 5)
        self.assertIsNone(b.scenarios["base"].crisis_day[30])

    def test_summary_serialisable(self):
        inv, hist = book()
        r = run_forecast(opening_cash=200000, open_invoices=inv, paid_history=hist, outflows=payroll(30), as_of=AS_OF)
        s = json.dumps(r.summary())
        self.assertIn("funding_gap", s)


class CsvTests(unittest.TestCase):
    def test_indian_formats(self):
        csv = ("Invoice No,Customer Name,Invoice Date,Due Date,Total,Balance Due,Status\n"
               "INV-1,Acme Pvt Ltd,01/09/2026,15/10/2026,\"₹1,25,000.50\",\"₹1,25,000.50\",Sent\n"
               "INV-2,Beta LLP,01/08/2026,31/08/2026,\"50,000\",0,Paid\n")
        res = csv_import.import_invoices(csv)
        df = res.rows
        self.assertEqual(df.loc[0, "amount"], 125000.50)
        self.assertEqual(df.loc[0, "due_date"], pd.Timestamp("2026-10-15"))   # day first, not 1 Oct->15 invalid
        self.assertEqual(df.loc[0, "status"], "open")
        self.assertEqual(df.loc[1, "status"], "paid")
        warns = [e for e in res.errors if e.get("level") == "warning"]
        self.assertEqual(len(warns), 1)  # INV-2 is paid with no paid date

    def test_bad_rows_reported_not_dropped_silently(self):
        csv = "customer,due_date,amount\nAcme,not-a-date,100\n,2026-10-01,100\nBeta,2026-10-01,abc\nGamma,2026-10-01,500\n"
        res = csv_import.import_invoices(csv)
        self.assertEqual(len(res.rows), 1)
        self.assertEqual(len([e for e in res.errors if e["row"]]), 3)

    def test_missing_required_columns(self):
        with self.assertRaises(ValueError):
            csv_import.import_invoices("foo,bar\n1,2\n")

    def test_amount_parsing(self):
        self.assertEqual(csv_import.parse_amount("(500)"), -500.0)
        self.assertEqual(csv_import.parse_amount("Rs. 1,00,000"), 100000.0)
        self.assertIsNone(csv_import.parse_amount(""))

    def test_bank_statement_debit_credit(self):
        csv = "Date,Narration,Withdrawal,Deposit\n01/10/2026,Salary,500000,\n02/10/2026,Client,,250000\n"
        res = csv_import.import_bank_statement(csv)
        self.assertEqual(list(res.rows["direction"]), ["out", "in"])
        self.assertEqual(list(res.rows["amount"]), [500000.0, 250000.0])

    def test_frames_feed_forecast(self):
        csv = ("customer,due_date,amount,paid_date\n"
               + "".join(f"Acme,2026-0{m}-10,1000,2026-0{m}-1{m}\n" for m in range(1, 6))
               + "Acme,2026-11-10,5000,\n")
        res = csv_import.import_invoices(csv)
        open_inv, hist = csv_import.invoice_frames(res.rows)
        self.assertEqual(len(open_inv), 1)
        self.assertEqual(len(hist), 5)
        r = run_forecast(opening_cash=0, open_invoices=open_inv, paid_history=hist,
                         outflows=pd.DataFrame(columns=["date", "amount"]), as_of="2026-10-16")
        self.assertEqual(r.confidence, "high")


class CostingTests(unittest.TestCase):
    def test_worked_example_from_doc(self):
        c = costing.invoice_discounting_cost(1_000_000, 0.97, 90)
        self.assertEqual(c["advance"], 970000.0)
        self.assertEqual(c["discount"], 30000.0)
        self.assertAlmostEqual(c["cost_of_advance_pct"], 3.09, places=2)
        self.assertAlmostEqual(c["annualised_pct"], 12.54, places=2)

    def test_gap_reduced_before_financing(self):
        p = costing.reduce_gap(1_000_000, collectible_early=300_000, deferrable=200_000)
        self.assertEqual(p.financing_need, 500_000)
        p = costing.reduce_gap(100_000, collectible_early=300_000)
        self.assertEqual(p.financing_need, 0)

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            costing.annualised_cost(0, 100, 0, 30)

    def test_repayment_stress_and_concentration(self):
        inv = [{"customer_id": "X", "balance": 800000, "expected_day": 25}, {"customer_id": "Y", "balance": 200000, "expected_day": 20}]
        r = costing.repayment_risk(inv, loan_due_day=30, delay_p80_by_customer={"X": 10, "Y": 3})
        self.assertEqual(r["arrives_in_time_when_stressed"], 200000)   # X slips to day 35, misses day 30
        self.assertTrue(r["concentration_flag"])


class ProviderTests(unittest.TestCase):
    NOW = dt.datetime(2026, 10, 16, tzinfo=dt.timezone.utc)

    def ev(self, **kw):
        out = []
        for k, v in kw.items():
            out.append(providers.Evidence(k, v, "https://example.com/p", self.NOW, providers.OFFICIAL))
        return out

    def test_evidence_requires_source(self):
        with self.assertRaises(ValueError):
            providers.Evidence("pricing", "x", None, self.NOW, providers.OFFICIAL)

    def test_weights_must_sum_to_one(self):
        with self.assertRaises(ValueError):
            providers.Weights(0.5, 0.5, 0.5, 0.5)

    def test_bootstrapped_agency_filtered_from_venture_debt_and_treds(self):
        profile = providers.Profile(amount_needed=300000, is_msme=True, vc_backed=False, has_invoices_on_large_buyers=False)
        res = providers.rank(providers.SEED_REGISTRY, {}, profile)
        self.assertIn("No suitable provider", res["message"] or "") if not res["ranked"] else None
        names_rejected = {m.provider["type"] for m in res["rejected"]}
        self.assertIn("venture_debt", names_rejected)
        self.assertIn("treds", names_rejected)
        self.assertTrue(all(m.provider["type"] == "invoice_fintech" for m in res["ranked"]))

    def test_no_suitable_provider_message(self):
        reg = [p for p in providers.SEED_REGISTRY if p["type"] in ("treds", "venture_debt")]
        profile = providers.Profile(amount_needed=300000, is_msme=False, vc_backed=False)
        res = providers.rank(reg, {}, profile)
        self.assertEqual(res["ranked"], [])
        self.assertTrue(res["message"].startswith("No suitable provider found"))

    def test_ticket_size_hard_filter_and_score(self):
        p = {"name": "P", "type": "invoice_fintech", "website": "https://example.com"}
        small = self.ev(geography=["IN"], ticket_size={"min": 50000, "max": 200000}, eligibility="MSMEs", pricing={"published": True, "text": "1.5%"}, speed_days=3)
        m = providers.match_provider(p, small, providers.Profile(amount_needed=500000))
        self.assertFalse(m.passed)
        self.assertEqual(m.score, 0.0)
        big = self.ev(geography=["IN"], ticket_size={"min": 50000, "max": 2000000}, eligibility="MSMEs", pricing={"published": True, "text": "1.5%"}, speed_days=3)
        m = providers.match_provider(p, big, providers.Profile(amount_needed=500000))
        self.assertTrue(m.passed)
        w = providers.Weights()
        c = m.components
        expected = w.fit * c["fit"] + w.speed * c["speed"] + w.cost_transparency * c["cost_transparency"] + w.evidence_confidence * c["evidence_confidence"]
        self.assertAlmostEqual(m.score, round(expected, 4))
        self.assertTrue(all("source:" in line for line in m.rationale))

    def test_unverified_never_rejects_but_lowers_score(self):
        p = {"name": "P", "type": "invoice_fintech", "website": None}
        verified = self.ev(geography=["IN"], ticket_size={"min": 1, "max": 10**9}, eligibility="x", pricing={"published": True}, speed_days=2)
        profile = providers.Profile(amount_needed=100000)
        a = providers.match_provider(p, verified, profile)
        b = providers.match_provider(p, [], profile)
        self.assertTrue(b.passed)
        self.assertGreater(a.score, b.score)
        self.assertIn("ticket size", b.needs_check)

    def test_wrong_geography_rejected(self):
        p = {"name": "P", "type": "invoice_fintech", "website": None}
        m = providers.match_provider(p, self.ev(geography=["US"]), providers.Profile(amount_needed=1000))
        self.assertFalse(m.passed)


class DiscoveryTests(unittest.TestCase):
    PAGE = "Acme Capital offers invoice financing to MSMEs across India. Ticket sizes from 10 lakh to 5 crore. Funds in 2 days."

    def fake_chat(self, good_quote=True):
        def chat(messages, json_mode):
            q = "invoice financing to MSMEs across India" if good_quote else "this sentence is not on the page at all"
            return json.dumps({
                "financing_type": {"value": "invoice financing", "quote": q},
                "geography": {"value": ["IN"], "quote": q},
                "ticket_size": {"value": {"min": 1000000, "max": 50000000}, "quote": "Ticket sizes from 10 lakh to 5 crore"},
                "eligibility": {"value": None, "quote": None},
                "pricing": {"value": {"published": False, "text": "n/a"}, "quote": "invented pricing quote nowhere on page"},
                "speed_days": {"value": 2, "quote": "Funds in 2 days"},
            })
        return chat

    def test_only_quoted_facts_are_kept(self):
        facts = llm.extract_provider_facts(self.PAGE, self.fake_chat())
        self.assertIn("ticket_size", facts)
        self.assertIn("speed_days", facts)
        self.assertNotIn("pricing", facts)       # quote not on page -> dropped
        self.assertNotIn("eligibility", facts)   # null -> dropped

    def test_verify_marks_missing_as_unverified(self):
        ev = discovery.verify_provider({"name": "Acme", "website": "https://acme.example"}, fetch=lambda u: self.PAGE,
                                       chat=self.fake_chat(), now=dt.datetime(2026, 10, 16, tzinfo=dt.timezone.utc))
        by = {e.field: e for e in ev}
        self.assertEqual(by["speed_days"].level, providers.OFFICIAL)
        self.assertEqual(by["speed_days"].source_url, "https://acme.example")
        self.assertEqual(by["pricing"].level, providers.UNVERIFIED)

    def test_llm_failure_leaves_everything_unverified(self):
        def boom(*a, **k): raise RuntimeError("down")
        ev = discovery.verify_provider({"name": "X", "website": "https://x.example"}, fetch=lambda u: self.PAGE, chat=boom)
        self.assertTrue(all(e.level == providers.UNVERIFIED for e in ev))

    def test_linkedin_is_never_fetched(self):
        from app.services.http import fetch_text
        with self.assertRaises(PermissionError):
            fetch_text("https://www.linkedin.com/company/foo")
        with self.assertRaises(PermissionError):
            discovery.verify_provider({"name": "X", "website": "https://www.linkedin.com/company/x"}, fetch=fetch_text)

    def test_linkedin_reference_from_search_only(self):
        search = lambda q: [{"title": "Foo | LinkedIn", "url": "https://in.linkedin.com/company/foo-capital?trk=x", "snippet": ""}]
        self.assertEqual(discovery.linkedin_company_reference(search, "Foo Capital"), "https://in.linkedin.com/company/foo-capital")

    def test_candidates_skip_known_and_linkedin(self):
        search = lambda q: [{"title": "A", "url": "https://www.known.com/x", "snippet": ""},
                            {"title": "B", "url": "https://linkedin.com/company/b", "snippet": ""},
                            {"title": "C", "url": "https://new.example/y", "snippet": "s"}]
        out = discovery.discover_candidates(search, {"known.com"}, ["q"])
        self.assertEqual([c["website"] for c in out], ["https://new.example"])

    def test_candidates_drop_articles_and_aggregators(self):
        rows = [("Top 8 Invoice Discounting Platforms in India (2026)", "https://recurclub.com/blog/top-8"),
                ("Top Veefin Alternatives, Competitors", "https://cbinsights.com/company/veefin"),
                ("Falcon Invoice Discounting - 2026 Company Profile", "https://tracxn.com/d/companies/falcon"),
                ("Venture Debt for SaaS Startups", "https://finance.yahoo.com/news/venture-debt"),
                ("Navigating Venture Debt in India | Wework Labs", "https://wework.co.in/blog/venture-debt"),
                ("Leading Invoice Discounting Platform in India | Bill Discounting - Credlix", "https://www.credlix.com/"),
                ("Bill Discounting Scheme | MSME Financing | NSIC", "https://www.nsic.co.in/bill-discounting")]
        out = discovery.discover_candidates(lambda q: [{"title": t, "url": u, "snippet": ""} for t, u in rows], set(), ["q"])
        self.assertEqual([(c["name"], c["website"]) for c in out], [("Credlix", "https://credlix.com"), ("Nsic", "https://nsic.co.in")])

    def test_masker_round_trip(self):
        m = llm.Masker(["Acme Pvt Ltd", "Beta LLP"])
        masked = m.mask("Acme Pvt Ltd owes 5L; beta llp owes 2L")
        self.assertNotIn("Acme", masked)
        self.assertNotIn("Beta", masked.replace("Customer", ""))
        self.assertIn("Acme Pvt Ltd", m.unmask(masked))


class ApprovalGateTests(unittest.TestCase):
    def draft(self):
        return actions.Draft("d1", "o1", "financing_enquiry", "ops@provider.example", "Enquiry", "Hello")

    def test_cannot_send_unapproved(self):
        sent = []
        with self.assertRaises(actions.NotApproved):
            actions.send_approved(self.draft(), sender=sent.append)
        self.assertEqual(sent, [])

    def test_rejected_cannot_be_sent(self):
        d = actions.reject(self.draft(), "owner")
        with self.assertRaises(actions.NotApproved):
            actions.send_approved(d, sender=lambda m: None)

    def test_approve_then_send_once_with_audit(self):
        sent = []
        d = actions.approve(self.draft(), "nishi@example.com", edited_body="Edited")
        actions.send_approved(d, sender=sent.append)
        self.assertEqual(len(sent), 1)
        self.assertEqual(d.status, actions.SENT)
        self.assertEqual([a["action"] for a in d.audit], ["edited", "approved", "sent"])
        with self.assertRaises(actions.NotApproved):  # already sent: status no longer approved
            actions.send_approved(d, sender=sent.append)


class ZohoTests(unittest.TestCase):
    def client(self, pages):
        calls = []

        def req(method, url, **kw):
            calls.append((method, url, kw))
            if "oauth/v2/token" in url:
                return {"access_token": "AT", "refresh_token": "RT", "expires_in": 3600}
            page = kw["params"]["page"]
            return pages[page - 1]
        c = ZohoClient(client_id="id", client_secret="s", redirect_uri="http://cb", dc="in", request=req, sleep=lambda s: None)
        return c, calls

    def test_authorize_url_and_exchange(self):
        c, calls = self.client([])
        url = c.authorize_url("st")
        self.assertTrue(url.startswith("https://accounts.zoho.in/oauth/v2/auth?"))
        self.assertIn("access_type=offline", url)
        self.assertEqual(c.exchange_code("code")["refresh_token"], "RT")

    def test_pagination_and_normalisation(self):
        inv = lambda i, status, bal, lp=None: {"invoice_id": str(i), "invoice_number": f"INV-{i}", "customer_id": "c1", "customer_name": "Acme",
                                                "date": "2026-09-01", "due_date": "2026-10-01", "total": 1000, "balance": bal, "status": status, "last_payment_date": lp}
        pages = [{"code": 0, "invoices": [inv(1, "sent", 1000), inv(2, "paid", 0, "2026-10-05")], "page_context": {"has_more_page": True}},
                 {"code": 0, "invoices": [inv(3, "void", 0)], "page_context": {"has_more_page": False}}]
        c, calls = self.client(pages)
        c.use_refresh_token("RT")
        df = c.fetch_invoices("ORG1")
        self.assertEqual(list(df["status"]), ["open", "paid", "void"])
        self.assertEqual(df.loc[1, "paid_date"], pd.Timestamp("2026-10-05"))
        api_calls = [x for x in calls if "books/v3/invoices" in x[1]]
        self.assertEqual(len(api_calls), 2)
        self.assertEqual(api_calls[0][2]["params"]["organization_id"], "ORG1")
        self.assertTrue(api_calls[0][2]["headers"]["Authorization"].startswith("Zoho-oauthtoken"))

    def test_requires_token(self):
        c, _ = self.client([])
        with self.assertRaises(RuntimeError):
            c.fetch_invoices("ORG1")

    def test_api_error_surfaced(self):
        c, _ = self.client([{"code": 57, "message": "not authorized"}])
        c.use_refresh_token("RT")
        with self.assertRaises(RuntimeError):
            c.fetch_invoices("ORG1")

    def test_bad_data_centre(self):
        with self.assertRaises(ValueError):
            ZohoClient(client_id="a", client_secret="b", redirect_uri="c", dc="xx")


class CleanPlainTests(unittest.TestCase):
    def test_strips_markdown_ids_and_dollars(self):
        raw = "- In the **base** case the shortfall is **$150,000**.\n- Customer D: $520,000 (invoice c05da097-a250-4d5e-9dab-e6d30a6ffe21)"
        out = llm.clean_plain(raw)
        self.assertNotIn("*", out)
        self.assertNotIn("$", out)
        self.assertNotIn("c05da097", out)
        self.assertIn("₹150,000", out)
        self.assertIn("₹520,000", out)


if __name__ == "__main__":
    unittest.main()


class LenientJsonTests(unittest.TestCase):
    def test_parses_fenced_and_wrapped_output(self):
        self.assertEqual(llm.parse_json_lenient('{"a": 1}'), {"a": 1})
        self.assertEqual(llm.parse_json_lenient('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(llm.parse_json_lenient('Here you go: {"a": {"b": 2}} done'), {"a": {"b": 2}})
        self.assertEqual(llm.parse_json_lenient("not json"), {})
        self.assertEqual(llm.parse_json_lenient("[1, 2]"), {})

    def test_default_model_is_not_llama(self):
        self.assertNotIn("llama", llm.DEFAULT_MODEL.lower())

    def test_extraction_survives_fenced_output(self):
        page = "Acme offers invoice financing to MSMEs across India. Funds in 2 days."
        chat = lambda m, j: '```json\n{"speed_days": {"value": 2, "quote": "Funds in 2 days"}}\n```'
        self.assertEqual(llm.extract_provider_facts(page, chat), {"speed_days": {"value": 2, "quote": "Funds in 2 days"}})

    def test_json_mode_400_falls_back_to_plain_request(self):
        calls = []
        def fake(method, url, **kw):
            calls.append(kw["json_body"].get("response_format"))
            if kw["json_body"].get("response_format"):
                raise llm.HttpError(400, "response_format not supported", url)
            return {"choices": [{"message": {"content": "{}"}}]}
        orig = llm.request_json
        llm.request_json = fake
        try:
            self.assertEqual(llm.groq_chat([{"role": "user", "content": "x"}], True, api_key="k"), "{}")
        finally:
            llm.request_json = orig
        self.assertEqual(len(calls), 2)
        self.assertIsNone(calls[1])


class SpeedTests(unittest.TestCase):
    def test_html_to_text_drops_scripts_and_keeps_meta(self):
        from app.services.http import html_to_text
        html = ("<html><head><title>Acme Capital</title><meta name='description' content='Invoice financing for MSMEs'>"
                "<style>.x{color:red}</style><script>var secret=1;</script></head>"
                "<body><nav>Menu</nav><h1>Funds in 2 days</h1><p>Tickets from 10 lakh.</p><svg><text>icon</text></svg></body></html>")
        t = html_to_text(html)
        self.assertIn("Acme Capital", t)
        self.assertIn("Invoice financing for MSMEs", t)
        self.assertIn("Funds in 2 days", t)
        self.assertNotIn("secret", t)
        self.assertNotIn("color:red", t)
        self.assertNotIn("icon", t)
        self.assertLessEqual(len(html_to_text("<p>" + "word " * 5000 + "</p>")), 9000)

    def test_verify_reads_cleaned_html(self):
        html = "<html><head><title>Acme</title><script>junk()</script></head><body><p>Acme offers invoice financing to MSMEs across India.</p><p>Funds in 2 days.</p></body></html>"
        seen = {}
        def chat(messages, json_mode):
            seen["page"] = messages[1]["content"]
            return '{"speed_days": {"value": 2, "quote": "Funds in 2 days"}}'
        ev = discovery.verify_provider({"name": "Acme", "website": "https://acme.example"}, fetch=lambda u: html, chat=chat)
        self.assertNotIn("junk()", seen["page"])
        self.assertEqual({e.field: e.level for e in ev}["speed_days"], providers.OFFICIAL)

    def test_freshness(self):
        now = dt.datetime(2026, 10, 16, 12, 0)
        d = lambda days: now - dt.timedelta(days=days)
        self.assertEqual(discovery.freshness([], now), "stale")
        self.assertEqual(discovery.freshness([(d(5), "official")], now), "verified")
        self.assertEqual(discovery.freshness([(d(40), "official")], now), "stale")
        self.assertEqual(discovery.freshness([(d(1), "unverified")], now), "tried")
        self.assertEqual(discovery.freshness([(d(3), "unverified")], now), "stale")
        self.assertEqual(discovery.freshness([(None, "unverified")], now), "stale")

    def test_groq_fast_flags_and_fallback(self):
        bodies = []
        def fake(method, url, **kw):
            bodies.append(kw["json_body"])
            if "reasoning_effort" in kw["json_body"]:
                raise llm.HttpError(400, "unsupported", url)
            return {"choices": [{"message": {"content": "{}"}}]}
        orig = llm.request_json
        llm.request_json = fake
        try:
            llm.groq_chat([{"role": "user", "content": "x"}], True, api_key="k", model="openai/gpt-oss-20b", fast=True, max_tokens=500)
        finally:
            llm.request_json = orig
        self.assertEqual(bodies[0]["reasoning_effort"], "low")
        self.assertEqual(bodies[0]["max_completion_tokens"], 500)
        self.assertNotIn("reasoning_effort", bodies[1])
        self.assertNotIn("response_format", bodies[1])
        self.assertNotIn("llama", llm.EXTRACT_MODEL.lower())


class EventTests(unittest.TestCase):
    def test_build_events(self):
        from app.services.forecast import build_events
        inv, hist = book()
        out = pd.DataFrame([{"date": day(30), "amount": 500000.0, "description": "payroll", "deferrable": False},
                            {"date": day(200), "amount": 1.0, "description": "far away", "deferrable": False}])
        r = run_forecast(opening_cash=200000, open_invoices=inv, paid_history=hist, outflows=out, as_of=AS_OF)
        ev = build_events(r, out, {"X": "Xcorp"}, horizon=90)
        self.assertEqual([(e["day"], e["label"]) for e in ev["outflows"]], [(30, "payroll")])
        self.assertEqual([(x["day"], x["customer"]) for x in ev["receipts"]["base"]][:1], [(25, "Xcorp")])
        self.assertEqual(ev["receipts"]["stressed"][0]["day"], 35)
        self.assertEqual(ev["receipts"]["severe"][0]["day"], 50)
        json.dumps(ev)

    def test_build_events_empty(self):
        from app.services.forecast import build_events
        r = run_forecast(opening_cash=0, open_invoices=pd.DataFrame(), paid_history=pd.DataFrame(), outflows=pd.DataFrame(columns=["date", "amount"]), as_of=AS_OF)
        ev = build_events(r, None)
        self.assertEqual(ev["outflows"], [])
        self.assertEqual(ev["receipts"]["base"], [])