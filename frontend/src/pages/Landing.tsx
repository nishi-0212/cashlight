import { RunwayChart } from "../components/RunwayChart";
import { Icon, LogoMark, ThemeToggle } from "../components/ui";
import { Tour } from "../components/Tour";
import { dateLabel, addDays, inr } from "../format";
import { SAMPLE } from "../sample/sampleForecast";

export function Brand({ size = 22 }: { size?: number }) {
  return (
    <span className="lp-brand">
      <LogoMark size={size + 4} />
      Cashlight
    </span>
  );
}

export default function Landing({ signedIn = false }: { signedIn?: boolean }) {
  const sevDay = SAMPLE.crisisDay.severe;
  const sevDate = sevDay != null ? dateLabel(addDays(SAMPLE.asOf, sevDay)) : null;
  return (
    <div className="lp">
      <header className="lp-nav">
        <a href="#/home" className="lp-home"><Brand /></a>
        <nav aria-label="Sections">
          <a href="#how">How it works</a>
          <a href="#numbers">The numbers</a>
          <a href="#financing">Financing</a>
          <a href="#safeguards">Safeguards</a>
        </nav>
        <div className="lp-nav-cta">
          <ThemeToggle />
          {signedIn
            ? <a className="btn primary" href="#/overview">Open app →</a>
            : <><a className="btn ghost" href="#/login">Sign in</a><a className="btn primary" href="#/signup">Start free</a></>}
        </div>
      </header>

      <section className="lp-hero">
        <h1>Find the week your cash runs short while there is still time to fix it.</h1>
        <p className="lp-lede">
          Cashlight reads your unpaid invoices, learns how late each customer really pays, and shows when your bank balance would dip below the minimum you set.
          If it will, it lists bridge-financing options that fit your business, each one with the web page it came from.
        </p>
        <div className="lp-cta">
          <a className="btn primary lg" href={signedIn ? "#/overview" : "#/signup"}>{signedIn ? "Open your workspace" : "Try it with sample data"}</a>
          <a className="btn lg" href="#how">See how it works</a>
        </div>
        <p className="lp-fine">Works with CSV exports and Zoho Books. Amounts in ₹, shown in lakh and crore.</p>
      </section>

      <section className="lp-demo" aria-label="Live example">
        <div className="lp-demo-head">
          <div>
            <b>An example company, 90 days out</b>
            <p>
              {sevDate
                ? `If customers pay on their usual schedule, this business stays above its ${inr(SAMPLE.buffer, { short: true })} minimum. If late payers slip a further 15 days, cash dips below it on ${sevDate}.`
                : "Cash stays above the minimum in every scenario."}
            </p>
          </div>
          <span className="lp-tag">Real output from the forecast engine. Drag the chart, or hold Ctrl and scroll to zoom.</span>
        </div>
        <RunwayChart daily={SAMPLE.daily} asOf={SAMPLE.asOf} buffer={SAMPLE.buffer} horizon={90} events={SAMPLE.events}
          crisisDay={SAMPLE.crisisDay as any} />
      </section>

      <section id="how" className="lp-sec">
        <div className="lp-sec-head">
          <h2>From a spreadsheet export to a decision</h2>
          <p>Five tabs, each handing its result to the next. Click a tab, or just watch it play.</p>
        </div>
        <Tour />
      </section>

      <section id="numbers" className="lp-sec lp-tint">
        <div className="lp-sec-head">
          <h2>The numbers come from arithmetic, not from an AI guess</h2>
          <p>A language model never calculates your balance. It only writes the plain-language summary, and only from numbers the engine already produced.</p>
        </div>
        <div className="lp-two">
          <div>
            <div className="lp-formula">
              <div>balance(day) = cash today + payments received by that day − payments due by that day</div>
              <div>first short day = first day the balance is below your minimum</div>
              <div>funding gap = the deepest shortfall below your minimum</div>
            </div>
            <p className="lp-note">An overdue invoice is assumed to be paid after a 7-day grace period, never &ldquo;today&rdquo;, so a late customer cannot hide a shortfall.</p>
          </div>
          <table className="lp-table">
            <thead><tr><th>Scenario</th><th>When each invoice is paid</th></tr></thead>
            <tbody>
              <tr><td><i className="sw" style={{ background: "var(--sc-base)" }} />Base</td><td>Due date plus that customer&rsquo;s median delay</td></tr>
              <tr><td><i className="sw dash" style={{ borderColor: "var(--sc-stressed)" }} />Stressed</td><td>Due date plus their 80th-percentile delay (1 in 5 payments is later)</td></tr>
              <tr><td><i className="sw dot" style={{ borderColor: "var(--sc-severe)" }} />Severe</td><td>Stressed, plus another 15 days</td></tr>
            </tbody>
          </table>
        </div>
        <p className="lp-note">A customer needs at least three paid invoices to have their own pattern. Otherwise the whole book&rsquo;s pattern is used, and the forecast tells you how much of your receivables rest on that, as high, medium or low confidence.</p>
      </section>

      <section id="financing" className="lp-sec">
        <div className="lp-sec-head">
          <h2>Financing options with the evidence attached</h2>
          <p>Built for Indian small businesses: TReDS platforms, invoice-discounting fintechs, NBFCs and venture debt, with the rules that decide who is eligible.</p>
        </div>
        <div className="lp-two">
          <div className="lp-prov">
            <div className="row between wrap"><b>Example provider</b><span className="chip mint">TReDS · invoice discounting</span></div>
            <div className="bar"><i style={{ width: "82%" }} /></div>
            <ul>
              <li>ticket size: ₹1 L to ₹5 Cr <span>(from the provider&rsquo;s own page)</span></li>
              <li>needs MSME registration <span>(you said yes)</span></li>
              <li className="warn">settlement time: not found on the site, verify</li>
            </ul>
          </div>
          <ul className="lp-points">
            <li><b>Only what can be sourced.</b> A fact is kept only if its supporting quote appears word for word on the page.</li>
            <li><b>Honest when nothing fits.</b> If no provider matches, it says so and lists why each was ruled out.</li>
            <li><b>One cost basis.</b> Offers are compared on annualised cost, so ₹10 L advanced at 97% for 90 days reads as 12.5% a year, not &ldquo;3% only&rdquo;.</li>
          </ul>
        </div>
      </section>

      <section id="safeguards" className="lp-sec lp-tint">
        <div className="lp-sec-head"><h2>What Cashlight will not do</h2></div>
        <div className="lp-nots">
          <div><Icon name="approvals" /><b>Contact anyone on its own.</b><p>Every email is a draft until you approve it. There is no auto-send.</p></div>
          <div><Icon name="link" /><b>Scrape LinkedIn.</b><p>LinkedIn pages are never fetched. A company link is kept only as a reference for you to open.</p></div>
          <div><Icon name="alert" /><b>Pretend to be a lender.</b><p>Rankings are information, not advice. Terms must be confirmed with each provider.</p></div>
          <div><Icon name="obligations" /><b>Send names to the AI.</b><p>Customer names are masked before any text reaches the language model. Zoho tokens are stored encrypted.</p></div>
        </div>
      </section>

      <section className="lp-final">
        <h2>See your next 90 days before they happen.</h2>
        <a className="btn primary lg" href={signedIn ? "#/overview" : "#/signup"}>{signedIn ? "Back to your workspace" : "Create a free workspace"}</a>
        <p className="lp-fine">The sample file is included, so you can try it without connecting anything.</p>
      </section>

      <footer className="lp-foot">
        <Brand size={18} />
        <span>Forecasts are estimates from your own data. Not financial advice, and not a lender or loan marketplace.</span>
      </footer>
    </div>
  );
}