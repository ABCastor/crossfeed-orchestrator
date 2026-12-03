// Only the bare entry adapts. Bookmarks, comparison queries and provider links
// keep their destination; replace avoids a phone Back loop through the landing page.
if (location.pathname === '/' && !location.search && !location.hash &&
    matchMedia('(max-width:680px)').matches) location.replace('/overview');
