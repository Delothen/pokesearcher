// Copy text to the clipboard from a click handler, even when the text is only
// known after an async call (like creating a share link). Browsers only allow
// copying while the click is still "fresh", and Safari drops that after an
// await, so this hands the browser a promise at click time. It must be called
// synchronously from the handler (before any `await`). Falls back to a hidden
// textarea + execCommand where the Clipboard API is missing or refuses.
export async function copyTextAsync(text: Promise<string>): Promise<boolean> {
  try {
    if (navigator.clipboard && typeof ClipboardItem !== 'undefined') {
      await navigator.clipboard.write([
        new ClipboardItem({
          'text/plain': text.then((t) => new Blob([t], { type: 'text/plain' })),
        }),
      ]);
      return true;
    }
  } catch {
    /* fall through to the other methods */
  }
  let t: string;
  try {
    t = await text;
  } catch {
    return false;
  }
  try {
    await navigator.clipboard.writeText(t);
    return true;
  } catch {
    /* fall through */
  }
  try {
    const ta = document.createElement('textarea');
    ta.value = t;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}
