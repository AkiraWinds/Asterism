// Shown on a source the backend flagged as only a paywall preview (see
// backend/app/ingestion/completeness.py): the reader would otherwise take the
// free opening for the whole article.
export function PreviewOnlyNotice() {
  return (
    <p role="note" className="mt-4 rounded-md border border-border px-3 py-2 text-[0.8125rem] text-muted-foreground">
      <span className="font-medium text-destructive">Only a preview was saved.</span> This article is for paying
      members. Add your login cookie for the site under <code>site_cookies</code> in config.json and add the link
      again, or save the page with the browser extension while logged in. Then delete this copy.
    </p>
  );
}
