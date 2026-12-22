// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from "vitest";
import indexHtml from "../../index.html?raw";
import { applyRouteMeta, SITE_IMAGE, SITE_ORIGIN } from "../seo";

const content = (key: string) =>
  document.head.querySelector(`meta[property="${key}"], meta[name="${key}"]`)?.getAttribute("content");

/** The shell as the server sends it for a planet: the page's own title and share card, and the
    marker that names the path they were rendered for (api/seo.py). */
function servedForPlanet() {
  document.head.innerHTML = /<head>(.*)<\/head>/s.exec(indexHtml)?.[1] ?? "";
  const marker = document.createElement("meta");
  marker.setAttribute("name", "exo:head-path");
  marker.setAttribute("content", "/target/TOI-700 d");
  document.head.appendChild(marker);
  const card = `${SITE_ORIGIN}/og/target/TOI-700%20d.png?v=0123456789`;
  for (const key of ['property="og:image"', 'name="twitter:image"']) {
    document.head.querySelector(`meta[${key}]`)?.setAttribute("content", card);
  }
  for (const key of ['property="og:image:alt"', 'name="twitter:image:alt"']) {
    document.head.querySelector(`meta[${key}]`)?.setAttribute("content", "TOI-700 d: confirmed planet.");
  }
  return card;
}

describe("the share card in the head", () => {
  let card: string;
  beforeEach(() => {
    card = servedForPlanet();
  });

  it("stays the planet's on the page the server rendered it for", () => {
    applyRouteMeta("/target/TOI-700%20d");
    expect(content("og:image")).toBe(card);
    expect(content("twitter:image")).toBe(card);
    expect(content("og:image:alt")).toBe("TOI-700 d: confirmed planet.");
  });

  it("is the site's own on every other page the visitor goes on to", () => {
    applyRouteMeta("/conflicts");
    for (const key of ["og:image", "twitter:image"]) {
      expect(content(key)).toBe(`${SITE_ORIGIN}${SITE_IMAGE.path}`);
      expect(content(`${key}:alt`)).toBe(SITE_IMAGE.alt);
    }
    // and coming back does not bring the served head with it: its marker is gone
    applyRouteMeta("/target/TOI-700%20d");
    expect(content("og:image")).toBe(`${SITE_ORIGIN}${SITE_IMAGE.path}`);
  });
});

describe("index.html", () => {
  it("previews the card the route table names", () => {
    document.head.innerHTML = /<head>(.*)<\/head>/s.exec(indexHtml)?.[1] ?? "";
    for (const key of ["og:image", "twitter:image"]) {
      expect(content(key)).toBe(`${SITE_ORIGIN}${SITE_IMAGE.path}`);
      expect(content(`${key}:alt`)).toBe(SITE_IMAGE.alt);
    }
    expect(content("og:image:width")).toBe("1200");
    expect(content("og:image:height")).toBe("630");
  });
});
