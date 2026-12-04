// Only the bare entry adapts. Bookmarks, comparison queries and provider links
// keep their destination; replace avoids a phone Back loop through the landing page.
const query = new URLSearchParams(location.search);
const comparisonBookmark = !location.hash && !query.has('section') &&
  ['compare','role','count','value','preview-value'].some(key => query.has(key));
if (location.pathname === '/' && (location.hash === '#compare' || comparisonBookmark)) {
  query.delete('section');
  location.replace('/benchmarks/compare' + (query.size ? '?' + query : '') + '#compare');
} else if (location.pathname === '/' && !location.search && !location.hash &&
    matchMedia('(max-width:680px)').matches) location.replace('/overview');
