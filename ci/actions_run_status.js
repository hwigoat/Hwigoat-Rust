// Read only the GitHub run summary already rendered in the current page.
// Never fetch a page, request a token, or consume a job-level or README icon.
(() => {
    if (location.origin !== 'https://github.com' || window !== window.top) return null;
    const match = location.pathname.match(/^\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+\/actions\/runs\/[1-9][0-9]{0,19}\/?$/);
    if (!match || location.search) return null;
    const partial = match[0].replace(/\/$/, '') + '/summary_partial';
    const root = document.getElementById('repo-content-turbo-frame');
    const candidates = root?.querySelectorAll('.actions-workflow-stats[role="region"][aria-label="Workflow run summary"]');
    if (!candidates) return null;
    const summary = [...candidates].filter(r => r.getAttribute('data-url') === partial && r.getClientRects().length);
    if (summary.length !== 1) return null;
    const rows = [...summary[0].querySelectorAll('.col > span.mb-1')].filter(s => s.textContent.trim() === 'Status');
    if (rows.length !== 1) return null;
    const value = rows[0].nextElementSibling?.matches('.h4') ? rows[0].nextElementSibling.textContent.trim() : '';
    return value === 'Success' ? 'success' : value === 'Failure' ? 'failure' : null;
})()
