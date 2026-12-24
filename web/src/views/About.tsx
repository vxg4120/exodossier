import { Link } from "react-router-dom";
import { getAttribution, getStats } from "../api/client";
import { useApi } from "../hooks/useApi";
import { fmtInt } from "../lib/format";
import { Panel } from "../components/Panel";
import { Async } from "../components/States";

export function About() {
  const attribution = useApi(() => getAttribution(), []);
  const stats = useApi(() => getStats(), []);
  const live = stats.data?.conflicts;

  return (
    <div className="view fadein">
      <header className="vhead">
        <div>
          <h1 className="vhead__title">About &amp; methodology</h1>
          <p className="vhead__desc">
            What this is, how the conflicts are computed, and who the data belongs to.
          </p>
        </div>
      </header>

      <Panel title="What ExoDossier is">
        <div className="prose">
          <p>
            ExoDossier is a <strong>conflict-aware provenance layer</strong> over the public
            exoplanet catalogs. It reconciles the identifiers that describe the same star and
            candidate — TIC, TOI, CTOI, KOI, Gaia DR3, HD, HIP — into one graph, then records what
            every source claims about each attribute (period, radius, disposition, host temperature,
            and more) <em>before</em> any resolution. Where the sources disagree, it says so, and it
            shows you exactly who said what: the source behind every value and, for the
            Archive&rsquo;s per-publication rows, the publication that reported it.
          </p>
          <p>
            <strong>It surfaces disagreement; it does not adjudicate or confirm.</strong> When a row
            is marked &ldquo;Resolved,&rdquo; that is the value this site shows first: a measured one
            before an estimate or a limit, then the sources in a fixed order. A limit comes before a
            measured value only where its source stands earlier in that order and the value lies
            beyond it.
            Coming first does not mean that the other sources are wrong. Confirming a planet is a
            telescope problem, not a software one, and we never pretend otherwise. Today ExoDossier is
            a read-only catalog and API, an independent light-curve check on a fixed slice of TOIs, and
            a tool that shows which satellites cross a candidate&rsquo;s line of sight during a
            ground-based follow-up window. The agent tools, an MCP server, are in the open-source
            repository. AI-orchestrated dossiers that weigh the evidence come later, and even then a
            human adjudicates.
          </p>
          <p>
            For the exoplanets people search for by name, the{" "}
            <Link to="/planets">famous planets</Link> page lists what each archive says about them
            side by side, and where the sources disagree. <Link to="/papers">New papers</Link> lists
            what the last three months changed: the numbers that moved, and the planets that are new.
            The{" "}
            <Link to="/roman">Roman Space Telescope</Link> page shows which of the catalog&rsquo;s
            stars NASA has imaged with it so far, and how the planets it finds will be added.
          </p>
        </div>
      </Panel>

      <Panel title="How the conflicts are computed">
        <div className="prose">
          <h3>Disposition conflicts</h3>
          <p>
            {/* a translator puts the codes behind the sentence if a text is in two pieces, as before {" "} */}
            Each source&rsquo;s raw disposition is mapped to a canonical one: <code>CONFIRMED</code>{", "}
            <code>KNOWN_PLANET</code>, <code>CONTROVERSIAL</code>, <code>CANDIDATE</code>{", "}
            <code>AMBIGUOUS</code> or <code>FALSE_POSITIVE</code>. A
            candidate is in conflict when its sources do not agree on one of these. The TESS lists
            say KNOWN&nbsp;PLANET of a planet that was confirmed before TESS, so beside a CONFIRMED
            it is the same answer. The <em>dramatic</em> kind pairs a FALSE&nbsp;POSITIVE with a
            CONFIRMED or KNOWN&nbsp;PLANET.
          </p>
          <p>
            CONTROVERSIAL is NASA&rsquo;s own mark: the Archive lists the planet and flags that
            published papers have questioned it. The Archive&rsquo;s per-publication table also
            labels every set of values it holds, many of them as a candidate&rsquo;s. Such a label
            describes the values and not the planet, so it does not count when the same table has a
            confirmed row for the planet. ExoFOP&rsquo;s community list holds signals as its members
            reported them, so a candidate there does not count either where any list says more.
          </p>
          <h3>Numeric conflicts (radius, period, host Teff)</h3>
          <p>
            A numeric attribute is in conflict when at least two <em>distinct sources</em> report
            values whose relative spread, <code>(max − min) / max</code>, exceeds a threshold: 10% for
            planet radius, 1% for the orbital period, 5% for host effective temperature (Kane 2014: an
            error of about 5% moves the edges of the habitable zone by about 10%, so a planet near an
            edge can be in or out). A source that holds several publications keeps their full range,
            but one paper that gives
            several solutions does not disagree with itself. A transit measures a planet
            against its star, so a new size for the star moves the planet&rsquo;s radius too, and
            often that explains most of the gap. When TESS sees two transits far apart, the time
            between them is a whole number of orbits, and nobody can yet say how many. So where the
            longest period is a whole number of the shortest, the list says how many times it is.
          </p>
          <p>
            Only values that a source gives outright take part. Where no publication gives a
            planet&rsquo;s radius or mass, the Archive&rsquo;s composite table estimates the one from
            the other, and a publication may give a limit or a minimum instead of a value. All of
            these are shown and labeled for what they are, and none of them counts as a disagreement.
          </p>
          <p>
            A planet&rsquo;s own page compares more than the lists do: the depth and duration of its
            transit and the radius and surface gravity (log&nbsp;g) of its star, at 10% each, and
            the star&rsquo;s TESS and V magnitudes, at 5%.
          </p>
          <p>
            Mass, orbit size, host mass and distance are listed with their sources, but not compared.
            For a planet found by microlensing, several published solutions far apart often fit the
            same event, which is one measurement with more than one reading, not two archives at
            odds. No rule here tells the two cases apart yet, so these four count for no planet.
          </p>
          <p>
            Three kinds of value are shown and do not count either: one that the Archive copied from
            a Kepler table it has since replaced, the 5,780&nbsp;K that the TESS lists fill in for a
            star they have no temperature for (it is the Sun&rsquo;s), and a planet radius larger
            than the Sun&rsquo;s, which no planet has.
          </p>
          <h3>Margins, and how sure a gap is</h3>
          <p>
            Most papers and tables also say how far off a value probably is: the true one lies within
            that margin about two times in three. It stands beside the value, and in the charts as a
            line through its dot, with an arrow where it goes on beyond the picture. Where values
            disagree, σ weighs the gap between two of them against their margins: it is the gap,
            divided by the root of the sum of the squares of the two margins that face each other, so
            with two equal margins 3σ is a gap of 4.2 of them. Two values can be 1σ or 2σ apart by
            chance; from 3σ on, the margins do not explain the gap. A page names the
            pair with the most σ, out of the values by different papers that have margins and are
            further apart than the threshold above, and each list can be narrowed to the gaps of 3σ
            or more.
          </p>
          <p>
            This says where to look, and nothing about who is right. It takes the margins as the
            sources give them, and as independent of each other. Papers that use the same data, or
            the same model of the star, share some of their error; and a margin holds what a fit
            could not tell, not what its authors got wrong.
          </p>
          <p>
            Many papers also give chance more to pick from. If all of them measured the same thing,
            each with an equal and honest margin, the widest gap would still reach 3σ for about 3
            planets in 1,000 with two values, 2 in 100 with five and 8 in 100 with ten.
          </p>
          <h3>The counts</h3>
          <p>
            Counts are recomputed live from the graph, so they drift as the catalogs refresh
            {live ? (
              <>
                {" "}— at last load <span className="num">{fmtInt(live.disposition)}</span>{" "}
                disposition conflicts (<span className="num">{live.disposition_dramatic}</span> of
                the dramatic kind), <span className="num">{fmtInt(live.teff)}</span> host Teff
                {live.period === undefined ? null : (
                  <>
                    , <span className="num">{fmtInt(live.period)}</span> period
                  </>
                )}{" "}
                and <span className="num">{fmtInt(live.radius)}</span> radius conflicts
              </>
            ) : null}
            . The frozen v0 conflict report (generated 2026-07-15) recorded 3,274 disposition
            conflicts (3 dramatic), 1,083 host Teff and 3,614 radius conflicts. It also counted the
            labels and the values that do not count today, and some planets twice, so its figures do
            not compare with the live ones.
          </p>
        </div>
      </Panel>

      <Panel title="Data attribution &amp; citations">
        <Async state={attribution} loadingLabel="Loading attribution">
          {(a) => (
            <div className="prose">
              <p>{a.summary}</p>
              {a.sources.map((s) => (
                <p className="cite" key={s.name}>
                  <strong>{s.name}</strong>
                  {s.used_for}{" "}
                  <a href={s.url} target="_blank" rel="noreferrer noopener">
                    {s.url.replace(/^https?:\/\/|\/$/g, "")}
                  </a>
                  <br />
                  <em>{s.citation}</em>
                </p>
              ))}
              <p className="hint">{a.notes}</p>
            </div>
          )}
        </Async>
      </Panel>

      <Panel title="License &amp; contributing">
        <div className="prose">
          <p>
            ExoDossier&rsquo;s code is released under the <strong>MIT License</strong>. The catalog
            data is the property of its sources (above) and is redistributed under their public-use
            terms — please cite them, not this tool.
          </p>
          <p>
            This is an open, early-stage project and contributors are welcome: new catalog sources,
            better conflict heuristics (the TESS lists give a white dwarf the radius of the Sun, and
            that still counts as a value), and researchers who want to point the agent tools at
            their own follow-up questions. The whole point is to make cross-catalog disagreement
            legible — if you find a conflict we surface wrongly, that is a bug worth filing.
          </p>
        </div>
      </Panel>
    </div>
  );
}
