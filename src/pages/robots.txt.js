/* Generated rather than static so the sitemap URL follows `site` in
   astro.config.mjs — the domain is not settled yet and one forgotten hardcoded
   host is a silently broken sitemap. */

export const prerender = true;

export function GET({ site }) {
  const body = [
    'User-agent: *',
    'Allow: /',
    // The alert endpoints are stateful and have nothing to index.
    'Disallow: /api/',
    // Coverage audit pages: same data, addressed to whoever maintains the
    // index. They carry noindex too — this only saves the crawl.
    'Disallow: /internal/',
    // Filter state. Every browse page writes its filters into the query string
    // (/?brand=aer, /?airline=…), each one is the home page with a box ticked,
    // and each canonicalises to "/". Search Console had 1,509 of them filed as
    // "Alternate page with proper canonical tag" on 2026-12-11 while 2,264
    // real pages sat in "Discovered - currently not indexed": the crawl was
    // being spent on addresses that can never be a result. No page here is
    // addressed by a query string, so the rule costs nothing that should rank.
    'Disallow: /*?',
    '',
    `Sitemap: ${new URL('sitemap-index.xml', site).href}`,
    '',
  ].join('\n');

  return new Response(body, {
    headers: { 'content-type': 'text/plain; charset=utf-8' },
  });
}
