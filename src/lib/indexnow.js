/* Tell the search engines that take IndexNow which pages changed tonight.
 *
 * The sitemap already says when each page last changed (see lib/lastmod.js),
 * but a sitemap is read whenever a crawler next gets round to it. IndexNow is
 * the push half: one POST after the nightly build listing the URLs whose price
 * or specs actually moved, and Bing — which is also where DuckDuckGo's results
 * come from, and those two send this site more visitors than Google does —
 * recrawls them in minutes rather than days. Yandex, Naver and Seznam read the
 * same endpoint.
 *
 * Google does not take IndexNow and has no equivalent for ordinary pages; its
 * Indexing API is for job postings and livestreams only. For Google the
 * sitemap's <lastmod> is the whole of the automation there is, and it is
 * already in place.
 *
 * What goes in the list is decided by the two rules the sitemap already runs
 * on, so the three cannot disagree: a URL is submitted only if the sitemap
 * would carry it (indexable) and only if lastmod says it changed recently.
 * Submitting everything every night is the IndexNow spelling of stamping
 * today's date on every <lastmod>, and gets the same treatment.
 *
 * Production only, and never fatal. A preview build pinging search engines
 * about URLs on a domain it is not deployed to would be noise, and a search
 * engine's endpoint being down is not a reason to fail a deploy.
 */

import { indexablePaths } from './catalog.js';
import { hubPaths, indexableHubPaths } from './hubs.js';
import { lastmodByPath } from './lastmod.js';

/* The key is public by design — the protocol proves ownership by finding the
 * same string in a file on the host, public/<key>.txt here. It authorises
 * submitting this host's URLs and nothing else. */
export const INDEXNOW_KEY = '7e1d2e84eb2e098425d95b9f02408b69';

const ENDPOINT = 'https://api.indexnow.org/indexnow';

/* Two days, where the build is nightly. GitHub starts the scheduled crawl many
 * hours late and not at the same hour twice, so a 24-hour window would drop
 * whatever changed in the gap on a late night. A URL submitted two nights
 * running is harmless; one never submitted is the failure. */
const WINDOW_MS = 48 * 60 * 60 * 1000;

/* The protocol's ceiling for one request. */
const MAX_URLS = 10_000;

/** Would the sitemap filter in astro.config.mjs let this path through?
 *  @param {string} path */
function inSitemap(path) {
  if (path.startsWith('/bags/')) return indexablePaths.has(path);
  if (hubPaths.has(path)) return indexableHubPaths.has(path);
  return true;
}

/** Paths that are indexable and changed inside the window, newest first.
 *  @param {number} [now] */
export function changedPaths(now = Date.now()) {
  return [...lastmodByPath]
    .filter(([path, stamp]) => inSitemap(path) && now - Date.parse(stamp) <= WINDOW_MS)
    .sort((a, b) => (a[1] < b[1] ? 1 : -1))
    .map(([path]) => path)
    .slice(0, MAX_URLS);
}

/** @param {string | URL} site */
export function indexNow(site) {
  return {
    name: 'indexnow',
    hooks: {
      /** @param {{ logger: { info: (m: string) => void, warn: (m: string) => void } }} ctx */
      'astro:build:done': async ({ logger }) => {
        if (process.env.VERCEL_ENV !== 'production') {
          logger.info('not a production build — nothing submitted');
          return;
        }
        const origin = new URL(site);
        const urlList = changedPaths().map((path) => new URL(path, origin).href);
        if (!urlList.length) {
          logger.info('no indexable page changed in the last 48 hours');
          return;
        }
        try {
          const res = await fetch(ENDPOINT, {
            method: 'POST',
            headers: { 'content-type': 'application/json; charset=utf-8' },
            body: JSON.stringify({
              host: origin.host,
              key: INDEXNOW_KEY,
              keyLocation: new URL(`/${INDEXNOW_KEY}.txt`, origin).href,
              urlList,
            }),
            signal: AbortSignal.timeout(15_000),
          });
          // 200 and 202 are both success; 202 means the key file has not been
          // fetched yet, which is what the first night will say.
          if (res.ok) logger.info(`submitted ${urlList.length} changed URLs (HTTP ${res.status})`);
          else {
            // The status alone does not say why: 403 covers a key file that
            // could not be fetched, one that did not match, and a host the
            // engine has not accepted yet, and the body is where it says which.
            const why = (await res.text().catch(() => '')).replace(/\s+/g, ' ').slice(0, 300);
            logger.warn(
              `endpoint answered HTTP ${res.status} for ${urlList.length} URLs` +
                (why ? `: ${why}` : ' (empty body)'),
            );
          }
        } catch (err) {
          logger.warn(`could not reach the endpoint: ${err}`);
        }
      },
    },
  };
}
